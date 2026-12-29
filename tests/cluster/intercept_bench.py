"""Compare unchanged and stateful channel intercepts on one loopback owner."""

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

sys.dont_write_bytecode = True
from harness import Client, Nodes, TOPIC, assert_reply
from recovery_bench import binaries, cgroup
from scaling import cpu


WARMUPS = 12
CASES = [("earlier", "plain"), ("current", "plain"),
         ("earlier", "normal"), ("current", "normal"),
         ("earlier", "private"), ("current", "private"), ("current", "summary")]


def schedule(rounds):
    for index in range(rounds):
        for build, mode in CASES if index % 2 == 0 else reversed(CASES):
            yield index, build, mode


def sample(path, mode, readers, samples):
    with Nodes(path, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        clients = []
        join = {"observe": True}
        if mode != "plain":
            join["delivery"] = mode
        body = {"body": "x" * 32}
        expected = []
        for i in range(readers):
            name = f"guest-{i}"
            client = stack.enter_context(Client(port, name))
            client.send(["1", "1", TOPIC, "phx_join", join])
            assert_reply(client.receive(), "1")
            assert client.receive() == ["1", None, TOPIC, "presence_state", {}]
            clients.append(client)
            if mode == "private":
                expected.append(["1", None, TOPIC, "addressed", {"reader": name, "message": body}])
            else:
                expected.append([None, None, TOPIC, "message", body])
        elapsed = []
        sender = clients[0]
        for i in range(WARMUPS + samples):
            ref = str(i + 2)
            summary = ["1", None, TOPIC, "unread", {"count": i + 1}]
            if i == WARMUPS:
                host_before = cgroup()
                owner_before = cpu(pid)
                client_before = time.process_time_ns()
            start = time.perf_counter_ns()
            sender.send(["1", ref, TOPIC, "message", body])
            assert_reply(sender.receive(), ref)
            for client, original in zip(clients, expected):
                assert client.receive() == (summary if mode == "summary" else original)
            if i >= WARMUPS:
                elapsed.append(time.perf_counter_ns() - start)
        client_cpu = time.process_time_ns() - client_before
        owner_after = cpu(pid)
        host_after = cgroup()
        owner_cpu = None if owner_after is None or owner_before is None else owner_after - owner_before
        return {"elapsed_ns": elapsed, "listener_ns": owner_cpu, "driver_ns": client_cpu,
                "host": {key: value - host_before[key] for key, value in host_after.items()}}


def measure(args):
    runs = []
    for index, build, mode in schedule(args.rounds):
        path = args.before if build == "earlier" else args.after
        result = sample(path, mode, args.readers, args.samples)
        runs.append({"round": index + 1, "build": build, "mode": mode, **result})
    return {"readers": args.readers, "samples": args.samples, "warmups": WARMUPS,
            "rounds": args.rounds, "sha256": binaries(args.before, args.after),
            "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
            "runs": runs}


def check(data):
    runs = data["runs"]
    samples = data["samples"]
    assert data["rounds"] >= 1 and 1 <= data["readers"] <= 64
    assert data["warmups"] == WARMUPS and samples >= 1
    assert [(r["round"] - 1, r["build"], r["mode"]) for r in runs] == list(schedule(data["rounds"]))
    for row in runs:
        assert row["listener_ns"] is None or row["listener_ns"] > 0
        assert len(row["elapsed_ns"]) == samples and min(row["elapsed_ns"]) > 0 and row["driver_ns"] > 0
    for build, mode in CASES:
        rows = [r for r in runs if (r["build"], r["mode"]) == (build, mode)]
        values = sorted(ns / 1000 for r in rows for ns in r["elapsed_ns"])
        medians = [statistics.median(r["elapsed_ns"]) / 1000 for r in rows]
        p95 = values[math.ceil(len(values) * .95) - 1]
        usage = [r["listener_ns"] / samples / 1000 for r in rows if r["listener_ns"] is not None]
        listener = f"{statistics.median(usage):.1f}" if len(usage) == len(rows) else "n/a"
        print(f"{build:7} {mode:7} p50 {statistics.median(values):.1f} µs  p95 {p95:.1f} µs  "
              f"round medians {min(medians):.1f}–{max(medians):.1f} µs  listener {listener} µs", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", nargs="?", type=Path)
    parser.add_argument("after", nargs="?", type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--readers", type=int, default=32)
    parser.add_argument("--samples", type=int, default=200)
    parser.add_argument("--check", type=Path)
    options = parser.parse_args()
    if options.check:
        check(json.loads(options.check.read_text()))
    elif not options.before or not options.after or min(options.samples, options.rounds) < 1 \
            or not 1 <= options.readers <= 64:
        parser.error("supply both builds, 1–64 readers and positive rounds and samples, or --check FILE")
    else:
        data = measure(options)
        check(data)
        print(json.dumps(data, separators=(",", ":")))
