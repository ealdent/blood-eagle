"""Check that staged WebSocket closes share the existing listener shutdown deadline."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
import json
from pathlib import Path
from select import select
import struct
import sys
import time

sys.dont_write_bytecode = True
from listener import Client, TOPIC, http_request, join, listener, poll


def next_batch(waiting, *, check_eof=False):
    readers, _, _ = select(list(waiting), [], [], 5)
    assert readers, "timed out waiting for going-away notifications"
    for stream in readers:
        client = waiting.pop(stream)
        code, = struct.unpack(">H", client.receive(8))
        assert code == 1001, code
        if check_eof:
            assert client.incoming.read(1) == b""


def connected(stack, port, count, **options):
    clients = [stack.enter_context(Client(port, f"p{i}", **options)) for i in range(count)]
    return {client.sock: client for client in clients}


def joined(stack, port, count):
    clients = []
    for i in range(count):
        client = stack.enter_context(Client(port, f"p{i}"))
        assert len(join(client)) == i + 1
        for old in clients:
            assert old.receive()[3] == "presence_diff"
        clients.append(client)
    return {c.sock: c for c in clients}


def departures(binary, count=17, size=8):
    """Count real frames in a quiescent room across listener revisions."""
    with listener(binary, BLOOD_THREADS="4", BLOOD_DRAIN_MS="2400", BLOOD_WS_DRAIN_BATCH=str(size),
                  BLOOD_WS_DRAIN_INTERVAL_MS="300") as (port, process), ExitStack() as stack:
        waiting = joined(stack, port, count)
        process.terminate()
        packets = []
        for client in waiting.values():
            diffs = 0
            while client.incoming.peek(1)[:1] == b"\x81":
                message = client.receive()
                assert message[3] == "presence_diff" and message[4]["leaves"] and not message[4]["joins"]
                diffs += 1
            assert client.receive(8) == b"\x03\xe9"
            packets.append(diffs)
        assert process.wait(timeout=4) == 0
    return {"binary": Path(binary).name, "readers": count, "batch": size,
            "departure_frames": sum(packets), "frames_per_reader": packets, "going_away": len(packets)}


def verify(binary):
    options = dict(BLOOD_THREADS="4", BLOOD_DELAY_MS="250", BLOOD_DRAIN_MS="2400",
                   BLOOD_WS_DRAIN_BATCH="2", BLOOD_WS_DRAIN_INTERVAL_MS="300")
    with listener(binary, **options) as (port, process), ExitStack() as stack:
        waiting = connected(stack, port, 5)
        status, token, messages = poll(port, "name=parked&token=null")
        assert status == 410 and token and messages == []
        with ThreadPoolExecutor(max_workers=3) as pool:
            request = pool.submit(http_request, port, "/rooms/books")
            until = time.monotonic() + 4
            while http_request(port, "/health")[2]["X-Room-Lookups"] != "1":
                assert time.monotonic() < until, "HTTP worker never started"
            # The second GET can only return 500 once the first is parked.
            polls = [pool.submit(poll, port, "token=" + token) for _ in range(2)]
            done, running = wait(polls, timeout=4, return_when=FIRST_COMPLETED)
            assert len(done) == len(running) == 1
            assert done.pop().result() == (500, "", [])
            started = time.monotonic()
            process.terminate()
            assert running.pop().result(timeout=4) == (410, "", [])
            while waiting:
                next_batch(waiting)
            elapsed = time.monotonic() - started
            # Five sockets in batches of two require two intervals.
            # Exact grouping and clamping use deterministic native tests.
            assert elapsed >= .5, elapsed
            assert request.result(timeout=4)[0] == 200
            assert process.wait(timeout=5) == 0

    # Each room member has consumed the admission snapshots and diffs.
    # Departures during whole-owner shutdown must not fill the mailboxes
    # of subsequent groups, including departures from long polling.
    options.update(BLOOD_WS_DRAIN_BATCH="8", BLOOD_WS_DRAIN_INTERVAL_MS="150")
    with listener(binary, **options) as (port, process), ExitStack() as stack:
        waiting = joined(stack, port, 17)
        status, token, _ = poll(port, "name=visitor")
        assert status == 410 and token
        assert poll(port, "token=" + token, ["j", "j", TOPIC, "phx_join", {}])[0] == 200
        for client in waiting.values():
            assert "visitor" in client.receive()[4]["joins"]
        process.terminate()
        while waiting:
            next_batch(waiting)
        assert process.wait(timeout=4) == 0

    # A second signal skips pending batches, even with a long interval.
    options.update(BLOOD_DRAIN_MS="18000", BLOOD_WS_DRAIN_BATCH="1", BLOOD_WS_DRAIN_INTERVAL_MS="5000")
    with listener(binary, **options) as (port, process), ExitStack() as stack:
        waiting = connected(stack, port, 3)
        process.terminate()
        next_batch(waiting)
        assert len(waiting) == 2
        process.terminate()
        assert process.wait(timeout=4) == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--counts", action="store_true", help="report final room departure packets only")
    args = parser.parse_args()
    if args.counts:
        print(json.dumps(departures(args.binary)))
    else:
        verify(args.binary)
        print("Staged WebSocket close, pending poll, ordinary HTTP and forced shutdown passed.")
