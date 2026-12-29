"""Rebuild the comparison from the two clean releases and focused allocator runs."""
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean, median

BASE = Path(__file__).resolve().parent


def read(name):
    return json.loads((BASE / (name + ".json")).read_text())


def counters(name):
    report = read(name)
    assert report["ok"]
    rows = {}
    for case in report["benchmarks"]:
        stats = case["stats"]
        assert stats["samples"] > 0 and stats["total_iters"] > 0 and case["checksum"]
        rows[case["name"].split("bench_")[-1]] = (stats["allocs_per_iter"], stats["heap_bytes_per_iter"])
    return rows


for a, b in (("phx-motion-work-review", "phx-row-work-review"),
             ("phx-row-work-review", "phx-scratch-work-review"),
             ("presence-matched", "presence-final")):
    before, after = counters(a), counters(b)
    assert before.keys() == after.keys()
    print("Fixture, allocations and heap bytes", a, "/", b)
    for key in sorted(before):
        print(key, *before[key], "/", *after[key])

cases = defaultdict(list)
browsers, scripts, shapes = set(), set(), {}
for trial in range(1, 5):
    for version in ("3e8a89b", "4985ca2"):
        data = read(f"summary-{version}-{trial}")
        assert not data["checkout"]["modified"] and data["checkout"]["revision"].startswith(version)
        assert data["warmup"] == 10
        browsers.add(data["browser"])
        assert sorted(row["rows"] for row in data["results"]) == [3, 40]
        for row in data["results"]:
            n = row["rows"]
            samples = row["raw"]
            assert len(samples) == row["samples"] == 100
            times = sorted(sample["ms"] for sample in samples)
            assert times[49] == row["median_ms"] and times[94] == row["p95_ms"]
            assert mean(sample["bytes"] for sample in samples) == row["mean_reply_bytes"]
            scripts.add(tuple((entry["path"], entry["bytes"]) for entry in row["scripts"]))
            shape = (row["first_document_bytes"], row["join_bytes"])
            assert shapes.setdefault((n, version), shape) == shape
            cases[n, version].append(row)

assert len(browsers) == len(scripts) == 1
print("Chromium", browsers.pop(), "client scripts", scripts.pop())
print("Rows, version, document, join, mean reply bytes, median of run p50 and p95 ms, max ms")
for key, rows in sorted(cases.items()):
    assert len(rows) == 4
    replies = [sample for row in rows for sample in row["raw"]]
    print(*key, *shapes[key], round(mean(s["bytes"] for s in replies), 2),
          round(median(r["median_ms"] for r in rows), 3),
          round(median(r["p95_ms"] for r in rows), 3),
          round(max(s["ms"] for s in replies), 3))
