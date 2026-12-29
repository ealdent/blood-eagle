"""Exercise the owner mailbox with independent HTTP, WebSocket and poll clients."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from bench import timing
from harness import (Client, HOST, Nodes, PollClient, TOPIC, assert_join, assert_reply,
                     diff, encode, http_request, join, joined, poll)
from identities import identities


def headers(key):
    return {"Authorization": "Bearer " + key, "Content-Type": "application/json"}


def post(port, key, path, value=None, expected=202):
    response, body, _ = http_request(port, path, "POST", encode(value), headers(key))
    assert response == expected, (path, response, body)
    if response == 202:
        return int(body)


def stats(port, key, **expected):
    end = time.monotonic() + 5
    while True:
        code, data, _ = http_request(port, "/stats", headers=headers(key))
        assert code == 200 and key.encode("ascii") not in data
        actual = json.loads(data)
        if all(actual[k] == v for k, v in expected.items()):
            return actual
        assert time.monotonic() < end, (expected, actual)
        time.sleep(.01)


def heartbeat(client):
    client.send([None, "beat", "phoenix", "heartbeat", {}])
    assert_reply(client.receive(), "beat")


def call(client, name, ref, *, status="ok"):
    client.send(["1", ref, TOPIC, name, {}])
    reply = client.receive()
    assert_reply(reply, ref, status)
    return reply[4]["response"]


def query(port, key, request):
    status, body, reply_headers = http_request(port, "/private/call", "POST", encode(request), headers(key))
    assert status == 200 and reply_headers["Cache-Control"] == "no-store", (status, body)
    return json.loads(body)


def presence(port, key, name=""):
    path = "/presence/" + name if name else "/presence"
    status, body, reply_headers = http_request(port, path, headers=headers(key))
    assert status == 200 and reply_headers["Cache-Control"] == "no-store", (status, body)
    assert reply_headers["Content-Type"] == "application/json"
    return json.loads(body)


def timers(port, key, **expected):
    until = time.monotonic() + 5
    while True:
        status, body, response = http_request(port, "/timer-stats", headers=headers(key))
        assert status == 200 and response["Cache-Control"] == "no-store", (status, body)
        assert key.encode() not in body and b"timer_guest" not in body
        current = json.loads(body)
        if all(current[name] == value for name, value in expected.items()):
            return current
        assert time.monotonic() < until, (expected, current)
        time.sleep(.01)


def timer_flow(client, port, key):
    assert list(join(client)) == ["timer_guest"]
    call(client, "remember", "save")
    post(port, key, "/private/later/0", {}, 400)
    post(port, key, "/private/later/86400001", {}, 400)
    first = post(port, key, "/private/later/60000", {"never": 1})
    second = post(port, key, "/private/later/60000", {"never": 2})
    assert second == first + 1
    post(port, key, "/private/later/500", {}, 429)
    timers(port, key, pending=2, peak=2)
    post(port, key, "/private/push", {"ready": 1})
    assert client.receive() == ["1", None, TOPIC, "notice", {"ready": 1}]
    heartbeat(client)
    post(port, key, f"/private/cancel/{first}", {}, 410)  # Demo retains just its latest handle.
    post(port, key, f"/private/replace/{first}/10", {}, 410)
    post(port, key, f"/private/replace/{second}/0", {}, 400)
    post(port, key, f"/private/replace/{second}/1", [], 400)

    def replace_once(value):
        path = f"/private/replace/{second}/60000"
        status, body, _ = http_request(port, path, "POST", encode({"new": value}), headers(key))
        return status, body

    # The queue stays full. Both producers present the same current
    # handle, so exactly one can exchange it for the next ticket.
    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(replace_once, [1, 2]))
    assert sorted(status for status, _ in replies) == [202, 410], replies
    exchanged = int(next(body for status, body in replies if status == 202))
    assert exchanged == second + 1
    timers(port, key, pending=2, peak=2, replaced=1)
    post(port, key, f"/private/cancel/{exchanged}", {}, 204)
    post(port, key, f"/private/cancel/{second}", {}, 410)
    third = post(port, key, "/private/later/60000", {"never": 3})
    timers(port, key, pending=2, peak=2, replaced=1)
    started = time.monotonic()
    latest = post(port, key, f"/private/replace/{third}/160", {"now": 3})
    assert latest == third + 1
    assert client.receive() == ["1", None, TOPIC, "updated", {"last": {"now": 3}}]
    assert time.monotonic() - started >= .159
    timers(port, key, notified=1, pending=1, cancelled=1, failed=0, replaced=2)
    post(port, key, f"/private/cancel/{third}", {}, 410)
    post(port, key, f"/private/replace/{latest}/100", {}, 410)
    assert call(client, "state", "read") == {"last": {"now": 3}}

    call(client, "phx_leave", "left")
    assert client.receive()[3] == "phx_close"
    join(client)
    timers(port, key, pending=0, bytes=0, stale=1)
    # Submitting against a saved but departed address is stale immediately.
    post(port, key, "/private/later/60000", {"never": 4})
    timers(port, key, pending=0, bytes=0, stale=2)
    call(client, "remember", "save2")
    assert call(client, "state", "read2") == {}
    post(port, key, "/private/later/60000", {"never": 5})
    timers(port, key, pending=1, notified=1)


def scheduled(binary, key, websocket):
    with patch.dict(os.environ, BLOOD_TIMER_LIMIT="2"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        assert http_request(port, "/timer-stats")[0] == 403
        post(port, key, "/private/later/1", {}, 409)
        if websocket:
            with Client(port, "timer_guest") as client:
                timer_flow(client, port, key)
                last = nodes.stop(1)
        else:
            timer_flow(PollClient(port, "timer_guest"), port, key)
            last = nodes.stop(1)
        counts = last["timers"]
        assert counts["pending"] == counts["bytes"] == counts["failed"] == 0, counts
        assert counts["armed"] == counts["stale"] + counts["discarded"] + counts["replaced"] + 2, counts
        assert counts["notified"] == counts["cancelled"] == 1 and counts["replaced"] == 2


def activity(port, key, **expected):
    until = time.monotonic() + 5
    while True:
        status, body, response = http_request(port, "/presence-events", headers=headers(key))
        assert status == 200 and response["Cache-Control"] == "no-store", (status, body)
        assert key.encode() not in body and b"observer_guest" not in body and b"phx_ref" not in body
        current = json.loads(body)
        assert current["started"] == 1 and current["stopped"] == 0
        if all(current[name] == value for name, value in expected.items()):
            return current
        assert time.monotonic() < until, (expected, current)
        time.sleep(.01)


def inbox_stats(port, key, **expected):
    end = time.monotonic() + 5
    while True:
        status, body, response = http_request(port, "/presence-inbox", headers=headers(key))
        assert status == 200 and response["Cache-Control"] == "no-store", (status, body)
        assert key.encode() not in body and b"phx_ref" not in body
        current = json.loads(body)
        if all(current[name] == value for name, value in expected.items()):
            return current
        assert time.monotonic() < end, (expected, current)
        time.sleep(.01)


def take_presence(port, key, wait=0, expected=200):
    path = f"/presence-inbox/take/{wait}"
    status, body, response = http_request(port, path, "POST", b"", headers(key))
    assert status == expected, (path, status, body)
    if status == 200:
        assert response["Cache-Control"] == "no-store" and key.encode() not in body
        result = json.loads(body)
        assert result["topic"] == TOPIC
        return result


def queued_observer(binary, key):
    with patch.dict(os.environ, BLOOD_PRESENCE_INBOX="1", BLOOD_WATCH_MESSAGES="1"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        assert http_request(port, "/presence-inbox")[0] == 403
        take_presence(port, "wrong", expected=403)
        take_presence(port, key, wait=2001, expected=400)
        take_presence(port, key, wait=5, expected=204)
        with Client(port, "first") as first:
            original = join(first)
            one = take_presence(port, key, 1500)
            assert one["source"] == "local" and one["diff"] == {"joins": original, "leaves": {}}
            with ThreadPoolExecutor(max_workers=1) as task:
                waiting = task.submit(take_presence, port, key, 2000)
                inbox_stats(port, key, reading=True, pending=0, resets=0)
                take_presence(port, key, expected=429)
                heartbeat(first)
                assert presence(port, key) == original and not waiting.done()
                both = join(PollClient(port, "second"))
                two = waiting.result(timeout=3)
                assert two["diff"]["joins"] == {"second": both["second"]}
            # Keep the first queued change. Further changes become a
            # complete snapshot, even when the last change is a departure.
            added = join(PollClient(port, "third"))
            inbox_stats(port, key, pending=1)
            join(PollClient(port, "fourth"))
            inbox_stats(port, key, resets=1, coalesced=1)
            post(port, key, "/disconnect/local/fourth")
            inbox_stats(port, key, resets=1, coalesced=2, accepted=3)
            assert take_presence(port, key)["diff"]["joins"] == {"third": added["third"]}
            reset = take_presence(port, key)
            assert reset["source"] == "resync" and reset["current"] == added == presence(port, key)
            inbox_stats(port, key, pending=0, resets=0, bytes=0, reset_bytes=0, reading=False)
            # The owner journal can also require a complete resync before
            # the consumer queue fills. Preserve the last generation.
            reader = PollClient(port, "fifth")
            batch = [["1", "1", TOPIC, "phx_join", {}], ["1", "2", TOPIC, "phx_leave", {}],
                     ["3", "3", TOPIC, "phx_join", {}]]
            assert poll(port, reader.query, *batch)[0] == 200
            inbox_stats(port, key, resyncs=1, resets=1, pending=0)
            reset = take_presence(port, key)
            assert reset["current"] == presence(port, key) and len(reset["current"]["fifth"]["metas"]) == 1
            take_presence(port, key, expected=204)
        last = nodes.stop(1)["activity"]
        assert last["stopped"] == 1 and last["devices_at_stop"] == 0
    print("Presence inbox preserved FIFO changes and resynced overflow while a worker waited.")


def watch_local(binary, key):
    with patch.dict(os.environ, BLOOD_WATCH_MESSAGES="1"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        assert http_request(port, "/presence-events")[0] == 403
        assert http_request(port, "/presence-inbox", headers=headers(key))[0] == 404
        activity(port, key, devices=0, keys=0, available=True)
        client = PollClient(port, "observer_guest")
        # One POST commits three changes before the observer can run.
        batch = [["1", "1", TOPIC, "phx_join", {}], ["1", "2", TOPIC, "phx_leave", {}],
                 ["3", "3", TOPIC, "phx_join", {}]]
        assert poll(port, client.query, *batch)[0] == 200
        activity(port, key, resyncs=1, unavailable=0, devices=1, keys=1, local=0)
        assert len(presence(port, key)["observer_guest"]["metas"]) == 1
        post(port, key, "/disconnect/local/observer_guest")
        activity(port, key, resyncs=1, leaves=1, devices=0, local=1)
        with Client(port, "observer_guest") as ws:
            assert list(join(ws)) == ["observer_guest"]
            activity(port, key, joins=1, leaves=1, local=2, devices=1)
        activity(port, key, leaves=2, devices=0)
        # No active HTTP connection for this logical long-poll client.
        # disconnect_all must still drain its departure before stop.
        join(PollClient(port, "observer_guest"))
        activity(port, key, joins=2, devices=1)
        ended = nodes.stop(1)
        assert ended["publisher"]["pending"] == 0
        last = ended["activity"]
        assert last["leaves"] == 3 and last["local"] == 5 and last["resyncs"] == 1, last
        assert last["stopped"] == 1 and last["devices_at_stop"] == last["devices"] == 0, last


def watch_peer(binary, key, base):
    with patch.dict(os.environ, BLOOD_WATCH_MESSAGES="64", BLOOD_PRESENCE_INBOX="8"), Nodes(
            binary, 2, protection=base) as nodes:
        port = nodes.start(1)
        owner = nodes.start(2)
        # Node 1 never joins a channel. A replicated topic still drives the observer.
        first = PollClient(owner, "observer_guest")
        joined(first, [2])
        activity(port, key, local=0, peer=1, joins=1, devices=1)
        joined(PollClient(owner, "observer_guest"), [2, 2])
        activity(port, key, local=0, peer=2, joins=2, devices=2, keys=1)
        nodes.stop(2, crash=True)
        activity(port, key, owner_loss=1, leaves=2, devices=0, keys=0)
        owner = nodes.start(2)
        joined(PollClient(owner, "observer_guest"), [2])
        activity(port, key, peer=3, joins=3, devices=1, keys=1)
        post(owner, key, "/disconnect/local/observer_guest")
        activity(port, key, peer=4, owner_loss=1, leaves=3, devices=0, keys=0)
        inbox_stats(port, key, pending=5, resets=0)
        messages = [take_presence(port, key) for _ in range(5)]
        assert [msg["source"] for msg in messages] == ["peer", "peer", "owner_loss", "peer", "peer"]
        arrived = [msg["diff"]["joins"]["observer_guest"]["metas"][0] for msg in messages[:2]]
        gone = messages[2]["diff"]["leaves"]["observer_guest"]["metas"]
        assert sorted(m["phx_ref"] for m in gone) == sorted(m["phx_ref"] for m in arrived)
        assert messages[3]["diff"]["joins"] == messages[4]["diff"]["leaves"]
        assert messages[3]["diff"]["joins"]["observer_guest"]["metas"][0] not in arrived


def subscribe(port, key, slot=0):
    post(port, key, f"/subscriptions/{slot}", expected=204)


def handoff(port, key, slot=0, expected=200):
    path = f"/subscriptions/{slot}/handoff"
    status, body, response = http_request(port, path, "POST", b"", headers(key))
    assert status == expected, (path, status, body)
    assert response["Cache-Control"] == "no-store" and key.encode() not in body
    return json.loads(body) if body else None


def take(port, key, slot=0, wait=0, expected=200):
    path = f"/subscriptions/{slot}/take/{wait}"
    status, body, response = http_request(port, path, "POST", b"", headers(key))
    assert status == expected, (path, status, body)
    assert response["Cache-Control"] == "no-store" and key.encode() not in body
    return json.loads(body) if body else None


def mailbox(port, key, slot=0, **expected):
    until = time.monotonic() + 4
    while True:
        status, body, response = http_request(port, f"/subscriptions/{slot}", headers=headers(key))
        assert status == 200 and response["Cache-Control"] == "no-store"
        current = json.loads(body)
        if all(current[name] == value for name, value in expected.items()):
            return current
        assert time.monotonic() < until, (expected, current)
        time.sleep(.005)


def public_event(i, sender=0, incarnation=""):
    return {"topic": TOPIC, "event": "message", "node": sender, "incarnation": incarnation,
            "payload": {"index": i}}


def server_subscriptions(binary, key):
    with patch.dict(os.environ, BLOOD_SUBSCRIBER_LIMIT="1"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        assert http_request(port, "/subscriptions/0")[0] == 403
        post(port, "other", "/subscriptions/0", expected=403)
        post(port, key, "/subscriptions/2", expected=404)
        post(port, key, "/subscriptions/0/take/2001", expected=400)
        post(port, "other", "/subscriptions/0/handoff", expected=403)
        handoff(port, key, 2, expected=404)
        for slot in [0, 1, 1]:
            subscribe(port, key, slot)
        with ThreadPoolExecutor(max_workers=2) as tasks:
            waiting = tasks.submit(take, port, key, 0, 2000)
            mailbox(port, key, reading=True)
            take(port, key, expected=429)
            handoff(port, key, expected=429)
            # One task is waiting. There are no channel members on this node.
            post(port, key, "/publish/local", {"index": 0})
            assert waiting.result(timeout=3) == public_event(0)
        for i in range(1, 6):
            post(port, key, "/publish/local", {"index": i})
            assert take(port, key, wait=1500) == public_event(i)
        mailbox(port, key, 1, accepted=1, pending=1, dropped=5)
        assert take(port, key, 1) == public_event(0)
        assert take(port, key, 1, expected=409) == 5
        mailbox(port, key, 1, bytes=0, pending=0)
        post(port, key, "/subscriptions/0/leave", expected=204)
        post(port, key, "/publish/local", {"index": 6})
        assert take(port, key, 1, 1500) == public_event(6)
        take(port, key, expected=204)
        subscribe(port, key)
        with Client(port, "server_guest") as client:
            assert list(join(client)) == ["server_guest"]
            call(client, "remember", "save")
            post(port, key, "/private/push", {"private": 1})
            assert client.receive()[3:] == ["notice", {"private": 1}]
            heartbeat(client)
            take(port, key, expected=204)
            with ThreadPoolExecutor(max_workers=2) as tasks:
                waiting = [tasks.submit(take, port, key, slot, 2000) for slot in [0, 1]]
                for slot in [0, 1]:
                    mailbox(port, key, slot, reading=True)
                heartbeat(client)
                post(port, key, "/publish/local", {"index": 7})
                assert client.receive() == event(7)
                assert all(wait.result(timeout=3) == public_event(7) for wait in waiting)
        mailbox(port, key, accepted=7, dropped=0, pending=0, bytes=0)
        # Two task inboxes receive one shared payload. The application
        # samples both while their ownership lifetimes can overlap.
        title = "Línea-" * 160
        post(port, key, "/publish/local", {"index": title})
        for slot in [0, 1]:
            snapshot = mailbox(port, key, slot, pending=1)
            assert snapshot["bytes"] >= len(title.encode())
        with ThreadPoolExecutor(max_workers=2) as tasks:
            received = list(tasks.map(lambda slot: take(port, key, slot), [0, 1]))
            assert received == [public_event(title), public_event(title)]
        for slot in [0, 1]:
            mailbox(port, key, slot, pending=0, bytes=0)
        # Leaving keeps the prior admission. Retiring a consumer removes
        # only that inbox's backlog and gap, even for a shared payload.
        post(port, key, "/publish/local", {"index": title})
        post(port, key, "/publish/local", {"index": 8})
        mailbox(port, key, pending=1, dropped=1)
        post(port, key, "/subscriptions/0/leave", expected=204)
        old = mailbox(port, key, pending=1, accepted=9, dropped=1)
        assert handoff(port, key) == dict(discarded=1, bytes=old["bytes"], gap=1, accepted=9, dropped=1)
        mailbox(port, key, pending=0, bytes=0, accepted=0, dropped=0)
        take(port, key, expected=204)
        assert take(port, key, 1) == public_event(title)
        assert take(port, key, 1, expected=409) == 1
        post(port, key, "/publish/local", {"index": 9})
        for slot in [0, 1]:
            assert take(port, key, slot, 1500) == public_event(9)
        # A blocked HTTP task can be released without addressing another
        # server reader, closing the broker or publishing a sentinel event.
        retire = "/subscriptions/0/retire"
        post(port, "invalid", retire, expected=403)
        post(port, key, "/subscriptions/2/retire", expected=404)
        with ThreadPoolExecutor(max_workers=1) as tasks:
            waiting = tasks.submit(take, port, key, 0, 2000, 503)
            mailbox(port, key, reading=True, retired=False)
            post(port, key, retire, expected=204)
            assert waiting.result(timeout=3) is None
        mailbox(port, key, reading=False, retired=True, pending=0)
        post(port, key, retire, expected=409)
        post(port, key, "/subscriptions/0", expected=503)
        take(port, key, expected=503)
        post(port, key, "/publish/local", {"index": 10})
        assert take(port, key, 1, 1500) == public_event(10)
        assert handoff(port, key) == dict(discarded=0, bytes=0, gap=0, accepted=1, dropped=0)
        mailbox(port, key, reading=False, retired=False, pending=0, accepted=0)
        take(port, key, expected=204)
        post(port, key, "/publish/local", {"index": 11})
        for slot in [0, 1]:
            assert take(port, key, slot, 1500) == public_event(11)
        assert nodes.stop(1)["pending"] == 0


def server_subscription_peers(binary, key, base):
    config = {"BLOOD_SUBSCRIBER_LIMIT": "64", "BLOOD_WATCH_MESSAGES": "8"}
    with patch.dict(os.environ, config), Nodes(binary, 2, protection=base) as nodes:
        port = nodes.start(1)
        subscribe(port, key)
        subscribe(port, key, 1)
        old = ""
        for sequence in [1, 2]:
            sender = nodes.start(2)
            subscribe(sender, key)
            # Confirm synchronization with a temporary remote presence.
            # Both owners are empty when the public events are sent.
            with Client(sender, "server_guest") as client:
                joined(client, [2])
                activity(port, key, peer=2 * sequence - 1, devices=1)
            activity(port, key, peer=2 * sequence, devices=0)
            take(port, key, expected=204)
            take(sender, key, expected=204)
            post(sender, key, "/publish/local", {"index": -1})
            assert take(sender, key, wait=1500) == public_event(-1)
            with ThreadPoolExecutor(max_workers=6) as tasks:
                def send(i):
                    return post(sender, key, "/publish/cluster", {"index": i}), i

                posts = sorted(tasks.map(send, range(12)))
            current = ""
            for _, i in posts:
                assert take(sender, key, wait=1500) == public_event(i)
                item = take(port, key, wait=1500)
                if not current:
                    current = item["incarnation"]
                    assert int(current) > 0 and current != old
                assert item == public_event(i, 2, current), item
                if sequence == 2:
                    assert take(port, key, 1, 1500) == item
            old = current
            mailbox(port, key, accepted=12 * sequence, dropped=0, pending=0)
            nodes.stop(2, crash=True)
            if sequence == 1:
                # Switch the consumer while its former source is down.
                stale = mailbox(port, key, 1, pending=12, accepted=12)
                assert handoff(port, key, 1) == dict(discarded=12, bytes=stale["bytes"], gap=0, accepted=12, dropped=0)
                take(port, key, 1, expected=204)
        take(port, key, expected=204)


def destinations(port, key, expected, *, topic=False):
    before = time.monotonic()
    while True:
        path = "/destinations/books" if topic else "/destinations"
        status, body, response = http_request(port, path, headers=headers(key))
        assert status == 200 and response["Cache-Control"] == "no-store", (status, body)
        assert key.encode() not in body and b"peer-" not in body
        rows = json.loads(body)
        assert all(set(item) == {"node", "incarnation"} for item in rows)
        peers = {int(item["node"]): item["incarnation"] for item in rows}
        assert len(peers) == len(rows)
        assert all(0 < int(epoch) < 2 ** 64 for epoch in peers.values())
        if sorted(peers) == sorted(expected):
            return peers
        assert time.monotonic() - before < 7, (peers, expected)
        time.sleep(.02)


def private_groups(binary, key, base):
    """HTTP workers trigger private local updates for independently joined views."""
    path = "/private/notify"

    def panel(client, name, ref, event="phx_join", result="ok"):
        # A client-supplied name cannot select a different private group.
        body = {"group": "other"} if event in ("pause", "resume") else {}
        client.send([ref, ref, "panel:" + name, event, body])
        assert_reply(client.receive(), ref, result)

    def version(client, name, ref, n):
        assert client.receive() == [ref, None, "panel:" + name, "updated", {"version": f"v{n}"}]

    # Each local notification spans three owner turns, mixing two
    # channels on one WebSocket with one long-polling peer.
    config = {"BLOOD_SUBSCRIBER_LIMIT": "4", "BLOOD_PRESENCE_INBOX": "4", "BLOOD_NOTIFY_BATCH": "1"}
    with patch.dict(os.environ, config), Nodes(binary, 2, protection=base) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        destinations(a, key, [2])
        destinations(b, key, [1])
        subscribe(a, key)
        subscribe(b, key)
        with Client(a, "views") as views, Client(a, "reader") as public, Client(b, "views") as remote:
            local_poll = PollClient(a, "local")
            remote_poll = PollClient(b, "remote")
            panel(views, "books", "one")
            panel(views, "totals", "two")
            for client in (local_poll, remote, remote_poll):
                panel(client, "books", "three")
            # This public subscriber joined a topic with the same name
            # as the private group. It must not receive a refresh.
            joined(public, [1])
            panel(views, "books", "one", "refresh", "error")
            post(a, "unused", path, {}, 403)
            post(a, key, path, [], 400)
            private = secrets.token_urlsafe(24)
            with ThreadPoolExecutor(max_workers=4) as workers:
                ids = list(workers.map(lambda i: post(a, key, path, {"private": private, "i": i}), range(8)))
            assert len(set(ids)) == 8
            stats(a, key, pending=0, notified=24, failed=0)
            for n in range(1, 9):
                version(views, "books", "one", n)
                version(views, "totals", "two", n)
                version(local_poll, "books", "three", n)
            heartbeat(public)
            panel(views, "books", "one", "phx_leave")
            assert views.receive()[:4] == ["one", "one", "panel:books", "phx_close"]
            post(a, key, path, {"private": private})
            version(views, "totals", "two", 9)
            version(local_poll, "books", "three", 9)
            panel(views, "books", "one")
            post(a, key, path, {"private": private})
            version(views, "totals", "two", 10)
            version(views, "books", "one", 1)
            version(local_poll, "books", "three", 10)
            stats(a, key, pending=0, notified=29, failed=0)
            # Both transports can suspend a single authorized membership.
            # A paused panel stays joined and retains its own view state.
            panel(views, "books", "one", "pause")
            panel(local_poll, "books", "three", "pause")
            post(a, key, path, {"private": private})
            version(views, "totals", "two", 11)
            stats(a, key, pending=0, notified=30, failed=0)
            heartbeat(views)
            heartbeat(local_poll)
            panel(views, "books", "one", "resume")
            panel(local_poll, "books", "three", "resume")
            post(a, key, path, {"private": private})
            version(views, "totals", "two", 12)
            version(views, "books", "one", 2)
            version(local_poll, "books", "three", 11)
            stats(a, key, pending=0, notified=33, failed=0)
            for port in (a, b):
                take(port, key, expected=204)
                mailbox(port, key, pending=0, accepted=0, dropped=0)
            # An ordinary cluster publication is still delivered to the
            # public subscriber, independent of the private group.
            post(b, key, "/publish/cluster", {"index": 1})
            assert public.receive() == event(1)
            assert take(b, key, wait=1500) == public_event(1)
            assert take(a, key, wait=1500)["payload"] == {"index": 1}
            for client in (views, local_poll, remote, remote_poll):
                heartbeat(client)
            stats(b, key, pending=0, notified=0)
    print("Concurrent private notifications refreshed local WebSocket and poll views independently.")


def reported(port, key, route, index, delivered, status=200):
    code, data, reply = http_request(port, "/receipts/" + route, "POST", encode({"index": index}), headers(key))
    assert code == status and key.encode() not in data, (route, code)
    if code == 200:
        assert reply["Cache-Control"] == "no-store"
        assert json.loads(data) == {"delivered": delivered, "refused": 0, "filtered": 0}


def channel_sources(binary, key, base):
    """A subscriber joins one channel and follows public posts on another."""
    alerts = "room:alerts"

    def ask(client, event, ref, result="ok", current="one"):
        client.send([current, ref, alerts, event, {"topic": "other"}])
        assert_reply(client.receive(), ref, result)

    def headline(client, index, current="one"):
        packet = client.receive()
        assert packet == [current, None, alerts, "headline", {"index": index}], packet

    with Nodes(binary, 2, protection=base) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        remote = destinations(a, key, [2])[2]
        destinations(b, key, [1])
        reported(a, key, "local", 0, 0)
        with Client(a, "reader") as local_ws:
            distant = PollClient(b, "viewer")
            for client in (local_ws, distant):
                ask(client, "phx_join", "one")
                ask(client, "anything", "denied", "error")
                ask(client, "watch_books", "watch")
                client.send([None, "direct", TOPIC, "state", {}])
                assert_reply(client.receive(), "direct", "error")
            assert presence(a, key) == {} and presence(b, key) == {}
            # Ordered posts to the destination and the cluster. Neither
            # listener has any direct subscribers to the books channel.
            post(a, key, "/publish/local", {"index": 1})
            post(a, key, f"/destinations/2/{remote}", {"index": 2})
            post(a, key, "/publish/cluster", {"index": 3})
            headline(local_ws, 1)
            headline(distant, 2)
            headline(local_ws, 3)
            headline(distant, 3)
            # A remote-only publication has a successful empty receipt.
            ask(local_ws, "unwatch_books", "pause")
            reported(a, key, "cluster", 48, 0)
            headline(distant, 48)
            heartbeat(local_ws)
            ask(local_ws, "watch_books", "resume")
            # No public broadcast may accept a sender reference from
            # the HTTP client. Only the saved local membership can be used.
            route = "/publish/from/"
            assert http_request(a, route + "local", "POST", encode({}))[0] == 403
            post(a, key, route + "local", {"sender": 1}, 409)
            reported(a, "invalid", "local", 0, 0, 403)
            reported(a, key, "from/local", 0, 0, 409)
            reported(a, key, "other", 0, 0, 400)
            # A real membership produces presence events on both nodes.
            # No membership or subscription metadata crosses this channel.
            with Client(a, "author") as author:
                joined(author, [1])
                post(a, key, "/publish/cluster", {"index": 4})
                assert author.receive() == event(4)
                headline(local_ws, 4)
                headline(distant, 4)
                assert call(author, "remember", "save") == {}
                post(a, key, route + "wrong", {"index": 41}, 400)
                post(a, key, route + "local", {"index": 42})
                headline(local_ws, 42)
                post(a, key, route + "cluster", {"index": 43})
                headline(local_ws, 43)
                headline(distant, 43)
                # A receipt counts both ordinary local recipients and
                # local policies. A remote delivery stays independent.
                reported(a, key, "cluster", 45, 2)
                assert author.receive() == event(45)
                headline(local_ws, 45)
                headline(distant, 45)
                reported(a, key, "from/cluster", 46, 1)
                headline(local_ws, 46)
                headline(distant, 46)
                heartbeat(author)
                stale = stats(a, key, pending=0)["stale"]
                call(author, "phx_leave", "depart")
                assert author.receive()[3] == "phx_close"
                joined(author, [1])
                # Queue admission succeeds, then the owner rejects the
                # superseded generation even with a reused join reference.
                post(a, key, route + "cluster", {"index": 44})
                stats(a, key, stale=stale + 1, pending=0)
                reported(a, key, "from/cluster", 47, 0, 410)
                stats(a, key, stale=stale + 2, pending=0)
                for target in (author, local_ws, distant):
                    heartbeat(target)
            ask(local_ws, "unwatch_books", "mute")
            distant.send(["two", "two", alerts, "phx_join", {}])
            assert distant.receive()[:4] == ["one", "one", alerts, "phx_close"]
            assert_reply(distant.receive(), "two")
            post(a, key, "/publish/local", {"index": 5})
            post(b, key, "/publish/local", {"index": 6})
            stats(a, key, pending=0)
            stats(b, key, pending=0)
            heartbeat(local_ws)
            heartbeat(distant)
            ask(distant, "watch_books", "resume", current="two")
            post(a, key, "/publish/cluster", {"index": 7})
            headline(distant, 7, current="two")
            heartbeat(local_ws)
            ask(distant, "phx_leave", "end", current="two")
            assert distant.receive()[:4] == ["two", "two", alerts, "phx_close"]
            post(b, key, "/publish/local", {"index": 8})
            stats(b, key, pending=0)
            heartbeat(distant)


def direct_delivery(binary, key, base):
    with patch.dict(os.environ, BLOOD_SUBSCRIBER_LIMIT="64"), Nodes(binary, 3, protection=base) as nodes:
        sender, chosen, other = [nodes.start(i) for i in range(1, 4)]
        for port in [sender, chosen, other]:
            subscribe(port, key)
        assert http_request(sender, "/destinations")[0] == 403
        initial = destinations(sender, key, [2, 3])
        source = destinations(chosen, key, [1, 3])[1]
        assert destinations(other, key, [1, 2])[1] == source
        old = f"/destinations/2/{initial[2]}"
        post(sender, "invalid", old, {}, 403)
        for target in ["0/5", "1/0", "2/invalid"]:
            post(sender, key, "/destinations/" + target, {}, 400)
        post(sender, key, old, [], 400)
        with ThreadPoolExecutor(max_workers=6) as tasks:
            def send(i):
                path = old if i % 2 else "/publish/cluster"
                return post(sender, key, path, {"index": i}), i

            sent = sorted(tasks.map(send, range(24)))
        # Every batch keeps its original order on the selected link.
        for _, index in sent:
            assert take(chosen, key, wait=1500) == public_event(index, 1, source)
            if index % 2 == 0:
                assert take(sender, key, wait=1500) == public_event(index)
                assert take(other, key, wait=1500) == public_event(index, 1, source)
        for port in [sender, chosen, other]:
            take(port, key, expected=204)
        nodes.stop(2, crash=True)
        destinations(sender, key, [3])
        post(sender, key, old, {"index": -1})
        stats(sender, key, stale=1)
        chosen = nodes.start(2)
        subscribe(chosen, key)
        latest = destinations(sender, key, [2, 3])
        assert latest[2] != initial[2]
        post(sender, key, old, {"index": -2})
        stats(sender, key, stale=2)
        post(sender, key, f"/destinations/2/{latest[2]}", {"index": 31})
        post(sender, key, "/publish/cluster", {"index": 32})
        assert take(chosen, key, wait=1500) == public_event(31, 1, source)
        assert take(chosen, key, wait=1500) == public_event(32, 1, source)
        assert take(other, key, wait=1500) == public_event(32, 1, source)
        assert take(sender, key, wait=1500) == public_event(32)
        stats(sender, key, delivered=0, failed=0, refused=0)

    scoped_delivery(binary, key, base)


def scoped_delivery(binary, key, base):
    routes = {
        1: [{"node": 2, "disconnects": True}, {"node": 3, "exact": [TOPIC]}],
        2: [{"node": 1, "disconnects": True}, {"node": 3}],
        3: [{"node": 1, "exact": [TOPIC]}, {"node": 2}],
    }
    with patch.dict(os.environ, BLOOD_SUBSCRIBER_LIMIT="8"), Nodes(
            binary, 3, protection=base, routes=routes) as nodes:
        sender, controls, books = [nodes.start(i) for i in range(1, 4)]
        peers = destinations(sender, key, [2, 3])
        source = destinations(books, key, [1, 2])[1]
        destinations(controls, key, [1, 3])
        assert destinations(sender, key, [3], topic=True) == {3: peers[3]}
        assert destinations(controls, key, [], topic=True) == {}
        for port in (controls, books):
            subscribe(port, key)
        post(sender, key, f"/destinations/2/{peers[2]}", {"index": 0}, 409)
        post(sender, key, f"/destinations/3/{peers[3]}", {"index": 1})
        assert take(books, key, wait=1500) == public_event(1, 1, source)
        with Client(controls, "sam") as first, Client(books, "sam") as second:
            joined(first, [2])
            joined(second, [3])
            post(sender, key, "/disconnect/cluster/sam")
            closed(first)
            post(sender, key, "/publish/cluster", {"index": 2})
            assert second.receive() == event(2)
            assert take(books, key, wait=1500) == public_event(2, 1, source)
            heartbeat(second)
        take(controls, key, expected=204)
        assert destinations(sender, key, [2, 3]) == peers
        stats(sender, key, rejected=1, failed=0, stale=0)


def task_address(port, key, name, ttl, meta, expected=201):
    status, body, response = http_request(port, f"/leases/start/{name}/{ttl}", "POST", encode(meta), headers(key))
    allowed = expected if isinstance(expected, set) else {expected}
    assert status in allowed, (name, status, body)
    if status == 201:
        assert response["Cache-Control"] == "no-store"
        data = json.loads(body)
        assert set(data) == {"slot", "ticket"}
        return f"{data['slot']}/{data['ticket']}"
    return None


def task_stats(port, key, **expected):
    until = time.monotonic() + 5
    while True:
        status, body, response = http_request(port, "/leases", headers=headers(key))
        assert status == 200 and response["Cache-Control"] == "no-store"
        assert key.encode() not in body and b"task_guest" not in body and b"phx_ref" not in body
        current = json.loads(body)
        if all(current[k] == v for k, v in expected.items()):
            return current
        assert time.monotonic() < until, (current, expected)
        time.sleep(.01)


def task_local(binary, key):
    config = {"BLOOD_LEASE_LIMIT": "2", "BLOOD_WATCH_MESSAGES": "32"}
    with patch.dict(os.environ, config), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        assert http_request(port, "/leases")[0] == 403
        task_address(port, "wrong", "task_guest", 1000, {}, 403)
        task_address(port, key, "task_guest", 0, {}, 400)
        task_address(port, key, "task_guest", 86_400_001, {}, 400)
        task_address(port, key, "task_guest", 1000, [], 400)
        task_address(port, key, "task_guest", 1000, {"phx_ref": "reserved"}, 400)
        task_address(port, key, "task_guest", 1000, {"body": "x" * 3000}, 413)
        task_stats(port, key, active=0, issued=0)
        first = task_address(port, key, "task_guest", 30000, {"status": "first"})
        with ThreadPoolExecutor(max_workers=6) as tasks:
            def start_one(index):
                return task_address(port, key, "task_guest", 30000, {"number": index}, {201, 429})

            issued = [target for target in tasks.map(start_one, range(12)) if target]
        assert len(issued) == 1 and first != issued[0]
        task_stats(port, key, active=2, issued=2)
        assert len(presence(port, key, "task_guest")["task_guest"]["metas"]) == 2
        post(port, key, "/leases/release/" + issued[0], expected=204)
        post(port, key, "/leases/release/" + issued[0], expected=410)
        before = presence(port, key, "task_guest")
        post(port, key, f"/leases/renew/{first}/30000", expected=204)
        assert presence(port, key, "task_guest") == before
        post(port, key, f"/leases/update/{first}/30000", {"phx_ref_prev": "reserved"}, 400)
        post(port, key, f"/leases/update/{first}/30000", {"state": "x" * 3000}, 413)
        assert presence(port, key, "task_guest") == before
        with Client(port, "task_guest") as ws:
            state = join(ws)
            assert len(state["task_guest"]["metas"]) == 2
            heartbeat(ws)
            post(port, key, f"/leases/update/{first}/120", {"status": "later"}, 204)
            added, removed = diff(ws)
            assert len(added) == len(removed) == 1
            previous = next(iter(removed))
            current = next(iter(added))
            assert added[current][1]["phx_ref_prev"] == previous
            assert added[current][1]["status"] == "later"
            joined_tasks, expired = diff(ws)
            assert not joined_tasks and list(expired) == [current]
            assert len(presence(port, key, "task_guest")["task_guest"]["metas"]) == 1
        task_stats(port, key, active=0, bytes=0, expired=1, released=1, renewed=1, updated=1)
        next_task = task_address(port, key, "task_guest", 30000, {})
        assert first != next_task and first.split("/")[0] == next_task.split("/")[0]
        post(port, key, f"/leases/renew/{first}/30000", expected=410)
        activity(port, key, devices=1, joins=5, leaves=4)
        ended = nodes.stop(1)
        assert ended["activity"]["devices_at_stop"] == 0
        assert ended["activity"]["leaves"] == 5


def field_patch(put=None, remove=None, expected=None):
    return {"put": put or {}, "remove": remove or [], "expected_ref": expected}


def task_patches(binary, key):
    with patch.dict(os.environ, BLOOD_LEASE_LIMIT="1"), Nodes(binary, 1) as nodes:
        owner = nodes.start(1)
        who = "task_guest"
        target = task_address(owner, key, who, 30000, {"job": "fetch", "pending": True})
        path = f"/leases/patch/{target}/30000"
        original = presence(owner, key, who)[who]["metas"][0]
        with Client(owner, "observer") as ws:
            assert join(ws)[who]["metas"] == [original]
            for bad in [field_patch(), field_patch({"phx_ref": 1}), field_patch(remove=["phx_ref_prev"]),
                        field_patch({"job": False}, ["job"]), field_patch(remove=["job", "job"])]:
                post(owner, key, path, bad, 400)
            post(owner, key, path, field_patch({"extra": "x" * 3000}), 413)
            post(owner, key, path, field_patch({"changed": True}, expected="old"), 409)
            assert presence(owner, key, who)[who]["metas"] == [original]
            heartbeat(ws)

            def change_one(index):
                post(owner, key, path, field_patch({f"count_{index}": index}), 204)

            with ThreadPoolExecutor(max_workers=4) as tasks:
                list(tasks.map(change_one, range(12)))
            previous = original["phx_ref"]
            for i in range(12):
                added, removed = diff(ws)
                assert list(removed) == [previous] and len(added) == 1
                current = next(iter(added))
                new = added[current][1]
                assert new["phx_ref_prev"] == previous and new["pending"] and new["job"] == "fetch"
                assert sum(name.startswith("count_") for name in new) == i + 1
                previous = current
            assert presence(owner, key, who)[who]["metas"] == [new]
            post(owner, key, path, field_patch({"status": "done"}, ["pending"], previous), 204)
            added, removed = diff(ws)
            assert list(removed) == [previous]
            final = next(iter(added.values()))[1]
            assert final["status"] == "done" and "pending" not in final
            assert all(final[f"count_{i}"] == i for i in range(12))
            post(owner, key, path, field_patch({"status": "replayed"}, expected=previous), 409)
            assert presence(owner, key, who)[who]["metas"] == [final]
            heartbeat(ws)
            task_stats(owner, key, updated=13, active=1)
        post(owner, key, "/leases/release/" + target, expected=204)
        post(owner, key, path, field_patch({"status": "late"}), 410)


def task_peers(binary, key, base):
    config = {"BLOOD_LEASE_LIMIT": "4", "BLOOD_WATCH_MESSAGES": "32", "BLOOD_SUBSCRIBER_LIMIT": "4"}
    with patch.dict(os.environ, config), Nodes(binary, 2, protection=base) as nodes:
        owner = nodes.start(1)
        first = task_address(owner, key, "task_guest", 30000, {"running": True})
        remote = nodes.start(2)
        activity(remote, key, devices=1, peer=1)
        subscribe(remote, key)
        client = PollClient(remote, "observer")
        state = joined(client, [1, 2])
        old = next(ref for ref in state if ref.startswith("1."))
        assert state[old][1]["running"]
        post(owner, key, f"/leases/renew/{first}/30000", expected=204)
        heartbeat(client)
        post(owner, key, f"/leases/patch/{first}/30000", field_patch({"step": "copy"}, expected=old), 204)
        added, removed = diff(client)
        assert list(removed) == [old] and len(added) == 1
        patched = next(iter(added))
        assert added[patched][1]["phx_ref_prev"] == old and added[patched][1]["running"]
        assert added[patched][1]["step"] == "copy"
        old = patched
        post(owner, key, f"/leases/update/{first}/30000", {"running": False}, 204)
        added, removed = diff(client)
        assert list(removed) == [old] and len(added) == 1
        current = next(iter(added))
        assert added[current][1]["phx_ref_prev"] == old
        take(remote, key, expected=204)
        nodes.stop(1, crash=True)
        added, removed = diff(client)
        assert not added and list(removed) == [current]
        owner = nodes.start(1)
        newer = task_address(owner, key, "task_guest", 30000, {"running": True})
        assert newer != first
        added, removed = diff(client)
        assert len(added) == 1 and not removed and current not in added
        post(owner, key, "/leases/release/" + first, expected=410)
        task_stats(owner, key, active=1)
        post(owner, key, "/leases/release/" + newer, expected=204)
        again, gone = diff(client)
        assert not again and gone == added
        task_stats(owner, key, active=0, released=1, bytes=0)
        assert presence(remote, key, "task_guest") == {}
        take(remote, key, expected=204)


def task_projection(binary, key, base):
    # Fill three snapshot pages before dialing the peer. Check individual
    # reads against the independently grouped room before and after shrink.
    with patch.dict(os.environ, BLOOD_LEASE_LIMIT="300"), Nodes(binary, 2, protection=base) as nodes:
        owner = nodes.start(1)
        names = [f"p{i}" for i in range(10000, 10257)]
        issued = [task_address(owner, key, name, 120000, {"owner": 1}) for name in names]
        target = names[42]
        original = presence(owner, key)
        assert set(original) == set(names)
        previous = original[target]["metas"][0]["phx_ref"]

        def await_state(port, ready):
            until = time.monotonic() + 8
            while True:
                groups = presence(port, key)
                if ready(groups):
                    return groups
                assert time.monotonic() < until, (len(groups), groups.get(target))
                time.sleep(.01)

        def verify(port, groups):
            for name in (names[0], names[1], target, names[63], names[64], names[-1], "absent"):
                expected = {name: groups[name]} if name in groups else {}
                assert presence(port, key, name) == expected

        verify(owner, original)
        peer = nodes.start(2)
        verify(peer, await_state(peer, lambda groups: groups == original))
        task_address(peer, key, target, 120000, {"owner": 2})
        verify(owner, await_state(owner, lambda groups: len(groups[target]["metas"]) == 2))

        # Removing a non-tail device changes the dense position of another.
        post(owner, key, "/leases/release/" + issued[0], expected=204)
        post(owner, key, f"/leases/update/{issued[42]}/120000", {"owner": 1, "rev": 2}, 204)

        def applied(groups):
            return names[0] not in groups and any(
                item.get("phx_ref_prev") == previous for item in groups.get(target, {}).get("metas", [])
            )

        before_shrink = {}
        for port in [owner, peer]:
            groups = await_state(port, applied)
            before_shrink[port] = groups
            assert len(groups) == len(names) - 1
            assert sorted(m["owner"] for m in groups[target]["metas"]) == [1, 2]
            verify(port, groups)

        # Keep 32 local devices, including the key also tracked by the
        # other owner. Neither compaction may reorder or replace a record.
        kept = set(names[1:26] + [target, names[63], names[64], names[127], names[128], *names[-2:]])
        assert len(kept) == 32
        for name, address in zip(names[1:], issued[1:]):
            if name not in kept:
                post(owner, key, "/leases/release/" + address, expected=204)
        task_stats(owner, key, active=32, released=len(names) - 32)
        post(owner, key, "/leases/release/" + issued[126], expected=410)
        for port, prior in before_shrink.items():
            expected = {name: meta for name, meta in prior.items() if name in kept}
            verify(port, await_state(port, lambda groups: groups == expected))
        previous = next(m["phx_ref"] for m in before_shrink[owner][target]["metas"] if m["owner"] == 1)
        post(owner, key, f"/leases/update/{issued[42]}/120000", {"owner": 1, "rev": 3}, 204)
        for port in [owner, peer]:
            changed = await_state(port, applied)
            assert set(changed) == kept
            assert sorted(m["owner"] for m in changed[target]["metas"]) == [1, 2]
            verify(port, changed)

        nodes.stop(2, crash=True)
        current = await_state(owner, lambda groups: len(groups[target]["metas"]) == 1)
        assert current[target]["metas"][0]["rev"] == 3
        verify(owner, current)
        peer = nodes.start(2)
        verify(peer, await_state(peer, lambda groups: groups == current))
        nodes.stop(1)
        verify(peer, await_state(peer, lambda groups: not groups))
    print("TLS Presence kept 32 of 257 devices through compaction, edits, peer loss and snapshot replay.")


def private(client, port, key):
    client.send(["1", "1", TOPIC, "phx_join", {"subscribe": True}])
    assert_reply(client.receive(), "1")
    state = client.receive()
    assert state[:4] == ["1", None, TOPIC, "presence_state"]
    assert list(state[4]) == ["sam"]
    post(port, key, "/private/reply", {"late": True}, 409)
    post(port, key, "/private/push", {"ready": True})
    assert client.receive() == ["1", None, TOPIC, "notice", {"ready": True}]
    assert call(client, "state", "2") == {}
    call(client, "change", "3", status="error")
    call(client, "inspect", "forged", status="error")
    call(client, "remember", "4")
    post(port, key, "/private/reply", {}, 409)
    post(port, key, "/private/push", {"count": 1})
    assert client.receive() == ["1", None, TOPIC, "notice", {"count": 1}]
    post(port, key, "/private/info", {"count": 2})
    updated = {"last": {"count": 2}}
    assert client.receive() == ["1", None, TOPIC, "updated", updated]
    assert call(client, "state", "5") == updated
    with ThreadPoolExecutor(max_workers=8) as tasks:
        pending = [tasks.submit(query, port, key, {"n": i}) for i in range(24)]
        heartbeat(client)
        for i, result in enumerate(pending):
            assert result.result(timeout=5) == {"query": {"n": i}, **updated}
    stats(port, key, answered=25, timeouts=0)
    with ThreadPoolExecutor(max_workers=8) as tasks:
        pending = []
        for i in range(8):
            pending.append((tasks.submit(query, port, key, {"n": i}), {"query": {"n": i}, **updated}))
            pending.append((tasks.submit(presence, port, key, "sam"), state[4]))
            pending.append((tasks.submit(presence, port, key, "absent"), {}))
        heartbeat(client)
        for result, expected in pending:
            assert result.result(timeout=5) == expected
    stats(port, key, answered=49, timeouts=0)

    # The same application event is routed separately from info. The
    # mailbox ticket determines order, independent of HTTP completion.
    def cast(index):
        return post(port, key, "/private/cast", {"count": index}), index

    with ThreadPoolExecutor(max_workers=6) as senders:
        messages = sorted(senders.map(cast, range(12)))
    for _, index in messages:
        assert client.receive() == ["1", None, TOPIC, "casted", {"last": {"count": index}}]
    assert call(client, "state", "after-casts") == {"last": {"count": messages[-1][1]}}
    client.send(["1", "6", TOPIC, "delay", {}])
    heartbeat(client)

    def acknowledge(i):
        code = http_request(port, "/private/reply", "POST", encode({"result": i}), headers(key))[0]
        return code, i

    with ThreadPoolExecutor(max_workers=4) as workers:
        outcomes = sorted(workers.map(acknowledge, range(4)))
    assert [status for status, _ in outcomes] == [202, 409, 409, 409], outcomes
    reply = client.receive()
    assert_reply(reply, "6")
    assert reply[4]["response"] == {"result": outcomes[0][1]}
    client.send(["1", "9", TOPIC, "delay", {}])
    heartbeat(client)
    call(client, "phx_leave", "7")
    assert client.receive()[3] == "phx_close"
    join(client)  # Reuse the same client-supplied reference.
    before = stats(port, key)["stale"]
    post(port, key, "/private/push", {"late": True})
    post(port, key, "/private/info", {"late": True})
    post(port, key, "/private/cast", {"late": True})
    post(port, key, "/private/reply", {"late": True})
    post(port, key, "/private/call", {"late": True}, 410)
    stats(port, key, stale=before + 5)
    assert call(client, "state", "8") == {}


def local(binary, key, websocket):
    with Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        assert http_request(port, "/stats")[0] == 403
        assert http_request(port, "/presence-events", headers=headers(key))[0] == 404
        assert http_request(port, "/timer-stats", headers=headers(key))[0] == 404
        assert http_request(port, "/leases", headers=headers(key))[0] == 404
        assert http_request(port, "/subscriptions/0", headers=headers(key))[0] == 404
        assert http_request(port, "/presence")[0] == 403
        assert http_request(port, "/presence/sam")[0] == 403
        assert presence(port, key) == {}
        post(port, "unused", "/publish/local", {}, 403)
        post(port, key, "/publish/unknown", {}, 400)
        post(port, key, "/private/push", {}, 409)
        post(port, key, "/private/cast", {}, 409)
        post(port, "unused", "/private/cast", {}, 403)
        post(port, key, "/disconnect/local/sam/poll", {}, 404)
        post(port, key, "/publish/cluster", {}, 409)
        assert http_request(port, "/destinations", headers=headers(key))[0] == 409
        post(port, key, "/destinations/2/44", {}, 409)
        post(port, key, "/disconnect/cluster/sam", {}, 409)
        post(port, key, "/publish/local", [1, 2], 400)
        post(port, key, "/publish/local", {"long": "a" * 65536}, 413)
        if websocket:
            with Client(port, "sam") as client:
                private(client, port, key)
        else:
            private(PollClient(port, "sam"), port, key)
        ended = nodes.stop(1)
        assert ended["notified"] == 13 and ended["stale"] == 5
        assert ended["accepted"] == ended["applied"] + ended["stale"] + ended["discarded"]
        assert ended["pending"] == ended["bytes"] == ended["failed"] == 0


def closed(client):
    packet = client.receive(8)
    assert struct.unpack("!H", packet[:2])[0] == 1008, packet


def event(index):
    return [None, None, TOPIC, "message", {"index": index}]


def ordered(owner, remote, witness, port, key):
    # A request stalled halfway through its body uses no publisher slot.
    with socket.create_connection((HOST, port), timeout=5) as slow:
        slow.sendall((f"POST /publish/local HTTP/1.1\r\nHost: {HOST}:{port}\r\n"
                      "Content-Length: 500\r\nContent-Type: application/json\r\n\r\n{").encode())
        heartbeat(owner)
        post(port, key, "/publish/local", {"index": -1})
        assert owner.receive() == event(-1)
        with ThreadPoolExecutor(max_workers=8) as threads:
            def publish(i):
                return post(port, key, "/publish/cluster", {"index": i}), i

            published = sorted(threads.map(publish, range(24)))
        assert [ticket for ticket, _ in published] == list(range(2, 26))
        for _, i in published:
            for receiver in [owner, remote, witness]:
                assert receiver.receive() == event(i)
        stats(port, key, accepted=25, applied=25, pending=0, failed=0, stale=0)


def cluster(binary, key, base):
    with Nodes(binary, 2, protection=base) as nodes:
        a = nodes.start(1)
        b = nodes.start(2)
        with Client(a, "sam") as here, Client(b, "pat") as witness:
            joined(here, [1])
            seen = joined(witness, [1, 2])
            assert_join(here, seen, 2)
            remote = PollClient(b, "sam")
            seen = joined(remote, [1, 2, 2])
            assert_join(here, seen, 2)
            assert_join(witness, seen, 2)
            ordered(here, remote, witness, a, key)
            actual = presence(a, key)
            assert set(actual) == {"sam", "pat"}
            assert len(actual["sam"]["metas"]) == 2 and len(actual["pat"]["metas"]) == 1
            assert presence(a, key, "sam") == {"sam": actual["sam"]}
            post(a, key, "/disconnect/local/sam")
            closed(here)
            for client in [remote, witness]:
                added, removed = diff(client)
                assert not added and len(removed) == 1 and next(iter(removed)).startswith("1.")
                heartbeat(client)

            remaining = presence(a, key, "sam")
            assert len(remaining["sam"]["metas"]) == 1
            assert remaining["sam"]["metas"][0]["phx_ref"].startswith("2.")
            with Client(a, "sam") as replacement:
                seen = joined(replacement, [1, 2, 2])
                assert_join(remote, seen, 1)
                assert_join(witness, seen, 1)
                with ThreadPoolExecutor(max_workers=1) as threads:
                    pending = threads.submit(poll, b, remote.query)
                    post(a, key, "/disconnect/cluster/sam")
                    closed(replacement)
                    status, _, messages = pending.result(timeout=5)
                    assert status == 410 and not messages, (status, messages)
                assert poll(b, remote.query)[0] == 410
                departed = []
                for _ in range(2):
                    added, removed = diff(witness)
                    assert not added and len(removed) == 1
                    departed.extend(name for name, _ in removed.values())
                assert departed == ["sam", "sam"]
                heartbeat(witness)
                post(a, key, "/publish/cluster", {"index": 42})
                assert witness.receive() == event(42)
                stats(a, key, disconnected=2, failed=0)
                stats(b, key, disconnected=1, failed=0, accepted=0)
                assert presence(b, key, "sam") == {}
                assert presence(b, key) == {"pat": actual["pat"]}
        for node in [1, 2]:
            end = nodes.stop(node)
            assert end["pending"] == end["bytes"] == end["discarded"] == 0


def assignment_groups(binary, key, base):
    with patch.dict(os.environ, BLOOD_SOCKET_GROUPS="1"), Nodes(
            binary, 2, protection=base, distinct_ips=sys.platform.startswith("linux")) as nodes:
        a = nodes.start(1)
        b = nodes.start(2)
        with Client(a, "left") as here, Client(b, "right") as there:
            joined(here, [1])
            seen = joined(there, [1, 2])
            assert_join(here, seen, 2)
            with Client(a, "sam") as local_ws, Client(b, "sam") as remote_ws:
                local_poll = PollClient(a, "sam")
                remote_poll = PollClient(b, "sam")
                post(a, key, "/disconnect/local/sam/invalid", {}, 400)
                post(a, "unused", "/disconnect/cluster/sam/ws", {}, 403)
                post(a, key, "/disconnect/local/sam/poll")
                stats(a, key, disconnected=1, failed=0)
                assert poll(a, local_poll.query)[0] == 410
                for client in [local_ws, remote_ws, remote_poll]:
                    heartbeat(client)
                post(a, key, "/disconnect/cluster/sam/ws")
                closed(local_ws)
                closed(remote_ws)
                heartbeat(remote_poll)
                # The wider account policy still disconnects every device.
                post(a, key, "/disconnect/cluster/sam")
                stats(b, key, disconnected=2, failed=0)
                assert poll(b, remote_poll.query)[0] == 410
                stats(a, key, disconnected=2, failed=0)
                heartbeat(here)
                heartbeat(there)
        for node in [1, 2]:
            assert nodes.stop(node)["pending"] == 0
    if nodes.peer_ips:
        nodes.assert_released()


def measure(binary, key, count, size, *, base=None):
    with Nodes(binary, 2 if base else 1, protection=base) as nodes:
        origin = nodes.start(1)
        target = nodes.start(2) if base else origin
        route = "/publish/cluster" if base else "/publish/local"
        with Client(origin, "publisher") as sender, Client(target, "receiver") as observer:
            if base:
                joined(sender, [1])
                seen = joined(observer, [1, 2])
                assert_join(sender, seen, 2)
            else:
                assert set(join(sender)) == {"publisher"}
                assert set(join(observer)) == {"publisher", "receiver"}
                added, removed = diff(sender)
                assert len(added) == 1 and not removed
            payload = {"bytes": "x" * size}
            packet = [None, None, TOPIC, "message", payload]
            encoded = encode(payload)
            samples = []
            admitted = []
            http_conn = http.client.HTTPConnection(HOST, origin, timeout=5)
            try:
                for i in range(count + 50):
                    started = time.perf_counter_ns()
                    http_conn.request("POST", route, body=encoded, headers=headers(key))
                    response = http_conn.getresponse()
                    assert response.status == 202 and int(response.read()) == i + 1
                    ack = time.perf_counter_ns()
                    assert observer.receive() == packet
                    delivered = time.perf_counter_ns()
                    assert sender.receive() == packet
                    if i >= 50:
                        admitted.append(ack - started)
                        samples.append(delivered - started)
            finally:
                http_conn.close()
            return {"request_to_ack": timing(admitted), "request_to_both": timing(samples)}


def measure_subscribers(binary, key, count, size, receivers):
    """Compare the same HTTP-to-WebSocket path with zero to two extra task inboxes."""
    limit = 32 if receivers else 0
    with patch.dict(os.environ, BLOOD_SUBSCRIBER_LIMIT=str(limit)), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        for slot in range(receivers):
            subscribe(port, key, slot)
        with Client(port, "receiver") as reader:
            join(reader)
            samples, accepted = [], []
            connection = http.client.HTTPConnection(HOST, port, timeout=5)
            try:
                for i in range(count + 32):
                    body = {"index": i, "bytes": "x" * size}
                    packet = encode(body)
                    started = time.perf_counter_ns()
                    connection.request("POST", "/publish/local", body=packet, headers=headers(key))
                    response = connection.getresponse()
                    assert response.status == 202 and int(response.read()) == i + 1
                    ack = time.perf_counter_ns()
                    assert reader.receive() == [None, None, TOPIC, "message", body]
                    done = time.perf_counter_ns()
                    if i >= 32:
                        accepted.append(ack - started)
                        samples.append(done - started)
                    # Verify and drain each full batch outside the timed portion.
                    if (i + 1) % 32 == 0 or i == count + 31:
                        for slot in range(receivers):
                            for seq in range(i - (i % 32), i + 1):
                                connection.request("POST", f"/subscriptions/{slot}/take/1000", headers=headers(key))
                                delivery = connection.getresponse()
                                assert delivery.status == 200
                                assert json.loads(delivery.read())["payload"] == {"index": seq, "bytes": "x" * size}
            finally:
                connection.close()
            for slot in range(receivers):
                mailbox(port, key, slot, accepted=count + 32, dropped=0, pending=0)
            return {"receivers": receivers, "payload_bytes": size, "samples": count,
                    "request_to_ack": timing(accepted), "request_to_socket": timing(samples)}


def measure_queries(binary, key, count, size):
    with Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        with Client(port, "reader") as reader:
            join(reader)
            call(reader, "remember", "save")
            requests = {"body": "x" * size}
            encoded = encode(requests)
            samples = []
            connection = http.client.HTTPConnection(HOST, port, timeout=5)
            try:
                for i in range(count + 50):
                    started = time.perf_counter_ns()
                    connection.request("POST", "/private/call", body=encoded, headers=headers(key))
                    reply = connection.getresponse()
                    payload = reply.read()
                    elapsed = time.perf_counter_ns() - started
                    assert reply.status == 200 and json.loads(payload) == {"query": requests}
                    if i >= 50:
                        samples.append(elapsed)
            finally:
                connection.close()
            stats(port, key, answered=count + 50, pending=0, failed=0)
            return timing(samples)


def measure_timers(binary, key, count, parked, delay_ms=5):
    """Measure request, acknowledgement and verified delivery on separate connections."""
    with patch.dict(os.environ, BLOOD_TIMER_LIMIT=str(parked + 1)), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        with Client(port, "reader") as reader:
            join(reader)
            call(reader, "remember", "save")
            connection = http.client.HTTPConnection(HOST, port, timeout=5)

            def schedule(delay, packet, ticket):
                connection.request("POST", f"/private/later/{delay}", body=packet, headers=headers(key))
                response = connection.getresponse()
                assert response.status == 202 and int(response.read()) == ticket

            accepted, excess = [], []
            try:
                for i in range(parked):
                    schedule(86_400_000, b"{}", i + 1)
                for i in range(count + 20):
                    body = {"sequence": i}
                    packet = encode(body)
                    started = time.perf_counter_ns()
                    schedule(delay_ms, packet, parked + 1 + i)
                    ack = time.perf_counter_ns()
                    message = reader.receive()
                    done = time.perf_counter_ns()
                    assert message == ["1", None, TOPIC, "updated", {"last": body}]
                    missed = done - started - delay_ms * 1_000_000
                    assert missed >= 0
                    if i >= 20:
                        accepted.append(ack - started)
                        excess.append(missed)
            finally:
                connection.close()
            timers(port, key, notified=count + 20, pending=parked)
            return {"delay_ms": delay_ms, "parked": parked, "samples": count,
                    "request_to_ack": timing(accepted), "roundtrip_minus_delay": timing(excess)}


def browser(binary, base):
    config = {"BLOOD_TIMER_LIMIT": "8", "BLOOD_SUBSCRIBER_LIMIT": "8", "BLOOD_LEASE_LIMIT": "4",
              "BLOOD_SOCKET_GROUPS": "1", "BLOOD_NOTIFY_BATCH": "1"}
    with patch.dict(os.environ, config), Nodes(binary, 2, protection=base) as nodes:
        env = dict(os.environ, BLOOD_NODE_A=str(nodes.start(1)), BLOOD_NODE_B=str(nodes.start(2)))
        script = Path(__file__).resolve().parents[1] / "chat" / "publisher_client.mjs"
        subprocess.run(["node", script], env=env, check=True, timeout=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=0)
    parser.add_argument("--timer-samples", type=int, default=0)
    parser.add_argument("--subscriber-samples", type=int, default=0)
    parser.add_argument("--rounds", type=int, default=1,
                        help="repeat the subscriber or timer benchmark in alternating order")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--projection-only", action="store_true", help="run only multi-page Presence recovery")
    args = parser.parse_args()
    counts = [args.samples, args.timer_samples, args.subscriber_samples]
    if args.projection_only and (any(counts) or args.browser):
        parser.error("--projection-only runs independently of the browser and benchmarks")
    if min(counts) < 0 or sum(count > 0 for count in counts) > 1:
        parser.error("choose one nonnegative sample count")
    if args.rounds < 1 or (args.rounds != 1 and not (args.timer_samples or args.subscriber_samples)):
        parser.error("positive rounds apply only to subscriber and timer samples")
    key = secrets.token_urlsafe(32)
    with patch.dict(os.environ, BLOOD_PUBLISH_KEY=key, BLOOD_PUBLISH_LIMIT="256", BLOOD_SOCKET_GROUPS="0",
                    BLOOD_WATCH_MESSAGES="0", BLOOD_TIMER_LIMIT="0", BLOOD_PRESENCE_INBOX="0",
                    BLOOD_SUBSCRIBER_LIMIT="0"), TemporaryDirectory() as d:
        if args.projection_only:
            task_projection(args.binary, key, identities(d, 2))
            return
        if args.subscriber_samples:
            variants = [(size, receivers) for size in (32, 1024) for receivers in range(3)]
            for turn in range(args.rounds):
                for size, receivers in variants:
                    result = measure_subscribers(args.binary, key, args.subscriber_samples, size, receivers)
                    print(json.dumps({"round": turn + 1, **result}), flush=True)
                variants.reverse()
            return
        if args.timer_samples:
            for turn in range(args.rounds):
                for parked in ((128, 0) if turn % 2 else (0, 128)):
                    result = measure_timers(args.binary, key, args.timer_samples, parked)
                    print(json.dumps({"round": turn + 1, **result}), flush=True)
            return
        base = identities(d, 2 if args.samples else 3)
        if not args.samples:
            local(args.binary, key, True)
            local(args.binary, key, False)
            cluster(args.binary, key, base)
            assignment_groups(args.binary, key, base)
            scheduled(args.binary, key, True)
            scheduled(args.binary, key, False)
            watch_local(args.binary, key)
            queued_observer(args.binary, key)
            watch_peer(args.binary, key, base)
            server_subscriptions(args.binary, key)
            server_subscription_peers(args.binary, key, base)
            channel_sources(args.binary, key, base)
            private_groups(args.binary, key, base)
            direct_delivery(args.binary, key, base)
            task_local(args.binary, key)
            task_patches(args.binary, key)
            task_peers(args.binary, key, base)
            task_projection(args.binary, key, base)
            if args.browser:
                browser(args.binary, base)
            print("Publisher passed on local and encrypted peer links, WebSocket and long-poll.")
        else:
            for size in [32, 1024]:
                queries = measure_queries(args.binary, key, args.samples, size)
                print(json.dumps({"scope": "call", "payload_bytes": size, "samples": args.samples,
                                  "request_to_answer": queries}))
                for scope in ["local", "cluster"]:
                    result = measure(args.binary, key, args.samples, size, base=base if scope == "cluster" else None)
                    print(json.dumps({"scope": scope, "payload_bytes": size, "samples": args.samples, **result}))


if __name__ == "__main__":
    with patch.dict(os.environ, BLOOD_LEASE_LIMIT="0"):
        main()
