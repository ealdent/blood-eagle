"""Check copied payloads for the task inbox layer benchmarks.

Read a Blood --json report from bench/layers -k broker_. Sends include
draining every inbox. The open fixture counts setup and teardown instead.
"""

import argparse
import json
import math
from pathlib import Path


def check(report):
    if report.get("ok") is not True:
        raise ValueError("benchmark run failed")
    prefix = "layers.bench_broker_"
    values = {}
    for row in report["benchmarks"]:
        if not row["name"].startswith(prefix):
            continue
        name = row["name"].removeprefix(prefix)
        stats = row["stats"]
        if name in values or not row["checksum"] or stats["total_iters"] < 1:
            raise ValueError(f"duplicate or incomplete fixture {name}")
        counts = (stats["allocs_per_iter"], stats["heap_bytes_per_iter"])
        copies = stats["buffer_copies_per_iter"]
        if not math.isfinite(copies) or copies < 0:
            raise ValueError(f"invalid copies for {name}")
        if name.startswith("read_") and name not in ("read_small", "read_below") and copies > 1.05:
            raise ValueError(f"{name} copied a borrowed payload {copies:g} times")
        if not all(math.isfinite(value) and value >= 0 for value in counts):
            raise ValueError(f"invalid counters for {name}")
        values[name] = counts

    def within(name, allocations, size):
        count, heap = values[name]
        if count > allocations + 0.05 or heap > size + 16:
            raise ValueError(f"{name} used {count:g} allocations and {heap:g} bytes")
        print(f"{name} used {count:g} allocations and {heap:g} bytes")

    within("refused", 0, 0)
    within("open", 84, 60_000)
    within("read_exclude", 1, 16_400)
    within("read_below", 16, 4_224)
    within("read_threshold", 2, 512)
    for kind in ("", "read_"):
        within(kind + "single", 1, 16_400)
        within(kind + "small", 16, 512)
    for fixture, count, size in (("page", 16, 1024), ("large", 16, 16384), ("many", 64, 16384)):
        within(fixture, count + 1, count * (size + 8) + 256)
    for fixture, ceiling in (("page", 1536), ("large", 16896), ("many", 16896)):
        within("read_" + fixture, 2, ceiling)
        if values["read_" + fixture][1] >= values[fixture][1]:
            raise ValueError(f"{fixture} expected to share storage across readers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    try:
        check(json.loads(parser.parse_args().report.read_text()))
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise SystemExit(f"Broker allocation check failed: {error}") from error
