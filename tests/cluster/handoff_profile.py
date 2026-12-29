"""Measure retiring one PubSub inbox with the other slots still live."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys


# 32-byte direct messages or 32 KiB shared by two consumers.
CASES = [(0, 32, False), (1, 32, False), (32, 32, False), (1024, 32, False), (32, 32768, True)]


def check(report):
    if "earlier" in report:
        assert len(report["earlier"]["runs"]) == len(report["current"]["runs"])
        for key in ["earlier", "current"]:
            print(key, file=sys.stderr)
            check(report[key])
        return
    runs = report["runs"]
    assert runs
    for run in runs:
        assert [(row["pending"], row["bytes_per_body"], row["shared"], row["handoff"]) for row in run] == [
            (*case, fresh) for case in CASES for fresh in (False, True)
        ]
        for row in run:
            assert len(row["elapsed_ns"]) == 256 and min(row["elapsed_ns"]) > 0
            assert row["allocations"] >= 0 and row["heap_bytes"] >= 0
    for index, first in enumerate(runs[0]):
        rows = [run[index] for run in runs]
        samples = sorted(item for row in rows for item in row["elapsed_ns"])
        medians = [statistics.median(row["elapsed_ns"]) for row in rows]
        p95 = samples[math.ceil(len(samples) * .95) - 1]
        heap = sum(row["heap_bytes"] for row in rows) / len(samples)
        allocs = sum(row["allocations"] for row in rows) / len(samples)
        mode = "fresh" if first["handoff"] else "loop"
        source = "shared" if first["shared"] else "direct"
        print(f"{source:6} {first['pending']:4} {mode:5} median {statistics.median(samples):8.0f} ns "
              f"p95 {p95:8} ns round medians {min(medians):.0f}–{max(medians):.0f} ns "
              f"{allocs:.1f} allocations {heap:.0f} bytes", file=sys.stderr)


def profile(binary, rounds, baseline=None):
    env = dict(os.environ, BLOOD_HANDOFF_PROFILE="1")
    builds = [("current", binary)]
    if baseline:
        builds.insert(0, ("earlier", baseline))
    report = {
        key: {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
            "runs": [],
        }
        for key, path in builds
    }
    for _ in range(rounds):
        for key, path in builds:
            raw = subprocess.check_output([path.resolve()], timeout=30, env=env)
            report[key]["runs"].append(json.loads(raw))
        builds.reverse()
    return report if baseline else report["current"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.binary or args.rounds < 1:
        parser.error("supply the executable and positive rounds, or --check FILE")
    else:
        data = profile(args.binary, args.rounds, args.baseline)
        check(data)
        print(json.dumps(data, separators=(",", ":")))
