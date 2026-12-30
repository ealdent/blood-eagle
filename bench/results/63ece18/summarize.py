"""Check the quiet-room samples and print the table for each paired run."""

import json
from pathlib import Path
import statistics
import sys

MIB = 1024 * 1024


def check(rows, summary):
    spans = []
    for sample in rows:
        assert (sample["rooms"], sample["peak_per_room"], sample["remaining_per_room"],
                sample["live"]) == (128, 1024, 8, 1024)
        assert len(sample["threshold_ns"]) == 128
        if sample["rss_growth"] is not None:
            assert sample["rss_after"] - sample["rss_before"] == sample["rss_growth"]
        assert all(type(span) is int and span >= 0 for span in sample["threshold_ns"])
        for key in ("duration_ns", "process_cpu_ns", "heap_bytes", "allocations"):
            assert type(sample[key]) is int and sample[key] > 0
        assert sum(sample["threshold_ns"]) <= sample["duration_ns"]
        spans.extend(sample["threshold_ns"])
    spans.sort()
    for percentile in (50, 95):
        rank = (len(spans) * percentile + 99) // 100
        assert spans[rank - 1] == summary[f"departure_p{percentile}_ns"]
    for key in ("rss_growth", "peak_rss", "heap_bytes", "allocations", "duration_ns", "process_cpu_ns"):
        values = [row[key] for row in rows]
        expected = None if None in values else statistics.median(values)
        assert expected == summary["median_" + key]


def report(path):
    data = json.loads(path.read_text())
    count = len(data["samples"]["baseline"])
    assert count > 0 and count == len(data["samples"]["candidate"])
    print(f"{path.name}, {count} pairs and {128 * count} timed departures per build")
    for name in ("baseline", "candidate"):
        runs = data["samples"][name]
        summary = data["summary"][name]
        check(runs, summary)
        print(f"  {name}")
        for field, scale, unit in (
            ("rss_growth", MIB, "MiB"), ("peak_rss", MIB, "MiB"),
            ("heap_bytes", 1, "bytes"), ("allocations", 1, "calls"),
            ("duration_ns", 1e6, "ms"), ("process_cpu_ns", 1e6, "ms"),
        ):
            if summary["median_" + field] is None:
                print(f"    {field} unavailable")
                continue
            values = [run[field] / scale for run in runs]
            print(f"    {field} {statistics.median(values):,.2f} {unit} "
                  f"({min(values):,.2f} to {max(values):,.2f})")
        rates = [261120 * 1e9 / run["duration_ns"] for run in runs]
        shares = [sum(run["threshold_ns"]) / run["duration_ns"] for run in runs]
        print(f"    {statistics.median(rates):,.0f} paired changes/s")
        print(f"    128 departures took {statistics.median(shares):.2%} of elapsed time")
        p50 = summary["departure_p50_ns"] / 1000
        p95 = summary["departure_p95_ns"] / 1000
        print(f"    departure p50 {p50:.3f} µs, p95 {p95:.3f} µs")
    before, after = (data["summary"][key] for key in ("baseline", "candidate"))
    for key in ("median_rss_growth", "median_allocations", "median_heap_bytes",
                "median_duration_ns", "median_process_cpu_ns"):
        if before[key] and after[key] is not None:
            print(f"  {key} change {(after[key] / before[key] - 1) * 100:+.3f}%")
    for key in ("median_heap_bytes", "median_allocations"):
        print(f"  extra {key} per room {(after[key] - before[key]) / 128:,}")
    wins = sum(a["duration_ns"] < b["duration_ns"]
               for b, a in zip(data["samples"]["baseline"], data["samples"]["candidate"]))
    print(f"  candidate finished sooner in {wins} of {count} pairs")


if __name__ == "__main__":
    paths = [Path(arg) for arg in sys.argv[1:]] or sorted(Path(__file__).resolve().parent.glob("*.json"))
    if not paths:
        raise SystemExit("Missing room samples. Run python3 bench/raw.py fetch from the repository root.")
    for path in paths:
        report(path)
