"""Verify the compiler and HTTP samples and recompute medians and paired changes."""
from collections import defaultdict
import json
from math import isclose
from pathlib import Path
from statistics import median

DEST = Path(__file__).resolve().parent
REVISION = "97b0a86a5bd428cf675d05b4b5e4bb7099b5b0e7"


def report(name):
    data = json.loads((DEST / f"{name}.json").read_text())
    assert data["revision"] == REVISION
    return data


def checks():
    builds = report("builds")
    data = report("checks")
    assert data["platform"] == builds["platform"] and data["threads"] == "1"
    roles = ("baseline", "candidate")
    by_role = {r["role"]: r for r in builds["samples"]}
    assert by_role["candidate"]["pin"] == REVISION
    assert by_role["baseline"]["pin"] == "26ae59b9355383d648003ab72d9ed7c3403c4240"
    rows = data["samples"]
    assert [(r["round"], r["role"]) for r in rows] == [
        (i, name) for i in range(1, 4) for name in (roles if i % 2 else roles[::-1])]
    pairs = defaultdict(list)
    for row in rows:
        role = row["role"]
        assert all(row[k] == by_role[role][k] for k in ("pin", "compiler", "compiler_sha256"))
        for phase in ("cold", "warm"):
            assert row[phase]["output"] == "ok: check"
            for metric in ("cpu_ns", "wall_ns"):
                value = row[phase][metric]
                assert value > 0
                pairs[phase, metric, role].append(value / 1e9)
    for phase in ("cold", "warm"):
        for metric in ("cpu_ns", "wall_ns"):
            old, new = (pairs[phase, metric, role] for role in roles)
            change = [(b / a - 1) * 100 for a, b in zip(old, new)]
            print(phase, metric.removesuffix("_ns"), "median seconds",
                  round(median(old), 3), round(median(new), 3),
                  "paired change %", *(round(x, 2) for x in change))


def load(name, runs):
    data = report(name)
    assert not data["dirty"] and data["blood"].startswith("blood 0.0.25 ")
    baseline, candidate = report("builds")["samples"]
    assert baseline["compiler"].startswith("blood 0.0.24 ")
    assert candidate["compiler"] == data["blood"]
    assert data["catalog_sha256"] == candidate["catalog_sha256"]
    if name == "traffic":
        assert data["baseline_sha256"] == baseline["catalog_sha256"]
    assert baseline["catalog_sha256"] == candidate["catalog_sha256"]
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
        assert [r["round"] for r in rows] == list(range(1, 5))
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
        assert old["listeners"] == 1
        results[old["scenario"], old["mode"]].append((old, new))
    for key, pairs in results.items():
        assert len(pairs) == 4
        for label, metric in (("r/s", lambda r: r["rps"]), ("p95", p95), ("CPU", cpu)):
            delta = [(metric(new) / metric(old) - 1) * 100 for old, new in pairs]
            print(*key, label, "paired change %", *(round(x, 1) for x in delta),
                  "median", round(median(delta), 1))


def main():
    checks()
    count = 0
    for name, n in (("traffic", 96), ("reserve", 8), ("keys", 8)):
        samples = load(name, n)
        summary(name, samples)
        if name == "traffic":
            paired(samples)
        count += sum(r["responses"] for r in samples)
    print(count, "timed responses in 112 runs")


if __name__ == "__main__":
    main()
