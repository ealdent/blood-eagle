"""Check repeated rollout reports. Summarize medians without pooling batches."""
import argparse
import json
from math import isfinite
from pathlib import Path
from statistics import median


CASES = ("encode", "cached", "changed")
PREFIX = "rollout.bench_settings_"


def read(path):
    document = json.loads(path.read_text())
    if document.get("ok") is not True:
        raise ValueError(f"{path} failed")
    cases = {}
    for row in document["benchmarks"]:
        name = row["name"].removeprefix(PREFIX)
        if name in cases or not row["name"].startswith(PREFIX):
            raise ValueError(f"{path} unexpected benchmark {name}")
        stats = row["stats"]
        if (not row["checksum"] or len(row["batch_ns"]) != stats["samples"] or
                not stats["samples"] or not stats["iters_per_sample"] or
                stats["total_iters"] != stats["samples"] * stats["iters_per_sample"]):
            raise ValueError(f"{path} incomplete samples for {name}")
        for stat in ("median_ns_per_iter", "p95_ns_per_iter", "allocs_per_iter", "heap_bytes_per_iter"):
            if not isfinite(stats[stat]) or stats[stat] < 0:
                raise ValueError(f"{path} invalid {stat}")
        if not 0 < stats["median_ns_per_iter"] <= stats["p95_ns_per_iter"]:
            raise ValueError(f"{path} inconsistent times for {name}")
        cases[name] = stats
    return cases


def summarize(paths, small):
    runs = [read(path) for path in paths]
    names = [key + suffix for suffix in (("",) if small else ("", "_wide")) for key in CASES]
    for path, run in zip(paths, runs):
        if run.keys() != set(names):
            raise ValueError(f"{path} expected {names}, found {list(run)}")
    print("case                  median ns     range of medians   allocs   heap B")
    for name in names:
        rows = [run[name] for run in runs]
        values = [stats["median_ns_per_iter"] for stats in rows]
        calls = median(stats["allocs_per_iter"] for stats in rows)
        heap = median(stats["heap_bytes_per_iter"] for stats in rows)
        print(f"{name:<22} {median(values):>8.1f}   {min(values):>7.1f} .. {max(values):>7.1f}"
              f"   {calls:>6g}   {heap:>6g}")
    for suffix in (("",) if small else ("", "_wide")):
        hits = sum(run["cached" + suffix]["median_ns_per_iter"] <
                   run["encode" + suffix]["median_ns_per_iter"] for run in runs)
        print(f"{suffix.lstrip('_') or 'small'} hit below encode in {hits}/{len(runs)} runs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--small", action="store_true", help="read early three-case measurements")
    options = parser.parse_args()
    try:
        summarize(options.paths, options.small)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
