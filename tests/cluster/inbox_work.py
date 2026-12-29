"""Exercise the optional channel inbox worker adapter on the publisher listener."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, Nodes, PollClient, TOPIC, assert_reply, http_request, join
from identities import identities
from publisher import browser, call, headers, heartbeat, post, query, stats


def settings(key, workers, delay):
    return {
        "BLOOD_PUBLISH_KEY": key, "BLOOD_PUBLISH_LIMIT": "256", "BLOOD_WATCH_MESSAGES": "0",
        "BLOOD_NOTIFY_ORDER": "membership", "BLOOD_TIMER_LIMIT": "0", "BLOOD_SUBSCRIBER_LIMIT": "0", "BLOOD_SOCKET_GROUPS": "1",
        "BLOOD_INBOX_WORKERS": str(workers), "BLOOD_INBOX_DELAY_MS": str(delay), "BLOOD_NOTIFY_BATCH": "0",
    }


@contextmanager
def server(binary, key, delay):
    with patch.dict(os.environ, settings(key, 2, delay)), Nodes(binary, 1) as nodes:
        yield nodes.start(1)


def work(port, key, **expected):
    until = time.monotonic() + 6
    while True:
        code, data, response = http_request(port, "/inbox-work", headers=headers(key))
        assert code == 200 and response["Cache-Control"] == "no-store", (code, data)
        assert key.encode() not in data and b"room:" not in data
        values = json.loads(data)
        if all(values[k] == value for k, value in expected.items()):
            return values
        assert time.monotonic() < until, (expected, values)
        time.sleep(.004)


def connect(port, websocket):
    return Client(port, "reader") if websocket else nullcontext(PollClient(port, "reader"))


def remember(reader):
    assert list(join(reader)) == ["reader"]
    assert call(reader, "remember", "save") == {}


def control(peer, event):
    peer.send(["p", "p", "panel:books", event, {}])
    assert_reply(peer.receive(), "p")


def panel_counts(readers):
    """Use a heartbeat as a per-reader boundary after outstanding work reached zero."""
    counts = []
    for reader in readers:
        reader.send([None, "done", "phoenix", "heartbeat", {}])
        count = 0
        while True:
            message = reader.receive()
            if message[3] == "phx_reply":
                assert_reply(message, "done")
                break
            count += 1
            assert message == ["p", None, "panel:books", "updated", {"version": f"v{count}"}]
        counts.append(count)
    return counts


def ordered(binary, key, websocket):
    with server(binary, key, 250) as port, connect(port, websocket) as reader, Client(port, "other") as other:
        assert http_request(port, "/inbox-work")[0] == 403
        remember(reader)
        # The client cannot impersonate a private change or cause worker admission.
        call(reader, "change", "forged", status="error")
        work(port, key, submitted=0)
        post(port, key, "/private/info", {"index": 1})
        work(port, key, pending=1, active=1)
        post(port, key, "/private/cast", {"index": 2})
        work(port, key, pending=2)
        reader.send(["1", "read", TOPIC, "state", {}])
        work(port, key, pending=3, active=1)
        heartbeat(other)
        # Another connection and the socket owner remained available even
        # with the first server callback still waiting.
        assert work(port, key)["pending"] > 0
        assert reader.receive() == ["1", None, TOPIC, "updated", {"last": {"index": 1}}]
        assert reader.receive() == ["1", None, TOPIC, "casted", {"last": {"index": 2}}]
        reply = reader.receive()
        assert_reply(reply, "read")
        assert reply[4]["response"] == {"last": {"index": 2}}
        work(port, key, pending=0, completed=3, input_bytes=0)

        # A pause and immediate resume change group membership without
        # replacing the channel generation or join reference.
        control(reader, "phx_join")
        post(port, key, "/private/notify", {"ignored": True})
        post(port, key, "/private/notify", {"ignored": True})
        work(port, key, pending=2, active=1)
        control(reader, "pause")
        control(reader, "resume")
        post(port, key, "/private/notify", {"current": True})
        assert reader.receive() == ["p", None, "panel:books", "updated", {"version": "v1"}]
        work(port, key, pending=0, completed=4, cancelled=2, input_bytes=0)
        heartbeat(reader)


def ordered_calls(binary, key, websocket):
    # Two private calls wait behind two different state changes. HTTP
    # workers wait for private results. No result appears in the socket.
    with server(binary, key, 260) as port, connect(port, websocket) as reader, Client(port, "other") as other:
        remember(reader)
        call(reader, "inspect", "forged", status="error")
        work(port, key, submitted=0)
        with ThreadPoolExecutor(max_workers=2) as tasks:
            post(port, key, "/private/info", {"index": 1})
            work(port, key, pending=1, active=1)
            first = tasks.submit(query, port, key, {"private": 1})
            work(port, key, pending=2, active=1)
            post(port, key, "/private/cast", {"index": 2})
            work(port, key, pending=3, active=1)
            second = tasks.submit(query, port, key, {"private": 2})
            work(port, key, pending=4, active=1)
            post(port, key, "/private/call", {"extra": True}, 429)
            heartbeat(other)
            assert not second.done()
            assert reader.receive() == ["1", None, TOPIC, "updated", {"last": {"index": 1}}]
            assert first.result(timeout=4) == {"query": {"private": 1}, "last": {"index": 1}}
            assert reader.receive() == ["1", None, TOPIC, "casted", {"last": {"index": 2}}]
            assert second.result(timeout=4) == {"query": {"private": 2}, "last": {"index": 2}}
        work(port, key, pending=0, completed=4, rejected=1, input_bytes=0)
        stats(port, key, deferred_calls=2, answered=0, failed=1)
        heartbeat(reader)


def stale_calls(binary, key, websocket):
    # The same peer can reuse its old join reference. Neither an active
    # nor a queued call can answer from the replacement membership.
    with server(binary, key, 650) as port, connect(port, websocket) as reader:
        remember(reader)
        with ThreadPoolExecutor(max_workers=2) as tasks:
            pending = []
            for i in (1, 2):
                pending.append(tasks.submit(post, port, key, "/private/call", {"old": i}, 410))
                work(port, key, pending=i, active=1)
            call(reader, "phx_leave", "left")
            assert reader.receive()[3] == "phx_close"
            for result in pending:
                result.result(timeout=4)
        remember(reader)
        work(port, key, pending=0, cancelled=2, input_bytes=0)
        assert query(port, key, {"fresh": True}) == {"query": {"fresh": True}}
        heartbeat(reader)


def independent_calls(binary, key):
    # Save a WebSocket target, then switch the address book to a poll
    # target while the first call waits behind the WebSocket update.
    with server(binary, key, 400) as port, Client(port, "reader") as first:
        remember(first)
        second = PollClient(port, "second")
        assert set(join(second)) == {"reader", "second"}
        assert first.receive()[3] == "presence_diff"
        with ThreadPoolExecutor(max_workers=2) as tasks:
            post(port, key, "/private/info", {"owner": "reader"})
            work(port, key, pending=1, active=1)
            older = tasks.submit(query, port, key, {"websocket": True})
            work(port, key, pending=2, active=1)
            assert call(second, "remember", "change") == {}
            newer = tasks.submit(query, port, key, {"poll": True})
            work(port, key, pending=3, active=2)
            assert newer.result(timeout=4) == {"query": {"poll": True}}
            assert older.result(timeout=4) == {"query": {"websocket": True}, "last": {"owner": "reader"}}
        assert first.receive() == ["1", None, TOPIC, "updated", {"last": {"owner": "reader"}}]
        work(port, key, pending=0, completed=3, input_bytes=0)
        stats(port, key, deferred_calls=2, answered=0, failed=0)
        heartbeat(first)
        heartbeat(second)


def shutdown_calls(binary, key):
    # The listener retires poll sessions at the start of drain. The HTTP
    # workers must therefore wake before the outer pool scope exits.
    with patch.dict(os.environ, settings(key, 1, 2000)), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        reader = PollClient(port, "reader")
        remember(reader)
        with ThreadPoolExecutor(max_workers=2) as tasks:
            replies = []
            for index in (1, 2):
                replies.append(tasks.submit(post, port, key, "/private/call", {"pending": index}, 410))
                work(port, key, pending=index, active=1)
            final = nodes.stop(1)
            for reply in replies:
                reply.result(timeout=4)
            assert final["pending"] == 0 and final["deferred_calls"] == 2 and final["timeouts"] == 0


def bounded_calls(binary, key):
    with server(binary, key, 0) as port, connect(port, True) as reader:
        remember(reader)
        post(port, key, "/private/call", {"large": "x" * 35_000}, 413)
        assert query(port, key, {"ok": True}) == {"query": {"ok": True}}
        work(port, key, pending=0, input_bytes=0, too_large=1, completed=1)
        heartbeat(reader)
    with server(binary, key, 2000) as port, connect(port, False) as reader:
        remember(reader)
        post(port, key, "/private/call", {"late": True}, 504)
        work(port, key, pending=0, input_bytes=0, timed_out=1)
        stats(port, key, deferred_calls=1, timeouts=1)
        heartbeat(reader)


def saturated_group(binary, key, websocket):
    with server(binary, key, 900) as port, connect(port, websocket) as reader:
        control(reader, "phx_join")
        for i in range(4):
            post(port, key, "/private/notify", {"old": i})
        before = work(port, key, pending=4, active=1)
        control(reader, "pause")
        control(reader, "resume")
        # An active job owns at most one slot while cooperative cancellation
        # finishes. The waiting three were retired before pause completed.
        reset = work(port, key)
        assert reset["pending"] <= 1 and reset["cancelled"] == 4, reset
        assert reset["input_bytes"] < before["input_bytes"]
        post(port, key, "/private/notify", {"current": True})
        work(port, key, submitted=5, rejected=0)
        assert reader.receive() == ["p", None, "panel:books", "updated", {"version": "v1"}]
        work(port, key, pending=0, input_bytes=0, completed=1, cancelled=4)
        heartbeat(reader)


def overload(binary, key, websocket):
    with server(binary, key, 900) as port, connect(port, websocket) as reader, Client(port, "other") as other:
        remember(reader)
        # The producer's HTTP 202 acknowledges its own FIFO. The owner
        # reports per-channel refusals separately from transport overflow.
        for i in range(5):
            post(port, key, "/private/info", {"old": i})
        work(port, key, pending=4, rejected=1, active=1)
        heartbeat(other)
        call(reader, "phx_leave", "leave")
        assert reader.receive()[3] == "phx_close"
        remember(reader)
        work(port, key, pending=0, cancelled=4, input_bytes=0)
        assert call(reader, "state", "read") == {}
        # The second large input exceeds the shared compact queue budget.
        # The first result exceeds the smaller output budget. Neither
        # failure can send a reply or apply state to the client.
        value = {"items": "x" * 49_152}
        post(port, key, "/private/info", value)
        work(port, key, pending=1, active=1)
        post(port, key, "/private/cast", value)
        work(port, key, rejected=2, input_rejected=1)
        work(port, key, too_large=1, pending=0, input_bytes=0)
        heartbeat(reader)
        assert call(reader, "state", "check") == {}


def expiry(binary, key):
    with patch.dict(os.environ, settings(key, 1, 2000)), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        with Client(port, "reader") as reader:
            remember(reader)
            post(port, key, "/private/cast", {"late": 1})
            work(port, key, timed_out=1, pending=0, input_bytes=0)
            heartbeat(reader)
            assert call(reader, "state", "unchanged") == {}
            post(port, key, "/private/info", {"running": 2})
            post(port, key, "/private/cast", {"waiting": 3})
            work(port, key, pending=2, active=1)
            assert nodes.stop(1)["pending"] == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    key = secrets.token_urlsafe(32)
    for ws in (True, False):
        ordered(args.binary, key, ws)
        ordered_calls(args.binary, key, ws)
        stale_calls(args.binary, key, ws)
        saturated_group(args.binary, key, ws)
        overload(args.binary, key, ws)
        print(("WebSocket" if ws else "LongPoll") + " passed ordering, private calls, group replacement and overload", flush=True)
    independent_calls(args.binary, key)
    shutdown_calls(args.binary, key)
    bounded_calls(args.binary, key)
    expiry(args.binary, key)
    print("Server messages expired without a client reply and shutdown joined active work.", flush=True)
    if args.browser:
        with patch.dict(os.environ, settings(key, 2, 40)), TemporaryDirectory() as directory:
            browser(args.binary, identities(directory, 2))
