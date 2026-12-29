"""Recompute the tables for the listener's shared HTTP/2 input budget."""
import json
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import body_limits
import interleave


def compare(name, budget, driver, rounds):
    report = json.loads((HERE / f"{name}.json").read_text())
    runs = report["runs"]
    assert report["rounds"] == rounds and len(runs) == 2 * rounds
    print(name, report["cgroup"])
    assert report["client_cpus"] == [4] and report["listener_cpu"] == 3
    assert len({(r["sha256"], r["node"]) for r in runs}) == 1
    for i, run in enumerate(runs):
        assert run["round"] == i // 2 and run["baseline"] is (i % 4 in (0, 3))
        assert run["pending_bytes"] == (0 if run["baseline"] else budget)
    rows = driver.summary(runs)
    assert rows == report["summary"]
    if driver is interleave:
        assert report["threads"] == "2"
        assert sum(r["checks"] for r in rows) == 3072 * rounds
        assert sum(r["echoes"] for r in rows) == 792 * rounds
        assert sum(r["writes"] for r in rows) == 50688 * rounds
        fields = ["adapter", "streams"]
        values = ["p50_ms", "p95_ms", "listener_us", "writes_per_s"]
    else:
        assert all(r["continued"] is False and r["limit"] == 131072 for r in runs)
        assert sum(r["count"] for r in rows) == 2112 * rounds
        fields = ["adapter", "protocol", "operation"]
        values = ["median_ms", "p95_ms", "listener_us"]

    def key(row):
        return tuple(row[k] for k in fields)

    def pairs(records, metric):
        def value(row):
            if metric == "writes_per_s":
                return 1000 * row["writes"] / row["elapsed_ms"]
            return row[metric]
        left = [value(r) for r in records if r["baseline"]]
        right = [value(r) for r in records if not r["baseline"]]
        assert len(left) == len(right) == report["rounds"]
        change = [b - a for a, b in zip(left, right)]
        return f"{sum(v < 0 for v in change)}/{rounds} lower, median change {median(change):+.3f}"

    current = {key(row): row for row in rows if not row["baseline"]}
    for off in rows:
        if not off["baseline"]:
            continue
        on = current[key(off)]
        records = [dict(r, baseline=run["baseline"]) for run in runs for r in run["rows"] if key(r) == key(off)]
        print(*key(off), *(f'{off[k]:.3f} → {on[k]:.3f}' for k in values),
              "p95", pairs(records, "p95_ms"), "CPU", pairs(records, "listener_us"),
              *(["writes/s", pairs(records, "writes_per_s")] if driver is interleave else []))
    return runs[0]["sha256"], runs[0]["node"]


if __name__ == "__main__":
    formats = set()
    for prefix, rounds in [("", 6), ("repeat-", 12)]:
        formats.add(compare(prefix + "serial", 1048576, body_limits, rounds))
        formats.add(compare(prefix + "concurrent", 2097152, interleave, rounds))
    assert len(formats) == 1
    print("Node and listener matched", *formats.pop())
