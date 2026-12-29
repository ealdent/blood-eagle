"""Compare fresh processes after many rooms peak one at a time."""

import argparse
import json
import math
import os
from pathlib import Path
import resource
import statistics
import subprocess


def child_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def run(binary):
    env = dict(os.environ, BLOOD_ROOM_PROFILE="1", BLOOD_THREADS="2", BLOOD_RT_LOCKDEP="strict")
    initial = child_cpu()
    output = subprocess.run([binary.resolve()], env=env, check=True, timeout=60, stdout=subprocess.PIPE)
    elapsed = child_cpu() - initial
    sample = json.loads(output.stdout)
    sample["process_cpu_ns"] = round(elapsed * 1_000_000_000)
    shape = tuple(sample[field] for field in ("rooms", "peak_per_room", "remaining_per_room", "live"))
    if shape != (128, 1024, 8, 1024):
        raise ValueError(f"unexpected room profile {shape}")
    if len(sample["threshold_ns"]) != sample["rooms"]:
        raise ValueError("expected one timed departure per room")
    counters = [sample[k] for k in ("duration_ns", "heap_bytes", "allocations")]
    if not all(type(n) is int and n > 0 for n in counters):
        raise ValueError("expected timing and allocation counters")
    if not all(type(n) is int and n >= 0 for n in sample["threshold_ns"]):
        raise ValueError("invalid departure timing")
    before, after = sample["rss_before"], sample["rss_after"]
    sample["rss_growth"] = after - before if before is not None and after is not None else None
    return sample


def summarize(runs):
    times = sorted(n for run in runs for n in run["threshold_ns"])
    fields = ("heap_bytes", "allocations", "rss_growth", "peak_rss", "duration_ns", "process_cpu_ns")
    summary = {}
    for key in fields:
        values = [sample[key] for sample in runs]
        summary[f"median_{key}"] = None if None in values else statistics.median(values)
    for percentile in (50, 95):
        summary[f"departure_p{percentile}_ns"] = times[math.ceil(percentile * len(times) / 100) - 1]
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    variants = [("candidate", args.binary)]
    if args.baseline:
        variants.insert(0, ("baseline", args.baseline))
    samples = {name: [] for name, _ in variants}
    for _ in range(args.rounds):
        for name, binary in variants:
            samples[name].append(run(binary))
        variants.reverse()
    report = {name: summarize(runs) for name, runs in samples.items()}
    print(json.dumps({"summary": report, "samples": samples}))


if __name__ == "__main__":
    main()
