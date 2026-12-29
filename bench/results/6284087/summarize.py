"""Recompute the tables in README.md from the adjacent raw files."""
from collections import defaultdict
import json
from math import ceil
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / f"{name}.json").read_text())


def transfers(prefix):
    data = read(prefix + "http2")
    print("H2", data["ms"], "ms", data["rounds"], "rounds",
          sum(r["health"]["count"] for r in data["rows"]), "health checks",
          sum(r["uploads"] for r in data["rows"]), "8 MiB files")
    groups = defaultdict(list)
    for row in data["rows"]:
        groups[row["tls"], row["mode"]].append(row)
    print("TLS mode | checks/s, median/p95/p99 us, upload MiB/s, server cores, held KiB delta, peak KiB")
    for key, group in groups.items():
        assert len(group) == data["rounds"]
        print(key, *[round(median(column), 3) for column in zip(*[
            (r["health_rps"], r["health"]["median_us"], r["health"]["p95_us"], r["health"]["p99_us"],
             r["upload_mib_s"] or 0, r["cpu_cores"], r["ready_kib"] - r["baseline_kib"],
             r["high_water_kib"]) for r in group])])


def mounts(prefix, name):
    groups = defaultdict(list)
    count = 0
    for n in range(1, 4):
        for row in read(f"{prefix}{name}-{n}"):
            assert len(row["elapsed_ns"]) == row["count"]
            count += row["count"]
            groups[row["scenario"], row["mounts"], row.get("target", "")].append(row)
    print(prefix + name, count, "operations | median/p95 us, listener CPU us (median, min, max)")
    for key, group in groups.items():
        assert len(group) == 6
        cpu = [r["server_main_thread_us"] for r in group]
        print(key, *[round(n, 2) for n in (median(r["median_us"] for r in group),
              median(r["p95_us"] for r in group), median(cpu), min(cpu), max(cpu))])


def saves(name):
    print(name, "rows, batch median/p95 us, individual median/p95 us, median speed ratio")
    for row in read(name)["results"]:
        measures = []
        for method in ("batch", "individual"):
            samples = sorted(row["elapsed_ns"][method])
            assert len(samples) == row["rounds"]
            measures.extend((median(samples) / 1000, samples[ceil(.95 * len(samples)) - 1] / 1000))
        print(row["rows"], *[round(x, 2) for x in measures], round(measures[2] / measures[0], 2))


for prefix in ("", "long-"):
    transfers(prefix)
    for name in ("metadata", "matched"):
        mounts(prefix, name)
for name in ("sqlite", "pg"):
    saves(name)
for path in sorted(ROOT.glob("phx-*.json")):
    for bench in read(path.stem)["benchmarks"]:
        stats = bench["stats"]
        print(path.stem, bench["name"], stats["samples"], "samples,", stats["allocs_per_iter"],
              "allocations,", stats["heap_bytes_per_iter"], "heap bytes per iteration")
