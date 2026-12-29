"""Check native multi-node delivery, disconnects and ordered link recovery."""

from contextlib import ExitStack
import os
import socket
import struct
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import (Client, HOST, TOPIC, Nodes, PollClient, assert_join, assert_reply,
                     diff, encode, http_request, joined, refs)


def post(author, *others):
    data = {"body": "shared 🦅"}
    author.send(["1", "2", TOPIC, "message", data])
    assert_reply(author.receive(), "2")
    for client in (author, *others):
        packet = client.receive()
        assert packet == [None, None, TOPIC, "message", data], packet


def visibility(binary, *, protection=None):
    with patch.dict(os.environ, BLOOD_PUBLIC_PROFILES="1"), Nodes(binary, 2, protection=protection) as nodes:
        with Client(nodes.start(1), "reader") as a:
            joined(a, [1])
            port = nodes.start(2)
            b = PollClient(port, "reader")
            original = joined(b, [1, 2])
            prior = assert_join(a, original, 2)

            def call(client, operation, status="ok"):
                client.send(["1", operation, TOPIC, operation, {}])
                assert_reply(client.receive(), operation, status)

            def public(client, groups):
                for name, group in groups.items():
                    assert group["display"] == "Reader " + name
                    assert group["library"] == ("branch-1" if client is a else "branch-2")
                    for meta in group["metas"]:
                        assert "library" not in meta and "display" not in meta
                return groups

            def snapshot(client):
                packet = client.receive()
                assert packet[:4] == ["1", None, TOPIC, "presence_state"], packet
                return public(client, packet[4])

            def changes(client):
                packet = client.receive()
                assert packet[:4] == [None, None, TOPIC, "presence_diff"], packet
                return tuple(refs(public(client, packet[4][field])) for field in ("joins", "leaves"))

            call(b, "hide")
            for device in [a, b]:
                added, removed = changes(device)
                assert not added and list(removed) == [prior]
            call(b, "hide")  # Idempotent, no extra diff.
            call(b, "away", "error")
            call(b, "sync")
            assert len(snapshot(b)["reader"]["metas"]) == 1
            post(b, a)
            call(b, "reveal")
            devices = snapshot(b)["reader"]["metas"]
            assert len(devices) == 2 and prior not in [item["phx_ref"] for item in devices]
            added, removed = changes(a)
            assert len(added) == 1 and not removed and prior not in added
            call(b, "reveal", "error")

            # An observer needs an initial snapshot even though its own
            # public name must never appear in any node's presence.
            with Client(port, "silent") as observer:
                for invalid in ["room:books:", "room:books:65536", "room:books:abc", "room:other"]:
                    observer.send(["test", "test", invalid, "phx_join", {}])
                    assert_reply(observer.receive(), "test", "error")
                observer.send(["1", "1", TOPIC, "phx_join", {"observe": True}])
                assert_reply(observer.receive(), "1")
                initial = snapshot(observer)
                assert list(initial) == ["reader"] and len(initial["reader"]["metas"]) == 2
                call(observer, "sync")
                assert snapshot(observer) == initial
                post(a, b, observer)
            call(a, "sync")
            assert set(snapshot(a)) == {"reader"}


def graceful(binary, *, protection=None):
    with Nodes(binary, 2, protection=protection) as nodes:
        with Client(nodes.start(1), "observer") as observer:
            joined(observer, [1])
            with Client(nodes.start(2), "member") as member:
                first = joined(member, [1, 2])
                assert_join(observer, first, 2)
                other = PollClient(nodes.http[2], "member")
                together = joined(other, [1, 2, 2])
                assert assert_join(observer, together, 2) == assert_join(member, together, 2)
                final = {k: v for k, v in together.items() if k.startswith("2.")}
                stats = nodes.stop(2)
                # Both departures must reach the link queue, even on the
                # final poll turn. Either a diff or peer loss can remove
                # the corresponding replica first. Require exactly one.
                assert stats["queued"] >= 4 and stats["gaps"] == 0, stats
                assert member.receive(8) == b"\x03\xe9"
                while final:
                    added, removed = diff(observer)
                    assert not added and removed
                    for ref, fields in removed.items():
                        assert final.pop(ref) == fields
                post(observer)


def three_processes(binary, *, protection=None):
    with Nodes(binary, 3, protection=protection) as nodes:
        with Client(nodes.start(1), "reader") as a:
            joined(a, [1])
            with Client(nodes.start(2), "reader") as b:
                together = joined(b, [1, 2])
                assert len(together) == 2 and {name for name, meta in together.values()} == {"reader"}
                lost = assert_join(a, together, 2)
                c = PollClient(nodes.start(3), "writer")
                all_devices = joined(c, [1, 2, 3])
                assert assert_join(a, all_devices, 3) == assert_join(b, all_devices, 3)
                post(a, b, c)
                post(c, a, b)
                a.send(["1", "3", TOPIC, "typing", {}])
                assert b.receive() == c.receive() == [None, None, TOPIC, "typing", {}]
                # The next packet for a must be its private acknowledgement.
                a.send(["1", "4", TOPIC, "away", {}])
                assert_reply(a.receive(), "4")
                added, removed = diff(a)
                assert diff(b) == diff(c) == (added, removed)
                meta = next(iter(added.values()))[1]
                assert meta["status"] == "away" and meta["phx_ref_prev"] == next(iter(removed))
                body = bytes(range(256)) * 64
                frame = bytes([0, 1, 1, len(TOPIC), 7]) + b"15" + TOPIC.encode() + b"message" + body
                b.send(frame, 2)
                assert_reply(b.receive(), "5")
                packet = bytes([2, len(TOPIC), 7]) + TOPIC.encode() + b"message" + body
                assert a.receive(2) == b.receive(2) == c.receive(2) == packet
                nodes.stop(2, crash=True)
                assert diff(a) == diff(c) == ({}, {lost: all_devices[lost]})
                post(a, c)

            # A restarted owner gets a new incarnation and should learn the
            # two survivors, including the earlier change in metadata.
            with Client(nodes.start(2), "reader") as replacement:
                restored = joined(replacement, [1, 2, 3])
                assert lost not in restored and restored[meta["phx_ref"]][1] == meta
                fresh = assert_join(a, restored, 2)
                assert fresh == assert_join(c, restored, 2)
                post(replacement, a, c)
                replacement.send(["1", "6", TOPIC, "phx_leave", {}])
                assert_reply(replacement.receive(), "6")
                assert replacement.receive()[3] == "phx_close"
                assert diff(a) == diff(c) == ({}, {fresh: restored[fresh]})
            assert http_request(nodes.http[1], "/health")[:2] == (200, b"ok")
            post(c, a)
        stats = nodes.stop(1)
        assert stats["connected"] >= 3 and stats["disconnected"] >= 1, stats
        assert stats["received"] > 0 and stats["queued"] > 0 and stats["gaps"] == 0, stats


def wire(seq, event="", obj=None, *, node=1, epoch=42):
    topic = TOPIC.encode() if seq else b""
    event = event.encode()
    payload = b"" if obj is None else encode(obj)
    data = topic + event + payload
    return struct.pack("!IBBHHQQQ", 34 + len(data), 1, 2 if seq else 1, len(topic),
                       len(event), node, epoch, seq) + data


def receive_hello(sock):
    raw = sock.recv(34, socket.MSG_WAITALL)
    assert len(raw) == 34 and raw[:6] == b"\0\0\0\x22\1\1", raw


def wait_closed(sock):
    try:
        until = time.monotonic() + 5
        while sock.recv(8192):
            assert time.monotonic() < until
    except ConnectionResetError:
        pass


def send_burst_then_finish(stream, observer, seq):
    # One read can exceed the owner's 64-frame turn budget. Send EOF
    # immediately and require delivery of every complete buffered frame.
    burst = b"".join(wire(seq + i, "message", {"entry": i}) for i in range(80))
    stream.sendall(burst)
    stream.shutdown(socket.SHUT_WR)
    for i in range(80):
        assert observer.receive() == [None, None, TOPIC, "message", {"entry": i}]


def sequenced_link(binary):
    # Emulate one of two explicitly configured peers with ephemeral data.
    event = [None, None, TOPIC, "message", {"body": "once"}]
    message = wire(2, "message", event[4])
    presence = wire(1, "", {"joins": {"peer": {"metas": [{"phx_ref": "1.42.1"}]}}, "leaves": {}})
    peer = {"1.42.1": ("peer", {"phx_ref": "1.42.1"})}
    with Nodes(binary, 2) as nodes:
        def connect():
            return socket.create_connection((HOST, nodes.peers[2]), timeout=5)

        with Client(nodes.start(2), "local") as observer:
            joined(observer, [2])
            # The example admits eight pending inbound handshakes at once.
            with ExitStack() as pending:
                for _ in range(8):
                    receive_hello(pending.enter_context(connect()))
                with connect() as extra:
                    assert extra.recv(1) == b""
                assert http_request(nodes.http[2], "/health")[:2] == (200, b"ok")
            # The owner releases pending handshakes on its next poll turn.
            assert http_request(nodes.http[2], "/health")[:2] == (200, b"ok")
            with connect() as first:
                receive_hello(first)
                first.sendall(wire(0) + presence + message + message)
                assert diff(observer) == (peer, {})
                assert observer.receive() == event
                with connect() as duplicate:
                    duplicate.sendall(wire(0))
                    wait_closed(duplicate)
                # Skip sequence three. Neither the duplicate nor the
                # out-of-order publication may reach the subscriber.
                first.sendall(wire(4, "message", event[4]))
                assert diff(observer) == ({}, peer)
                wait_closed(first)
            with connect() as silent:
                receive_hello(silent)
                silent.sendall(wire(0) + presence + message)
                assert diff(observer) == (peer, {})
                assert observer.receive() == event
                # No further reads or writes from this owner. Its record
                # must expire even though the TCP connection stays open.
                assert diff(observer) == ({}, peer)
                wait_closed(silent)
            with connect() as finite:
                receive_hello(finite)
                finite.sendall(wire(0) + presence)
                assert diff(observer) == (peer, {})
                send_burst_then_finish(finite, observer, 2)
                assert diff(observer) == ({}, peer)
            # Link loss between two pages must remove just the applied
            # prefix. A retry of the same incarnation can reuse its refs.
            with connect() as interrupted:
                receive_hello(interrupted)
                interrupted.sendall(wire(0) + presence)
                assert diff(observer) == (peer, {})
            assert diff(observer) == ({}, peer)
            second = {"phx_ref": "1.42.2"}
            updated = {"phx_ref": "1.42.3", "phx_ref_prev": "1.42.1", "status": "away"}
            two = {"1.42.2": ("peer", second)}
            three = {"1.42.3": ("peer", updated)}
            page = wire(2, "", {"joins": {"peer": {"metas": [second]}}, "leaves": {}})
            change = wire(3, "", {"joins": {"peer": {"metas": [updated]}},
                                  "leaves": {"peer": {"metas": [{"phx_ref": "1.42.1"}]}}})
            with connect() as resumed:
                receive_hello(resumed)
                resumed.sendall(wire(0) + presence + page + change)
                assert diff(observer) == (peer, {})
                assert diff(observer) == (two, {})
                assert diff(observer) == (three, peer)
                late = PollClient(nodes.http[2], "late")
                devices = joined(late, [1, 1, 2, 2])
                assert {ref: item for ref, item in devices.items() if item[0] == "peer"} == {**two, **three}
                assert_join(observer, devices, 2)
            assert diff(observer) == diff(late) == ({}, {**two, **three})
            post(observer, late)
        stats = nodes.stop(2)
        assert stats["duplicates"] == 1 and stats["gaps"] == 1, stats
        assert stats["rejected"] >= 2 and stats["disconnected"] == 5, stats


if __name__ == "__main__":
    from convergence import concurrent
    from intercepts import policies
    from snapshot import large_snapshot

    graceful(sys.argv[1])
    visibility(sys.argv[1])
    policies(sys.argv[1])
    print("Per-membership delivery passed on both transports across two nodes")
    concurrent(sys.argv[1])
    print("Concurrent joins, ordered delivery, slow-reader eviction and restart passed")
    large_snapshot(sys.argv[1])
    print("Rebuilt 270 topics and an update after peer loss")
    three_processes(sys.argv[1])
    print("Three nodes passed binary, JSON, presence, abrupt loss and restart")
    sequenced_link(sys.argv[1])
    print("Peer limits, duplicate suppression, gap handling and heartbeat expiry passed")
