"""Validate and summarize all paired listener runs and isolated statements."""
from itertools import permutations, product
import json
from math import ceil
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
BUILDS = {
    "library": "3617eb0ab6e7bb34edc3053f0108185ba75503b9485ec8674dd0676ab5c511be",
    "indexed": "2996716f31d25bc6a93423957e09cd83ab449409969898d8528822af3d0c5d39",
}
MIX = list(permutations(("plain", "keyed", "repeat")))
SWEEPS = list(product((64, 2048, 8192), (0, 256)))


def percentile(ns, q):
    return round(sorted(ns)[ceil(len(ns) * q / 100) - 1] / 1000, 3)


def load(build, run):
    data = json.loads((ROOT / f"{build}-{run}.json").read_text())
    assert data["binary_sha256"] == BUILDS[build] and data["count"] == 300
    assert ("postgres" in data) == (run in (1, 4))
    for backend in ["sqlite"] + (["postgres"] if "postgres" in data else []):
        assert len(data[backend]) == 6
        for i, block in enumerate(data[backend], 1):
            assert tuple(block) == MIX[i % 6]
            for case in block.values():
                assert case["count"] == 300 and case["total_ns"] > 0
                assert 0 < case["p50_us"] <= case["p95_us"] <= case["p99_us"]
    assert [(r["live"], r["expired"]) for r in data["sweep"]] == SWEEPS
    for row in data["sweep"]:
        assert len(row["ns"]) == row["count"] == 32 and min(row["ns"]) > 0
        for q in (50, 95, 99):
            assert row[f"p{q}_us"] == percentile(row["ns"], q)
    return data


def statements():
    modes = ("update", "insert", "sweep", "select")
    sizes = (64, 512, 2048, 8192)
    rows = {key: [] for key in product(sizes, modes)}
    for run in range(1, 4):
        seen = set()
        for line in (ROOT / f"queries-{run}.txt").read_text().splitlines():
            size, mode, ns = line.split()
            key = int(size), mode
            assert key not in seen and int(ns) > 0
            rows[key].append(int(ns))
            seen.add(key)
        assert seen == rows.keys()
    print("median of three means, µs", *modes)
    for size in sizes:
        print(size, *(median(rows[size, m]) / 1000 for m in modes))


def main():
    variants = {b: [load(b, i) for i in range(1, 5)] for b in BUILDS}
    total = 0
    print("backend, operation, build, count, median block p50/p95/p99 µs, r/s, first/last p50 µs")
    for backend, mode in product(("sqlite", "postgres"), MIX[0]):
        pair = []
        for build, runs in variants.items():
            blocks = [b[mode] for r in runs for b in r.get(backend, [])]
            pair.append([b["p50_us"] for b in blocks])
            stats = [median(b[f"p{q}_us"] for b in blocks) for q in (50, 95, 99)]
            rate = median(b["count"] * 1e9 / b["total_ns"] for b in blocks)
            edges = [median(pair[-1][i::6]) for i in (0, 5)]
            n = sum(b["count"] for b in blocks)
            total += n
            print(backend, mode, build, n, *(round(x, 2) for x in [*stats, rate, *edges]))
        delta = [100 * (b / a - 1) for a, b in zip(*pair, strict=True)]
        print("paired p50 change %, min/median/max", *(round(f(delta), 2) for f in (min, median, max)))
    print("SQLite live, expired, build, count, pooled p50/p95/max µs")
    for i, (live, expired) in enumerate(SWEEPS):
        for build, runs in variants.items():
            ns = [t for r in runs for t in r["sweep"][i]["ns"]]
            print(live, expired, build, len(ns), *(percentile(ns, q) for q in (50, 95, 100)))
            total += len(ns)
    assert total == 66336
    print(total, "timed requests")
    statements()


if __name__ == "__main__":
    main()
