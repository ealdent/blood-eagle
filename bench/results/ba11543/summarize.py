"""Recompute per-run medians and paired changes from checked HTTP samples."""
from collections import defaultdict
import json
from math import isclose
from pathlib import Path
from statistics import median

DEST = Path(__file__).resolve().parent
CONTROL = "a4c4615d81a1d977e7a20a48d9a9e0bee52c180d830743017d73eb2b53e3e6d6"
CACHED = "3e4a3676d74811561edda564f982006e31a9dbef6236db77c0a0655fee66eda9"


def load(name, runs):
    data = json.loads((DEST / f"{name}.json").read_text())
    assert data["catalog_sha256"] == (CACHED if name == "notify" else CONTROL)
    if name == "notify":
        assert data["baseline_sha256"] == CONTROL
    assert data["workers"] == 8 and data["max_in_flight"] == 32
    assert data["warmup_ms"] == 200 and data["duration_ms"] == 1150
    assert len(data["samples"]) == runs
    for row in data["samples"]:
        assert row["workers"] == 8 and row["runtime_threads"] == "default"
        assert row["elapsed_ns"] >= data["duration_ms"] * 1000000
        assert row["responses"] == sum(p["responses"] for p in row["by_path"].values())
        for p in [row, *row["by_path"].values()]:
            assert p["responses"] > 0
            assert isclose(p["rps"], p["responses"] * 1e9 / row["elapsed_ns"], abs_tol=0.051)
            latency = p["latency_ns"]
            assert 0 < latency["p50"] <= latency["p95"] <= latency["p99"] <= latency["max"]
    return data["samples"]


def p95(row):
    if row["scenario"] == "isolation":
        return row["by_path"]["/api/books/7"]["latency_ns"]["p95"] / 1e6
    if row["scenario"] == "reservation":
        return row["by_path"]["/books/7"]["latency_ns"]["p95"] / 1e6
    return row["latency_ns"]["p95"] / 1e6


def fast(row):
    path = "/books/7" if row["scenario"] == "reservation" else "/api/books/7"
    return row["by_path"].get(path, {}).get("rps", 0)


def slow(row):
    return row["by_path"].get("/api/books/42", {}).get("rps", 0)


def cpu(row):
    return row["server_cpu_ns_per_response"] / 1000


def summary(name, samples):
    groups = defaultdict(list)
    for row in samples:
        groups[(row["scenario"], row["clients"], row["mode"], row["listeners"],
                row["per_book_workers"], row.get("build", ""))].append(row)
    print(name, "scenario, clients, mode, listeners, key cap, build, total r/s, fast r/s, book42 r/s, p95 ms, CPU µs")
    for key, rows in groups.items():
        assert [r["round"] for r in rows] == list(range(1, 7 if name == "notify" else 5))
        values = [median(f(r) for r in rows) for f in (lambda r: r["rps"], fast, slow, p95, cpu)]
        print(*key, *(round(x, 4) for x in values))
    print("replies", sum(r["responses"] for r in samples))


def paired(samples):
    results = defaultdict(list)
    for i in range(0, len(samples), 2):
        pair = samples[i:i+2]
        if pair[0]["round"] % 2 == 0:
            pair.reverse()
        old, new = pair
        assert old["build"] == "baseline" and new["build"] == "candidate"
        assert all(old[k] == new[k] for k in ("round", "clients", "mode", "scenario", "listeners"))
        assert old["mode"] == "compact" and old["listeners"] == 1
        results[old["scenario"], old["clients"]].append((old, new))
    for key, pairs in results.items():
        assert len(pairs) == 6
        for label, metric in (("r/s", lambda r: r["rps"]), ("p95", p95), ("CPU", cpu)):
            delta = [(metric(new) / metric(old) - 1) * 100 for old, new in pairs]
            print(*key, label, "paired change %", *(round(x, 1) for x in delta),
                  "median", round(median(delta), 1))


def main():
    count = 0
    for name, n in (("latest", 48), ("notify", 60), ("reserve", 8), ("keys", 16), ("many", 24)):
        samples = load(name, n)
        summary(name, samples)
        if name == "notify":
            paired(samples)
        count += sum(r["responses"] for r in samples)
    print(count, "timed responses in 156 runs")


if __name__ == "__main__":
    main()
