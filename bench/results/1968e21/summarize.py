"""Summarize the saved lock timings, update throughput and allocation counts."""
import json
from collections import defaultdict
from math import ceil
from pathlib import Path
from statistics import median

BASE = Path(__file__).resolve().parent


def read(name):
    return json.loads((BASE / (name + ".json")).read_text())


def quantile(samples, q):
    return sorted(samples)[ceil(len(samples) * q) - 1]


binaries = set()
times = defaultdict(list)
for number in range(1, 4):
    report = read("paired-" + str(number))
    binaries.add(report["binary_sha256"])
    assert len(report["samples"]) == 2 * report["rounds"]
    for row in report["samples"]:
        times[row["writers"]].append(row)

for writers, rows in times.items():
    ms = [r["elapsed_ns"] / 1e6 for r in rows]
    print(writers, "writers | completed while held, total, median, p95, maximum, median hold ms")
    print(sum(r["before_release"] for r in rows), len(rows), *[round(n, 3) for n in
          (median(ms), quantile(ms, .95), max(ms), median(r["wait_ns"] for r in rows) / 1e6)])

report = read("unlocked")
binaries.add(report["binary_sha256"])
assert len(binaries) == 1
loads = defaultdict(list)
print("Binary", binaries.pop())
for row in report["samples"]:
    loads[row["clients"], row["writers"]].append(row)
print("Clients, writers | total updates, median updates/s, median p50, p95 and p99 in us")
assert set(loads) == {(c, w) for c in (1, 2, 6) for w in (1, 2)}
for key, rows in sorted(loads.items()):
    assert len(rows) == report["rounds"]
    print(key, sum(r["count"] for r in rows), *[round(median(r[field] for r in rows), 2)
          for field in ("updates_s", "p50_us", "p95_us", "p99_us")])

print("Sample count, allocations, heap bytes per iteration")
for name in ("assign-origin", "assign-budgets", "cast-alloc-origin", "cast-alloc-new",
             "group", "phx-combined-bench", "phx-fields-template"):
    report = read(name)
    assert report["ok"]
    for row in report["benchmarks"]:
        key = row["name"].split("bench_")[-1]
        if key.startswith(("membership_", "socket_assigns_", "drain_json_", "controller_form_",
                           "combined_", "upload_", "tally_", "template_")):
            stats = row["stats"]
            assert row["checksum"] and stats["total_iters"] > 0
            print(name, key, stats["samples"], stats["allocs_per_iter"], stats["heap_bytes_per_iter"])
