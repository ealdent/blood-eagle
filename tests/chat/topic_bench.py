"""Compare an unrelated lookup with two workers and two clients in one busy room."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

sys.dont_write_bytecode = True
from bench import time_requests
from listener import Client, TOPIC, join, listener
from workers import answer, event, running, stats, until


OTHER = "room:quiet"


def counters():
    clocks = {}
    try:
        names = {f"cpu{n}" for n in os.sched_getaffinity(0)}
        rows = [line.split() for line in Path("/proc/stat").read_text().splitlines()]
        ticks = [list(map(int, row[1:9])) for row in rows if row[0] in names]
        clocks["ticks"] = sum(map(sum, ticks))
        clocks["steal"] = sum(row[7] for row in ticks)
        cpu = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
        if "nr_throttled" in cpu:
            clocks["throttled"] = int(cpu["nr_throttled"])
    except OSError:
        pass
    return clocks


def trial(binary, cap, waves, delay_ms, samples):
    with listener(binary, BLOOD_SOCKET_TOKEN="", BLOOD_WORK_LIMIT="4", BLOOD_WORK_TIMEOUT_MS="45000",
                  BLOOD_WORK_PER_CHANNEL="2", BLOOD_WORK_INPUT_BYTES="0", BLOOD_WORK_TIMINGS="0",
                  BLOOD_WORK_CONNECTS="0", BLOOD_WORK_ADMIN="",
                  BLOOD_WORK_PER_PEER="1", BLOOD_WORK_PER_TOPIC=str(cap)) as (port, server):
        with Client(port, "first") as first, Client(port, "second") as second, Client(port, "guest") as guest:
            join(first)
            join(second)
            assert "second" in first.receive()[4]["joins"]
            join(guest, topic=OTHER)

            def lookup(i):
                guest.send(event(str(i), topic=OTHER))
                answer(guest, str(i), "guest")

            idle = time_requests(lookup, samples, server.pid, include_workers=True)
            before = stats(port)
            elapsed = []
            for i in range(waves):
                first.send(event("one", delay_ms, topic=TOPIC))
                running(port)
                second.send(event("two", delay_ms, topic=TOPIC))
                if cap:
                    answer(second, "two", error="busy")
                    assert stats(port)["active"] == 1
                else:
                    running(port, 2)
                start = time.perf_counter_ns()
                lookup(i)
                elapsed.append(time.perf_counter_ns() - start)
                answer(first, "one", "first")
                if not cap:
                    answer(second, "two", "second")
            after = until(port, lambda s: s["pending"] == s["active"] == 0)
            keys = ("completed", "rejected", "topic_rejected", "peer_rejected", "cancelled", "timed_out")
            return {"cap": cap, "idle": idle, "busy_ns": elapsed,
                    "counts": {k: after[k] - before[k] for k in keys}}


def summarize(pairs):
    result = {}
    for cap in (0, 1):
        rows = [row for pair in pairs for row in pair if row["cap"] == cap]
        idle = [row["idle"]["median_us"] for row in rows]
        cpu = [row["idle"]["server_all_threads_us"] for row in rows]
        busy = [n / 1000 for row in rows for n in row["busy_ns"]]
        result[str(cap)] = {
            "idle_us": statistics.median(idle),
            "idle_cpu_us": statistics.median(cpu) if all(n is not None for n in cpu) else None,
            "busy_us": statistics.median(busy), "busy_range_us": [min(busy), max(busy)],
        }
    return result


def check(report):
    pairs = report["pairs"]
    waves = report["waves"]
    assert len(pairs) >= 2 and len(pairs) % 2 == 0 and waves >= 1
    assert report["workers"] == 2 and report["per_peer"] == 1 and report["max_in_flight"] == 4
    assert 100 <= report["delay_ms"] <= 2500 and report["idle_samples"] > 0
    assert len(report["sha256"]) == 64 and int(report["sha256"], 16) > 0
    assert summarize(pairs) == report["summary"]
    for i, pair in enumerate(pairs):
        assert [row["cap"] for row in pair] == ([1, 0] if i % 2 else [0, 1])
        for row in pair:
            assert len(row["busy_ns"]) == waves and min(row["busy_ns"]) > 0
            idle = row["idle"]
            assert report["idle_samples"] == idle["count"] == len(idle["elapsed_ns"])
            ns = idle["elapsed_ns"]
            assert min(ns) > 0 and idle["median_us"] == statistics.median(ns) / 1000
            assert idle["p95_us"] == sorted(ns)[math.ceil(0.95 * len(ns)) - 1] / 1000
            assert idle["roundtrips_per_second"] == 1e9 * len(ns) / sum(ns)
            denied = waves * row["cap"]
            assert row["counts"] == dict(completed=3 * waves - denied, rejected=denied,
                                         topic_rejected=denied, peer_rejected=0, cancelled=0, timed_out=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--pairs", type=int, default=4)
    parser.add_argument("--waves", type=int, default=4)
    parser.add_argument("--delay-ms", type=int, default=250)
    parser.add_argument("--idle-samples", type=int, default=200)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        report = json.loads(args.check.read_text())
        check(report)
        print(json.dumps(report["summary"], indent=2))
        return
    if not args.binary or args.pairs < 2 or args.pairs % 2 or min(args.idle_samples, args.waves) < 1:
        parser.error("supply a worker_chat binary, positive sample counts and an even number of pairs")
    if not 100 <= args.delay_ms <= 2500:
        parser.error("use a delay between 100 and 2500 ms")
    pairs = []
    start = counters()
    for i in range(args.pairs):
        order = [1, 0] if i % 2 else [0, 1]
        pairs.append([trial(str(args.binary), cap, args.waves, args.delay_ms, args.idle_samples)
                      for cap in order])
    report = {"pairs": pairs, "summary": summarize(pairs), "waves": args.waves, "delay_ms": args.delay_ms,
              "idle_samples": args.idle_samples, "start": start, "end": counters(),
              "workers": 2, "per_peer": 1, "max_in_flight": 4,
              "affinity": sorted(os.sched_getaffinity(0)),
              "sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest()}
    check(report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
