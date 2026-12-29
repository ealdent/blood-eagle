"""Measure replacing one waiting consumer with and without a per-inbox stop."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import permutations
import json
import math
import os
from pathlib import Path
import secrets
from statistics import median
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, Nodes, join
from inbox_work import settings
from inbox_work_bench import cpu_times, host_counters
from publisher import event, handoff, heartbeat, mailbox, post, public_event, subscribe, take

ORDER = tuple(permutations(("earlier", "leave", "retire")))
EMPTY = dict(discarded=0, bytes=0, gap=0, accepted=0, dropped=0)


def schedule(rounds):
    for n in range(rounds):
        for mode in ORDER[n % len(ORDER)]:
            yield n + 1, mode


def trial(binary, mode, samples, timeout):
    key = secrets.token_urlsafe(32)
    env = dict(settings(key, 0, 0), BLOOD_SUBSCRIBER_LIMIT="4")
    stop = mode == "retire"
    with patch.dict(os.environ, env), Nodes(binary, 1) as nodes, ThreadPoolExecutor(max_workers=1) as pool:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        for slot in (0, 1):
            subscribe(port, key, slot)

        def waiting():
            before = time.perf_counter_ns()
            take(port, key, 0, timeout, 503 if stop else 204)
            return before, time.perf_counter_ns()

        rows = []
        with Client(port, "witness") as other:
            join(other)
            route = "/subscriptions/0/" + ("retire" if stop else "leave")
            for i in range(samples + 1):
                if i == 1:
                    tasks, server = cpu_times(pid)
                    host = host_counters()
                pending = pool.submit(waiting)
                mailbox(port, key, reading=True, pending=0)
                start = time.perf_counter_ns()
                post(port, key, route, expected=204)
                posted = time.perf_counter_ns()
                if not stop:
                    handoff(port, key, expected=429)
                post(port, key, "/publish/local", {"index": i})
                assert other.receive() == event(i)
                assert take(port, key, 1, 1500) == public_event(i)
                seen = time.perf_counter_ns()
                waiting_start, end = pending.result(timeout=5)
                assert handoff(port, key) == EMPTY
                done = time.perf_counter_ns()
                take(port, key, expected=204)
                if i:
                    rows.append({
                        "already_waiting_ns": start - waiting_start, "stop_ns": posted - start,
                        "sibling_ns": seen - start, "read_end_ns": end - start,
                        "handoff_ns": done - start,
                    })
            after = host_counters()
            final_tasks, total = cpu_times(pid)
            post(port, key, "/publish/local", {"index": -1})
            assert other.receive() == event(-1)
            for slot in (0, 1):
                assert take(port, key, slot, 1500) == public_event(-1)
                mailbox(port, key, slot, dropped=0, pending=0, accepted=1 if slot == 0 else samples + 2)
            heartbeat(other)
        return {
            "samples": rows,
            "server_ns": total - server if tasks and tasks == final_tasks and total >= server else None,
            "host": {key: after[key] - host[key] for key in host},
        }


def run(args):
    runs = []
    for n, mode in schedule(args.rounds):
        binary = args.earlier if mode == "earlier" else args.binary
        result = trial(binary, mode, args.samples, args.wait)
        runs.append({"turn": n, "mode": mode, **result})
    return {
        "rounds": args.rounds, "samples": args.samples, "wait_ms": args.wait, "runs": runs,
        "cpus": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
        "sha256": {k: hashlib.sha256(v.read_bytes()).hexdigest()
                   for k, v in (("earlier", args.earlier), ("revised", args.binary))},
    }


def check(record):
    rounds, count, wait, runs = (record[k] for k in ("rounds", "samples", "wait_ms", "runs"))
    assert rounds > 0 and rounds % len(ORDER) == 0 and count > 0 and 100 <= wait <= 2000
    assert set(record["sha256"]) == {"earlier", "revised"}
    assert all(len(h) == 64 and int(h, 16) for h in record["sha256"].values())
    assert [(r["turn"], r["mode"]) for r in runs] == list(schedule(rounds))
    groups = {}
    for r in runs:
        assert len(r["samples"]) == count and (r['server_ns'] is None or r['server_ns'] >= 0)
        for row in r["samples"]:
            assert row["already_waiting_ns"] > 0
            assert 0 < row["stop_ns"] < row["sibling_ns"] < row["handoff_ns"]
            assert 0 < row["read_end_ns"] < row["handoff_ns"]
            groups.setdefault(r["mode"], []).append(row)
    for mode, rows in groups.items():
        def describe(name):
            source = sorted(row[name] / 1_000_000 for row in rows)
            return f"{median(source):.2f}/{source[math.ceil(.95 * len(source))-1]:.2f}"
        print(f"{mode} median/p95 ms, reader {describe('read_end_ns')}, "
              f"sibling {describe('sibling_ns')}, handoff {describe('handoff_ns')}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--earlier", type=Path)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--wait", type=int, default=300)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.binary or not args.earlier or args.samples < 1 or not 100 <= args.wait <= 2000 or \
            args.rounds < 1 or args.rounds % len(ORDER):
        parser.error("provide two binaries, positive samples, 100..2000 ms and rounds divisible by six")
    else:
        result = run(args)
        check(result)
        print(json.dumps(result, separators=(",", ":")))
