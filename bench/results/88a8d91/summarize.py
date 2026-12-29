"""Verify the paired catalog reports and recompute the published medians."""

import json
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parents[1]))
import disconnect


def read(name):
    return json.loads((HERE / name).read_text())


def summarize(prefix):
    traffic, loss = read(prefix + "traffic.json"), read(prefix + "disconnect.json")
    assert traffic["catalog_sha256"] == loss["sha256"]
    assert traffic["workers"] == 8 and traffic["max_in_flight"] == 32
    assert loss["workers"] == 1 and loss["max_in_flight"] == 2 and loss["delay_ms"] == 200
    assert loss["pairs"] == 16
    rows = disconnect.check(loss)
    assert rows == loss["summary"]
    for row in rows:
        assert row["cancelled"] == (16 if row["mode"] == "linked" else 0)
        print(row["close"], row["mode"], round(row["median_ms"], 4), "ms")
    samples = traffic["samples"]
    assert len(samples) == 84
    print(prefix + "traffic.json", sum(s["responses"] for s in samples), "responses")
    for sample in samples:
        paths = sample["by_path"].values()
        assert sample["responses"] == sum(p["responses"] for p in paths)
        assert sample["elapsed_ns"] >= traffic["duration_ms"] * 1_000_000
        assert sample["workers"] == 8 and sample["runtime_threads"] == 2
        assert sample["delay_ms"] == (10 if sample["scenario"] in ("slow", "isolation") else 0)
        for row in [sample, *paths]:
            assert row["responses"] > 0
            assert row["rps"] == round(row["responses"] * 1e9 / sample["elapsed_ns"], 1)
            times = row["latency_ns"]
            assert 0 < times["p50"] <= times["p95"] <= times["p99"] <= times["max"]
    for name in ("json", "health", "slow", "isolation"):
        for n in ([8] if name == "isolation" else [1, 8]):
            for mode in ("serve", "linked"):
                group = [s for s in samples if (s["scenario"], s["clients"], s["mode"]) == (name, n, mode)]
                assert sorted(s["round"] for s in group) == list(range(1, 7))
                cpu = median(s["server_cpu_ns_per_response"] for s in group)
                for path in (["/api/books/7", "/api/books/42"] if name == "isolation" else [""]):
                    measured = [s["by_path"][path] if path else s for s in group]
                    rps = median(s["rps"] for s in measured)
                    p95 = median(s["latency_ns"]["p95"] for s in measured)
                    print(f"{name:9} {n} {mode:6} {path:13} {rps:9.2f} rps {p95/1000:10.2f} us"
                          f" p95 {cpu/1000:8.2f} us CPU per reply across paths")
    return traffic["catalog_sha256"]


if __name__ == "__main__":
    assert summarize("") == summarize("busy-")
    allocations = read("allocations.json")
    assert allocations["ok"]
    actual = {b["name"]: (b["stats"]["allocs_per_iter"], b["stats"]["heap_bytes_per_iter"])
              for b in allocations["benchmarks"]}
    assert actual == {"layers.bench_linked_worker": (0, 0), "layers.bench_linked_watch": (1, 216)}
    print(actual)
