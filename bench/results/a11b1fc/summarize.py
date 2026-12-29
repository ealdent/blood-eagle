"""Check the recorded server and response mix and print the table values."""
from collections import defaultdict
from math import ceil
import json
from pathlib import Path
from statistics import median

BASE = Path(__file__).resolve().parent
executables = set()


def read(name):
    report = json.loads((BASE / (name + ".json")).read_text())
    executables.add(report["binary_sha256"])
    return report


def p95(values):
    return sorted(values)[ceil(0.95 * len(values)) - 1]


def milliseconds(rows, field):
    values = [r[field] / 1e6 for r in rows]
    return " / ".join(f"{v:.3f}" for v in (median(values), p95(values), max(values)))


held = defaultdict(list)
for i in range(1, 4):
    data = read(f"held-{i}")
    assert data["hold_ms"] == 120 and data["rounds"] == 20
    assert [r["per_book"] for r in data["samples"]] == [0, 2, 2, 0] * 10
    for row in data["samples"]:
        cap = row["per_book"]
        assert row["duplicates"] == ([412, 503] if cap else [412, 412])
        assert row["before_release"] == (row["elapsed_ns"] < row["wait_ns"])
        held[cap].append(row)

print("Cap, completed before release, count, median hold ms, PATCH and GET (median / p95 / max ms)")
for cap, rows in sorted(held.items()):
    success = sum(r["before_release"] for r in rows)
    wait = median(r["wait_ns"] for r in rows) / 1e6
    print(cap, success, len(rows), round(wait, 3), "|", milliseconds(rows, "elapsed_ns"), "|", milliseconds(rows, "read_ns"))

for name, count in (("independent", 200), ("longer", 1000)):
    data = read(name)
    print(name, count, "updates per client")
    forward = [(1, 0), (1, 2), (2, 2), (2, 0), (6, 0), (6, 2)]
    assert [(r["clients"], r["per_book"]) for r in data["samples"]] == (forward + forward[::-1]) * 3
    assert data["rounds"] == 6
    loads = defaultdict(list)
    for row in data["samples"]:
        assert row["writers"] == 2 and row["count"] == row["clients"] * count
        assert row["updates_s"] == round(row["count"] * 1e9 / row["elapsed_ns"], 2)
        loads[row["clients"], row["per_book"]].append(row)

    assert set(loads) == {(n, cap) for n in (1, 2, 6) for cap in (0, 2)}
    print("Clients, cap, timed updates, medians of updates/s and p50/p95/p99 us")
    for key, rows in sorted(loads.items()):
        assert len(rows) == data["rounds"]
        metrics = ["updates_s", "p50_us", "p95_us", "p99_us"]
        print(*key, sum(r["count"] for r in rows), *[round(median(r[m] for r in rows), 2) for m in metrics])
    for clients in (1, 2, 6):
        pairs = zip(loads[clients, 0], loads[clients, 2])
        pct = [(a["updates_s"] / b["updates_s"] - 1) * 100 for b, a in pairs]
        print(clients, "client(s) paired rate change %", *(round(v, 1) for v in (min(pct), median(pct), max(pct))))

assert len(executables) == 1
print("Executable", executables.pop())
