"""Recompute pooled dispatch latency and rates from the two release runs."""

from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean, median

root = Path(__file__).resolve().parent


def counters(name, when):
    path = root / f"{name}-{when}.txt"
    return {key: int(value) for key, value in
            (line.split() for line in path.read_text().splitlines())}


def spread(values):
    return f"{min(values):.1f}–{max(values):.1f}"


def sample(group, key):
    values = [value for row in group for value in row[key]["elapsed_ns"]]
    assert len(values) == sum(row["samples"] for row in group)
    return values


for run in ("dispatch-split", "compact-split"):
    report = json.loads((root / f"{run}.json").read_text())
    before, after = counters(run, "before"), counters(run, "after")
    print(run, "warmups per case", report["warmups"], "throttled periods",
          after["nr_throttled"] - before["nr_throttled"], "of",
          after["nr_periods"] - before["nr_periods"])
    groups = defaultdict(list)
    for row in report["cases"]:
        groups[row["binary"], row["readers"], row["packets"], row["quota"]].append(row)

    for (binary, readers, packets, quota), group in groups.items():
        assert sorted(row["turn"] for row in group) == [0, 1, 2, 3]
        beats = sample(group, "heartbeat")
        both = sample(group, "both_replies")
        p95 = sorted(beats)[math.ceil(.95 * len(beats)) - 1]
        early = sum(row["heartbeat_before_ack"] for row in group)
        cpu = [row["server_main_thread_us"] for row in group]
        medians = [median(row["heartbeat"]["elapsed_ns"]) / 1000 for row in group]
        print(binary, readers, packets, quota or "inline",
              f"heartbeat median/p95 {median(beats) / 1000:.1f}/{p95 / 1000:.1f} µs",
              f"early {early}/{len(beats)} together {median(both) / 1000:.1f} µs",
              f"frames/s {packets * 1e9 * len(both) / sum(both):,.0f}",
              f"CPU {mean(cpu):.1f} µs",
              f"round median range {spread(medians)} µs, CPU range {spread(cpu)} µs")
