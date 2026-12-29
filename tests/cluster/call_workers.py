"""Compare the default private call, an ordered worker call, and independent heartbeats."""

import argparse
from contextlib import ExitStack
import hashlib
import http.client
from itertools import permutations
import json
import math
import os
from pathlib import Path
import secrets
import statistics
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, HOST, Nodes, TOPIC, encode
from inbox_work import connect, remember, server, settings, work
from inbox_work_bench import cpu_times, host_counters, memory
from publisher import headers, heartbeat, post, query, stats
from scaling import cpu


WARMUPS = 4
ORDER = list(permutations(("baseline", "direct", "workers")))


def schedule(rounds):
    for turn in range(rounds):
        for size in (16, 8192):
            for variant in ORDER[turn % len(ORDER)]:
                yield turn + 1, size, 0, variant
        for variant in (("direct", "workers") if turn % 2 == 0 else ("workers", "direct")):
            yield turn + 1, 16, 10, variant


def observe_order(binary, websocket):
    # Keep these four correctness probes separate from the timing runs.
    # An older release may answer before the change completes.
    key = secrets.token_urlsafe(32)
    with server(binary, key, 400) as port, connect(port, websocket) as target:
        remember(target)
        post(port, key, "/private/info", {"index": 1})
        work(port, key, pending=1, active=1)
        answer = query(port, key, {"inspect": True})
        pending = work(port, key)["pending"]
        previous = {"query": {"inspect": True}}
        current = {**previous, "last": {"index": 1}}
        assert answer in (previous, current)
        assert target.receive() == ["1", None, TOPIC, "updated", {"last": {"index": 1}}]
        pool = work(port, key, pending=0, input_bytes=0)
        counters = stats(port, key, applied=2, pending=0, failed=0)
        heartbeat(target)
        return {
            "transport": "websocket" if websocket else "longpoll", "saw_update": answer == current,
            "pending_after_query": pending, "worker_completions": pool["completed"],
            "direct": counters["answered"], "ordered": counters.get("deferred_calls", 0),
        }


def sample(binary, size, delay, mode, samples):
    key = secrets.token_urlsafe(32)
    workers = 2 if mode == "workers" else 0
    with patch.dict(os.environ, settings(key, workers, delay)), Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        target = stack.enter_context(Client(port, "reader"))
        observer = stack.enter_context(Client(port, "observer"))
        remember(target)
        client = http.client.HTTPConnection(HOST, port, timeout=5)
        stack.callback(client.close)
        payload = "x" * size
        auth = headers(key)
        calls, beat, waited = [], [], []
        for i in range(samples + WARMUPS):
            data = {"index": i, "text": payload}
            body = encode(data)
            if i == WARMUPS:
                before = memory(pid)
                host = host_counters()
                tasks, total_start = cpu_times(pid)
                owner_start = cpu(pid)
            begin = time.perf_counter_ns()
            client.request("POST", "/private/call", body=body, headers=auth)
            if delay:
                posted = time.perf_counter_ns()
                time.sleep(.002)
                opened = time.perf_counter_ns()
                heartbeat(observer)
                finished = time.perf_counter_ns()
            response = client.getresponse()
            reply = response.read()
            elapsed = time.perf_counter_ns() - begin
            assert response.status == 200 and json.loads(reply) == {"query": data}
            assert response.headers["Cache-Control"] == "no-store"
            if i >= WARMUPS:
                calls.append(elapsed)
                if delay:
                    beat.append(finished - opened)
                    waited.append(opened - posted)
        owner_end = cpu(pid)
        after_tasks, total_end = cpu_times(pid)
        host_end = host_counters()
        after = memory(pid)
        n = samples + WARMUPS
        result = stats(port, key, answered=0 if workers else n, pending=0, failed=0, timeouts=0)
        state = work(port, key, pending=0, input_bytes=0, completed=n) if workers else None
        # Private answers never reached either socket.
        heartbeat(target)
        heartbeat(observer)
        return {
            "calls_ns": calls, "heartbeat_ns": beat, "probe_delay_ns": waited,
            "owner_ns": owner_end - owner_start if owner_end is not None and owner_start is not None else None,
            "server_ns": total_end - total_start if tasks and tasks == after_tasks and total_end >= total_start else None,
            "before": before, "after": after, "publisher": result, "pool": state,
            "host": {name: value - host[name] for name, value in host_end.items()},
        }


def run(args):
    binaries = {"baseline": args.baseline, "current": args.binary}
    probes = {m: [observe_order(path, ws) for ws in (True, False)] for m, path in binaries.items()}
    runs = []
    for turn, size, delay, mode in schedule(args.rounds):
        binary = binaries["baseline" if mode == "baseline" else "current"]
        row = sample(binary, size, delay, mode, args.samples)
        runs.append({"round": turn, "text_bytes": size, "delay_ms": delay, "mode": mode, **row})
    return {
        "samples": args.samples, "rounds": args.rounds, "warmups": WARMUPS, "runs": runs, "probes": probes,
        "cpus": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
        "sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in binaries.items()},
    }


def describe(rows, field):
    times = sorted(t / 1000 for row in rows for t in row[field])
    if not times:
        return "none"
    return f"{statistics.median(times):.1f}/{times[math.ceil(.95 * len(times)) - 1]:.1f}"


def check(report):
    samples = report["samples"]
    assert samples > 0 and report["warmups"] == WARMUPS
    assert report["rounds"] > 0 and report["rounds"] % 2 == 0
    assert set(report["sha256"]) == {"baseline", "current"}
    assert all(len(h) == 64 and int(h, 16) for h in report["sha256"].values())
    assert [(r["round"], r["text_bytes"], r["delay_ms"], r["mode"])
            for r in report["runs"]] == list(schedule(report["rounds"]))
    assert set(report["probes"]) == {"baseline", "current"}
    for mode, probes in report["probes"].items():
        assert [p["transport"] for p in probes] == ["websocket", "longpoll"]
        for probe in probes:
            assert probe["direct"] + probe["ordered"] == 1
            assert probe["worker_completions"] == 1 + probe["ordered"]
            assert probe["pending_after_query"] in (0, 1)
            if mode == "current":
                assert probe["ordered"] == 1 and probe["saw_update"] is True
    grouped = {}
    for r in report["runs"]:
        counts = r["publisher"]
        workers = r["mode"] == "workers"
        total = samples + WARMUPS
        assert counts["accepted"] == counts["applied"] == total
        assert counts["answered"] == (0 if workers else total)
        assert counts.get("deferred_calls", 0) == (total if workers else 0)
        assert all(counts[k] == 0 for k in ("pending", "bytes", "timeouts", "stale", "failed", "discarded", "rejected"))
        if workers:
            pool = r["pool"]
            assert pool["submitted"] == pool["completed"] == total and pool["peak"] == 1
            assert 0 < pool["peak_input_bytes"] <= 98_304
            assert all(pool[k] == 0 for k in ("pending", "input_bytes", "timed_out", "cancelled", "rejected", "too_large"))
        else:
            assert r["pool"] is None
        assert len(r["calls_ns"]) == samples and min(r["calls_ns"]) > 0
        for field in ("heartbeat_ns", "probe_delay_ns"):
            assert len(r[field]) == (samples if r["delay_ms"] else 0)
            assert all(t > 0 for t in r[field])
        for elapsed, probe, heartbeat_time in zip(r["calls_ns"], r["probe_delay_ns"], r["heartbeat_ns"]):
            assert elapsed >= probe + heartbeat_time
        for name in ("owner_ns", "server_ns"):
            assert r[name] is None or r[name] >= 0
        if r["owner_ns"] is not None and r["server_ns"] is not None:
            assert r["owner_ns"] <= r["server_ns"]
        for reading in (r["before"], r["after"]):
            if reading:
                assert reading["VmHWM"] >= reading["VmRSS"] > 0
        host = r["host"]
        if "ticks" in host:
            assert 0 <= host["steal_ticks"] <= host["ticks"]
        key = r["text_bytes"], r["delay_ms"], r["mode"]
        grouped.setdefault(key, []).append(r)
    for (size, delay, mode), rows in grouped.items():
        print(f"{mode} {size} B {delay} ms, median/p95 µs for calls {describe(rows, 'calls_ns')}, "
              f"heartbeats {describe(rows, 'heartbeat_ns')}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.binary or not args.baseline or args.rounds < 2 or args.rounds % 2 or args.samples <= 0:
        parser.error("provide both binaries, positive samples and an even number of rounds, or --check FILE")
    else:
        result = run(args)
        check(result)
        print(json.dumps(result, separators=(",", ":")))
