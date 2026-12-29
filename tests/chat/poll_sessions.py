"""Check cascading poll retirement and measure one failed mailbox among parked sessions."""

import argparse
from contextlib import closing
import http.client
import json
import math
from pathlib import Path
import statistics
import sys
import time

sys.dont_write_bytecode = True
from listener import Client, HOST, TOPIC, assert_reply, encode, join, listener, poll


def receive_idle(binary):
    # Pull once to commit a membership. Uploading more heartbeats cannot
    # hold its only slot indefinitely after the reader goes away.
    with listener(binary, BLOOD_POLL_SESSIONS="1", BLOOD_POLL_RECEIVE_IDLE_MS="1500") as (port, _), \
            Client(port, "observer") as watcher:
        join(watcher)
        status, token, _ = poll(port, "name=silent")
        assert status == 410 and token
        path = "token=" + token
        assert poll(port, path, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
        appeared = watcher.receive()[4]["joins"]["silent"]
        assert len(poll(port, path)[2]) == 2
        until = time.monotonic() + 5
        sent = 0
        while True:
            result = poll(port, path, [None, str(sent), "phoenix", "heartbeat", {}])
            if result[0] == 410:
                assert result == (410, "", [])
                break
            assert result[0] == 200 and time.monotonic() < until, result
            sent += 1
            time.sleep(.1)
        assert sent >= 2
        assert watcher.receive()[4]["leaves"]["silent"] == appeared
        watcher.send([None, "alive", "phoenix", "heartbeat", {}])
        assert_reply(watcher.receive(), "alive")
        assert poll(port, path) == (410, "", [])
        status, replacement, _ = poll(port, "name=another")
        assert status == 410 and replacement and replacement != token
    print("POST-only poll expired, released its Presence and slot, and left an idle WebSocket connected.")


def verify(binary):
    # The second overflow comes from the first peer's Presence departure,
    # after the listener may already have scheduled the other poll.
    beats = [[None, str(i), "phoenix", "heartbeat", {}] for i in range(128)]
    for first in ("one", "two"):
        with listener(binary, BLOOD_POLL_SESSIONS="2") as (port, _), Client(port, "observer") as watcher:
            join(watcher)
            sessions = {}
            for name in ("one", "two"):
                status, token, _ = poll(port, f"name={name}")
                assert status == 410 and token
                sessions[name] = "token=" + token
                assert poll(port, sessions[name], ["1", "1", TOPIC, "phx_join", {}])[0] == 200
                assert set(watcher.receive()[4]["joins"]) == {name}
            for name in ("one", "two"):
                path = sessions[name]
                assert len(poll(port, path)[2]) == (3 if name == "one" else 2)
                assert poll(port, path, *beats[:64])[0] == 200
                assert poll(port, path, *beats[64:])[0] == 200
            assert poll(port, sessions[first], beats[0])[0] == 500
            # Both slots must be reusable before either old token resumes.
            for name in ("three", "four"):
                status, token, _ = poll(port, f"name={name}")
                assert status == 410 and token, (first, name, status)
            assert set(watcher.receive()[4]["leaves"]) == {first}
            assert set(watcher.receive()[4]["leaves"]) == set(sessions) - {first}
            for query in sessions.values():
                assert poll(port, query) == (410, "", [])
    print("Presence-triggered overflows released both poll slots in either order.")


def request(conn, query, body=None):
    headers = {} if body is None else {"Content-Type": "application/x-ndjson"}
    conn.request("GET" if body is None else "POST", "/socket/longpoll?vsn=2.0.0&" + query, body, headers)
    response = conn.getresponse()
    data = response.read()
    assert response.status == 200
    return json.loads(data)


def new_session(conn):
    opened = request(conn, "name=reader")
    assert opened["status"] == 410 and opened["token"]
    return "token=" + opened["token"]


def measure(binary, idle, samples):
    from bench import WARMUPS, server_cpu_ns

    beat = encode([None, "1", "phoenix", "heartbeat", {}])
    filled = b"\n".join([beat] * 128)
    settings = dict(BLOOD_POLL_BATCH="128", BLOOD_HTTP_REQUESTS="1000000")
    with listener(binary, **settings) as (port, process), closing(http.client.HTTPConnection(HOST, port, timeout=5)) as conn:
        parked = [new_session(conn) for _ in range(idle)]
        elapsed, cpu = [], []
        for i in range(samples + WARMUPS):
            path = new_session(conn)
            assert request(conn, path, filled)["status"] == 200
            before = server_cpu_ns(process.pid)
            start = time.perf_counter_ns()
            reply = request(conn, path, beat)
            duration = time.perf_counter_ns() - start
            after = server_cpu_ns(process.pid)
            assert reply["status"] == 500
            assert request(conn, path) == dict(status=410, token="", messages=[])
            if i >= WARMUPS:
                elapsed.append(duration)
                if before is not None and after is not None:
                    cpu.append(after - before)
        # No timed phase may silently measure expired bystanders.
        for path in parked:
            assert request(conn, path, beat)["status"] == 200
        return dict(binary=Path(binary).name, parked=idle, samples=samples, elapsed_ns=elapsed,
                    server_main_thread_us=statistics.mean(cpu) / 1000 if len(cpu) == samples else None,
                    median_us=statistics.median(elapsed) / 1000,
                    p95_us=sorted(elapsed)[math.ceil(samples * .95) - 1] / 1000)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--parked", type=int, nargs="+", default=[0, 64, 512, 1023])
    args = parser.parse_args()
    if not 1 <= args.samples <= 2000 or any(n < 0 or n > 1023 for n in args.parked):
        parser.error("expected 1–2000 samples and 0–1023 parked sessions")
    print(json.dumps([measure(args.binary, n, args.samples) for n in args.parked]))
