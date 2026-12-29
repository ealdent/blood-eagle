"""Measure a burst of near-limit binary replies on otherwise quiet, live WebSockets (Linux)."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
from listener import Client, assert_reply, frame, join, listener


def memory(pid):
    values = {}
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        field, _, value = line.partition(":")
        if field in ("Private_Dirty", "Rss"):
            values[field.lower() + "_kib"] = int(value.split()[0])
    assert len(values) == 2, values
    return values


def binary_echo(topic, payload):
    header = bytes([1, 1, len(topic)])
    refs = b"1b" + topic.encode()
    request = b"\0" + header + b"\x04" + refs + b"echo" + payload
    response = b"\x01" + header + b"\x02" + refs + b"ok" + payload
    return request, response


def verify(port, **changes):
    # Force a frame across reads, another frame across application
    # fragments, and a second live client needing both buffers in between.
    with Client(port, "one", **changes) as a, Client(port, "two", **changes) as b:
        join(a, topic="room:first")
        join(b, topic="room:second")
        first, reply = binary_echo("room:first", bytes(range(256)) * 250)
        second, other = binary_echo("room:second", b"b" * 65500)
        start = frame(first, 2)
        pieces = frame(first[:46123], 2, fin=False)
        a.sock.sendall(start + pieces[:5])
        assert a.receive(2) == reply
        b.send(second, 2)
        assert b.receive(2) == other
        a.sock.sendall(pieces[5:] + frame(b"ping", 9))
        assert a.receive(10) == b"ping"
        end = frame(first[46123:], 0)
        a.sock.sendall(end[:12000])
        b.send(second, 2)
        assert b.receive(2) == other
        a.sock.sendall(end[12000:] + frame([None, "d", "phoenix", "heartbeat", {}]))
        assert a.receive(2) == reply
        assert_reply(a.receive(), "d")
        b.send(b"still here", 9)
        assert b.receive(10) == b"still here"


def heartbeat(peers):
    for peer, _, _ in peers:
        peer.send([None, "a", "phoenix", "heartbeat", {}])
        assert_reply(peer.receive(), "a")


def measure(binary, count, size, wait_ms, samples):
    with listener(binary) as (port, process), ExitStack() as stack:
        peers = []
        payload = b"x" * size
        for i in range(count):
            topic = f"room:u{i}"
            peer = stack.enter_context(Client(port, f"u{i}"))
            join(peer, topic=topic)
            request, reply = binary_echo(topic, payload)
            peers.append((peer, frame(request, 2), reply))
        heartbeat(peers)
        warm = memory(process.pid)
        # One request outstanding on the entire server, retaining no queue.
        for peer, request, response in peers:
            peer.sock.sendall(request)
            assert peer.receive(2) == response
        burst = memory(process.pid)
        time.sleep(wait_ms / 1000)
        quiet = memory(process.pid)
        heartbeat(peers)
        resumed = memory(process.pid)
        result = dict(binary=Path(binary).name, connections=count, payload_bytes=size, wait_ms=wait_ms,
                      warm=warm, burst=burst, quiet=quiet, resumed=resumed,
                      resumed_delta_kib=resumed["private_dirty_kib"] - warm["private_dirty_kib"])
        if samples:
            from bench import WARMUPS, time_requests

            # Pre-mask each request outside the timed section. Exercise
            # repeated reuse on one client with every other peer parked.
            peer = peers[0][0]
            request, expected = binary_echo("room:u0", payload)
            frames = iter([frame(request, 2) for _ in range(samples + WARMUPS)])

            def exchange(_i):
                peer.sock.sendall(next(frames))
                assert peer.receive(2) == expected

            result["echo"] = time_requests(exchange, samples, process.pid)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--clients", type=int, default=128)
    parser.add_argument("--bytes", type=int, default=61440)
    parser.add_argument("--wait-ms", type=int, default=1500)
    parser.add_argument("--samples", type=int, default=0,
                        help="Also time repeated binary echoes on the first peer")
    args = parser.parse_args()
    if not (0 <= args.samples <= 1000):
        parser.error("--samples must be in 0–1000")
    if not (1 <= args.clients <= 900 and 0 <= args.bytes <= 65500 and 1 <= args.wait_ms <= 30000):
        parser.error("expected 1–900 clients, 0–65500 bytes and 1–30000 ms")
    print(json.dumps(measure(args.binary, args.clients, args.bytes, args.wait_ms, args.samples)))
