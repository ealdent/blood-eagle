"""Check the alternating request mix and recompute medians of the six trials."""
from itertools import permutations
import json
from pathlib import Path
from statistics import median


def load():
    data = json.loads(Path(__file__).with_name("creates.json").read_text())
    print("Executable", data["binary_sha256"])
    n = data["count"]
    assert n == 300
    orders = list(permutations(["plain", "keyed", "repeat"]))
    for backend in ("sqlite", "postgres"):
        samples = data[backend]
        assert len(samples) == len(orders)
        for i, block in enumerate(samples, 1):
            assert tuple(block) == orders[i % len(orders)]
            for case in block.values():
                assert case["count"] == n and case["total_ns"] > 0
                assert 0 < case["p50_us"] <= case["p95_us"] <= case["p99_us"]
        print(backend, "requests, median p50 / p95 / p99 µs, median requests/s")
        for mode in orders[0]:
            rows = [sample[mode] for sample in samples]
            stats = [median(r[q] for r in rows) for q in ("p50_us", "p95_us", "p99_us")]
            rate = median(n * 1e9 / r["total_ns"] for r in rows)
            print(mode, sum(r["count"] for r in rows), *[round(t, 2) for t in stats], round(rate, 2))
        for mode in ("keyed", "repeat"):
            delta = [(row[mode]["p50_us"] / row["plain"]["p50_us"] - 1) * 100 for row in samples]
            print(mode, "change vs plain p50 %, min, median, max", *(round(f(delta), 1) for f in (min, median, max)))


if __name__ == "__main__":
    load()
