"""Measure ordinary WebSocket traffic beside an application group update."""

import argparse
from contextlib import ExitStack
import hashlib
import http.client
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
from harness import Client, HOST, Nodes, encode
from inbox_work import control, panel_counts, settings, work
from publisher import headers, heartbeat, post
from recovery_bench import cgroup
from scaling import cpu


CASES = [(1, 0), (8, 0), (8, 10)]
WARMUP = 4


def schedule(rounds):
    for turn in range(rounds):
        for readers, delay in CASES:
            for workers in ((0, 2) if turn % 2 == 0 else (2, 0)):
                yield turn, readers, delay, workers


def memory(pid):
    path = Path(f"/proc/{pid}/status")
    if not path.exists():
        return {}
    return {key: int(value.split()[0]) * 1024 for key, _, value in
            (line.partition(":") for line in path.read_text().splitlines()) if key in ("VmRSS", "VmHWM")}


def cpu_times(pid):
    """Use a total only when the same server threads survive the sample."""
    try:
        tasks = sorted(path.name for path in Path(f"/proc/{pid}/task").iterdir())
    except OSError:
        return (), 0
    times = [cpu(f"{pid}/task/{task}") for task in tasks]
    if None in times:
        return (), 0
    return tasks, sum(times)


def host_counters():
    values = cgroup()
    try:
        active = {f"cpu{n}" for n in os.sched_getaffinity(0)}
        rows = [line.split() for line in Path("/proc/stat").read_text().splitlines()]
        ticks = [list(map(int, row[1:9])) for row in rows if row[0] in active]
        values["ticks"] = sum(map(sum, ticks))
        values["steal_ticks"] = sum(row[7] for row in ticks)
    except (OSError, AttributeError):
        pass
    return values


def sample(binary, count, delay, workers, samples):
    key = secrets.token_urlsafe(32)
    with patch.dict(os.environ, settings(key, workers, delay)), Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        observer = stack.enter_context(Client(port, "observer"))
        readers = [stack.enter_context(Client(port, f"viewer{i}")) for i in range(count)]
        for reader in readers:
            control(reader, "phx_join")
        producer = http.client.HTTPConnection(HOST, port, timeout=5)
        stack.callback(producer.close)
        body, auth = encode({"refresh": True}), headers(key)
        before = memory(pid)
        times = []
        for i in range(samples + WARMUP):
            if i == WARMUP:
                host_begin = host_counters()
                tasks, elapsed = cpu_times(pid)
                thread_begin = cpu(pid)
                process_begin = time.process_time_ns()
            start = time.perf_counter_ns()
            # Send a request without reading its response. With a
            # delayed handler, aim the probe 2 ms into the first wait.
            producer.request("POST", "/private/notify", body=body, headers=auth)
            sent = time.perf_counter_ns()
            if delay:
                time.sleep(.002)
            probe = time.perf_counter_ns()
            heartbeat(observer)
            responded = time.perf_counter_ns()
            reply = producer.getresponse()
            assert reply.status == 202 and int(reply.read()) == i + 1
            for reader in readers:
                assert reader.receive() == ["p", None, "panel:books", "updated", {"version": f"v{i + 1}"}]
            end = time.perf_counter_ns()
            if i >= WARMUP:
                times.append([sent - start, probe - sent, responded - probe, end - start])
        process_used = time.process_time_ns() - process_begin
        thread_end = cpu(pid)
        finished, total = cpu_times(pid)
        host_end = host_counters()
        after = memory(pid)
        state = work(port, key, pending=0, completed=count * (samples + WARMUP)) if workers else None
        return {
            "elapsed_ns": times,
            "driver_ns": process_used,
            "server_ns": total - elapsed if tasks and tasks == finished and total >= elapsed else None,
            "listener_ns": thread_end - thread_begin if thread_begin is not None and thread_end is not None else None,
            "before": before, "after": after, "pool": state,
            "host": {k: v - host_begin[k] for k, v in host_end.items()},
        }


def pressure(binary):
    """Hold eight memberships, then exhaust the input and topic caps in sequence."""
    key = secrets.token_urlsafe(32)
    with patch.dict(os.environ, settings(key, 2, 140)), Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        observer = stack.enter_context(Client(port, "observer"))
        readers = [stack.enter_context(Client(port, f"viewer{i}")) for i in range(8)]
        for reader in readers:
            control(reader, "phx_join")
        before = memory(pid)
        # Nine copies fit in the 96 KiB input allowance. A small event
        # can still take the three free places in the per-topic budget.
        body = {"items": "x" * 10_240}
        post(port, key, "/private/notify", body)
        post(port, key, "/private/notify", body)
        post(port, key, "/private/notify", {})
        held = work(port, key, pending=12, active=2, input_rejected=7, topic_rejected=5)
        occupied = memory(pid)
        begin = time.perf_counter_ns()
        heartbeat(observer)
        heartbeat_ns = time.perf_counter_ns() - begin
        assert work(port, key)["active"] > 0
        end = work(port, key, pending=0, input_bytes=0, completed=12)
        counts = panel_counts(readers)
        assert min(counts) >= 1 and max(counts) <= 3 and sum(counts) == 12
        return {"before": before, "occupied": occupied, "drained": memory(pid), "held": held,
                "end": end, "heartbeat_ns": heartbeat_ns, "counts": counts}


def measure(args):
    runs = []
    for turn, readers, delay, workers in schedule(args.rounds):
        row = sample(args.binary, readers, delay, workers, args.samples)
        runs.append({"round": turn + 1, "readers": readers, "delay_ms": delay, "workers": workers, **row})
    return {
        "rounds": args.rounds, "samples": args.samples, "warmups": WARMUP,
        "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
        "sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(), "runs": runs,
        "pressure": [pressure(args.binary) for _ in range(args.rounds)],
    }


def check(data):
    assert data["warmups"] == WARMUP and data["samples"] >= 1 and data["rounds"] >= 1
    assert list(schedule(data["rounds"])) == [
        (r["round"] - 1, r["readers"], r["delay_ms"], r["workers"]) for r in data["runs"]
    ]
    for r in data["runs"]:
        assert len(r["elapsed_ns"]) == data["samples"]
        assert all(0 < sent and offset >= 0 and 0 < beat and sent + offset + beat < delivered
                   for sent, offset, beat, delivered in r["elapsed_ns"])
        pool = r["pool"]
        if r["workers"]:
            assert pool["submitted"] == pool["completed"] == (data["samples"] + WARMUP) * r["readers"]
            assert all(pool[k] == 0 for k in ("active", "pending", "rejected", "cancelled", "timed_out", "input_bytes"))
        else:
            assert pool is None
    assert len(data["pressure"]) == data["rounds"]
    for trial in data["pressure"]:
        held, end, counts = trial["held"], trial["end"], trial["counts"]
        assert held["active"] == 2 and held["pending"] == 12 and trial["heartbeat_ns"] > 0
        assert 9 * 10_240 < held["input_bytes"] == end["peak_input_bytes"] <= 98_304
        assert held["input_rejected"] == 7 and held["topic_rejected"] == 5 and end["rejected"] == 12
        assert end["completed"] == end["submitted"] == 12 and end["pending"] == end["input_bytes"] == 0
        assert len(counts) == 8 and min(counts) >= 1 and max(counts) <= 3 and sum(counts) == 12
    for readers, delay, workers in ((n, ms, c) for n, ms in CASES for c in (0, 2)):
        rows = [r for r in data["runs"] if (r["readers"], r["delay_ms"], r["workers"]) == (readers, delay, workers)]
        values = [times for row in rows for times in row["elapsed_ns"]]
        fields = []
        for i, name in enumerate(("write", "probe offset", "heartbeat", "all")):
            ordered = sorted(row[i] / 1000 for row in values)
            p95 = ordered[math.ceil(.95 * len(ordered)) - 1]
            fields.append(f"{name} {statistics.median(ordered):.1f}/{p95:.1f} µs")
        print(f"{readers} readers {delay} ms {workers} workers " + ", ".join(fields), file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--samples", type=int, default=24)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.binary or min(args.rounds, args.samples) < 1:
        parser.error("supply the executable and positive counts, or --check FILE")
    else:
        report = measure(args)
        check(report)
        print(json.dumps(report, separators=(",", ":")))
