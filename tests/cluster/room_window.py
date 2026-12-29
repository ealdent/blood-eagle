"""Measure departure times around compaction and the slowest across every room size."""

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import resource
import statistics
import subprocess


SIZES = range(80, 15, -1)
ROOMS = 128
PHASES = ("local", "replica", "paired")


def window(sample, room):
    data = sample["samples"]
    index = room * len(SIZES) * 4
    for left in SIZES:
        local, replica, allocations, size = data[index:index + 4]
        yield left, (local, replica, local + replica, allocations, size)
        index += 4


def validate(sample, peak, wide, status):
    shape = tuple(sample[k] for k in ("rooms", "peak_per_room", "remaining_per_room", "live"))
    if shape != (ROOMS, peak, 8, ROOMS * 8) or sample["wide"] is not wide or sample["status"] is not status:
        raise ValueError(f"unexpected profile dimensions {shape}")
    if len(sample["samples"]) != ROOMS * len(SIZES) * 4 or len(sample["slowest"]) != ROOMS:
        raise ValueError("incomplete departure series")
    if any(type(n) is not int or n < 0 for n in sample["samples"]):
        raise ValueError("invalid departure counter")
    if any(type(sample[k]) is not int or sample[k] <= 0 for k in ("duration_ns", "heap_bytes", "allocations")):
        raise ValueError("missing timing or heap counters")
    times = sum(sample["samples"][::4]) + sum(sample["samples"][1::4])
    if times > sample["duration_ns"] or sum(s["paired_ns"] for s in sample["slowest"]) > sample["duration_ns"]:
        raise ValueError("departure time exceeds full run")
    if sum(sample["samples"][2::4]) > sample["allocations"] or sum(sample["samples"][3::4]) > sample["heap_bytes"]:
        raise ValueError("departure allocations exceed full run")
    for room, slow in enumerate(sample["slowest"]):
        samples = dict(window(sample, room))
        for col, phase in enumerate(PHASES):
            elapsed = slow[f"{phase}_ns"]
            at = slow[f"{phase}_at"]
            if type(elapsed) is not int or type(at) is not int or not 8 <= at < peak:
                raise ValueError("invalid slowest departure")
            if elapsed < max(row[col] for row in samples.values()):
                raise ValueError("window exceeds full-run maximum")
            if at in samples and samples[at][col] != elapsed:
                raise ValueError("slowest departure disagrees with window")
        local, replica = slow["local_ns"], slow["replica_ns"]
        if not max(local, replica) <= slow["paired_ns"] <= local + replica:
            raise ValueError("inconsistent owner maxima")


def cpu_seconds():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def run(binary, peak, wide, status):
    # An older binary that ignores the profile switch must fail before it
    # can start the normal socket listener.
    env = dict(os.environ, BLOOD_NODE="invalid", BLOOD_ROOM_PROFILE="window",
               BLOOD_ROOM_PEAK=str(peak), BLOOD_ROOM_WIDE=str(int(wide)),
               BLOOD_ROOM_STATUS=str(int(status)), BLOOD_THREADS="2", BLOOD_RT_LOCKDEP="strict")
    start = cpu_seconds()
    proc = subprocess.run([binary.resolve()], env=env, check=True, timeout=90, stdout=subprocess.PIPE)
    cpu_ns = round((cpu_seconds() - start) * 1_000_000_000)
    sample = json.loads(proc.stdout)
    validate(sample, peak, wide, status)
    sample["process_cpu_ns"] = cpu_ns
    a, b = sample["rss_before"], sample["rss_after"]
    sample["rss_growth"] = None if a is None or b is None else b - a
    return sample


def distribution(numbers):
    values = sorted(numbers)
    return {f"p{p}": values[math.ceil(p * len(values) / 100) - 1] for p in (50, 95, 100)}


def summarize(runs):
    summary = {}
    for key in ("rss_growth", "peak_rss", "heap_bytes", "allocations", "duration_ns", "process_cpu_ns"):
        values = [run[key] for run in runs]
        summary[f"median_{key}"] = None if None in values else statistics.median(values)
    by_size = {left: [] for left in SIZES}
    observed = []
    for sample in runs:
        for room in range(ROOMS):
            rows = dict(window(sample, room))
            for left, row in rows.items():
                by_size[left].append(row)
            observed.append(rows)
    all_sizes = [slow for sample in runs for slow in sample["slowest"]]
    summary["slowest_all_ns"] = {}
    summary["slowest_window_ns"] = {}
    for col, phase in enumerate(PHASES):
        timings = distribution(s[f"{phase}_ns"] for s in all_sizes)
        timings["at"] = dict(Counter(s[f"{phase}_at"] for s in all_sizes).most_common())
        summary["slowest_all_ns"][phase] = timings
        summary["slowest_window_ns"][phase] = distribution(
            max(row[col] for row in room.values()) for room in observed
        )
    summary["window_total_ns"] = distribution(sum(row[2] for row in room.values()) for room in observed)
    summary["remaining"] = {
        left: {name: distribution(row[col] for row in rows)
               for col, name in enumerate(("local_ns", "replica_ns", "paired_ns", "allocations", "heap_bytes"))}
        for left, rows in by_size.items()
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--peak", type=int, default=1024)
    parser.add_argument("--wide", action="store_true", help="use two 20-digit origin fields in each reference")
    parser.add_argument("--status", action="store_true", help="store an application status on each device")
    args = parser.parse_args()
    if args.rounds < 1 or not 81 <= args.peak <= 4096:
        parser.error("expected positive rounds and a peak between 81 and 4096")
    order = [("candidate", args.binary)]
    if args.baseline:
        order.insert(0, ("baseline", args.baseline))
    samples = {name: [] for name, _ in order}
    for _ in range(args.rounds):
        for name, binary in order:
            samples[name].append(run(binary, args.peak, args.wide, args.status))
        order.reverse()
    report = {name: summarize(group) for name, group in samples.items()}
    print(json.dumps({"summary": report, "samples": samples}, separators=(",", ":")))


if __name__ == "__main__":
    main()
