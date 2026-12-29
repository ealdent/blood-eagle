"""Verify room-window driver output and save process counters and per-size ranks."""

import argparse
import hashlib
import json
from pathlib import Path
import runpy
import statistics


ROOT = next(p for p in Path(__file__).resolve().parents if (p / 'tests/cluster/room_window.py').is_file())
PROFILE = runpy.run_path(str(ROOT / "tests/cluster/room_window.py"))
SIZES = list(PROFILE["SIZES"])
FIELDS = ("local_ns", "replica_ns", "paired_ns", "allocations", "heap_bytes")
PROCESS = ("duration_ns", "process_cpu_ns", "heap_bytes", "allocations", "rss_before", "rss_after", "peak_rss")
RANKS = ("p50", "p95", "p100")


def check(group, reported, peak, wide, status):
    for sample in group:
        PROFILE["validate"](sample, peak, wide, status)
        before, after = sample["rss_before"], sample["rss_after"]
        growth = None if before is None or after is None else after - before
        if growth != sample["rss_growth"]:
            raise ValueError("RSS growth disagrees with endpoints")
    actual = json.loads(json.dumps(PROFILE["summarize"](group)))
    if reported != actual:
        raise ValueError("archived distribution disagrees with departure observations")


def case(name, path):
    data = path.read_bytes()
    raw = json.loads(data)
    lead = raw["samples"]["baseline"][0]
    peak, wide, status = lead["peak_per_room"], lead["wide"], lead["status"]
    rounds = len(raw["samples"]["baseline"])
    result = {"name": name, "peak": peak, "wide": wide, "status": status, "rounds": rounds,
              "sha256": hashlib.sha256(data).hexdigest()}
    for variant in ("baseline", "candidate"):
        group = raw["samples"][variant]
        if not rounds or len(group) != rounds:
            raise ValueError("missing matched process")
        summary = raw["summary"][variant]
        check(group, summary, peak, wide, status)
        slow = summary["slowest_all_ns"]
        series = summary["remaining"]
        result[variant] = {
            "process": [[row[key] for key in PROCESS] for row in group],
            "slowest_all_ns": {phase: {rank: stats[rank] for rank in RANKS} for phase, stats in slow.items()},
            "slowest_window_ns": summary["slowest_window_ns"],
            "window_total_ns": summary["window_total_ns"],
            "all_paired_at_32": slow["paired"]["at"].get("32", 0),
            "series": {
                field: {rank: [series[str(i)][field][rank] for i in SIZES] for rank in RANKS}
                for field in FIELDS
            },
        }
    return result


def checked_value(group, name):
    rows = [dict(zip(PROCESS, row)) for row in group["process"]]
    numbers = [row["rss_after"] - row["rss_before"] if name == "rss_growth" else row[name] for row in rows]
    if name in ("heap_bytes", "allocations") and len(set(numbers)) != 1:
        raise ValueError(f"{name} varied by process")
    return statistics.median(numbers)


def display(report):
    if report["remaining"] != SIZES or report["process_fields"] != list(PROCESS):
        raise ValueError("unsupported measurement layout")
    for item in report["cases"]:
        print(item["name"], item["rounds"], "pairs")
        for variant in ("baseline", "candidate"):
            info = item[variant]
            if len(info["process"]) != item["rounds"]:
                raise ValueError("unexpected process count")
            for field in FIELDS:
                dist = info["series"][field]
                if not all(len(dist[k]) == len(SIZES) for k in RANKS):
                    raise ValueError("truncated window")
                for low, mid, high in zip(*(dist[k] for k in RANKS)):
                    if not 0 <= low <= mid <= high:
                        raise ValueError("inconsistent ranks")
            print(f"  {variant} RSS growth {checked_value(info, 'rss_growth') / 2**20:.2f} MiB, "
                  f"heap {checked_value(info, 'heap_bytes'):,.0f} B in {checked_value(info, 'allocations'):,.0f} allocations, "
                  f"elapsed {checked_value(info, 'duration_ns') / 1e6:.2f} ms, "
                  f"CPU {checked_value(info, 'process_cpu_ns') / 1e6:.2f} ms")
            at32 = info["series"]["paired_ns"]
            window = info["slowest_window_ns"]["paired"]
            all_sizes = info["slowest_all_ns"]["paired"]
            print("    paired µs at 32, slowest in 80–16, slowest across all departures")
            for rank in RANKS:
                print(f"    {rank} {at32[rank][SIZES.index(32)] / 1e3:.3f} "
                      f"{window[rank] / 1e3:.3f} {all_sizes[rank] / 1e3:.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="*", type=Path, help="one raw paired driver report per scenario")
    parser.add_argument("--save", type=Path, help="save a compact copy of the verified results")
    args = parser.parse_args()
    if args.inputs:
        report = {"process_fields": list(PROCESS), "remaining": SIZES,
                  "cases": [case(p.stem, p) for p in args.inputs]}
        if args.save:
            args.save.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    else:
        if args.save:
            parser.error("--save needs paired driver reports")
        report = json.loads(Path(__file__).with_name("measurements.json").read_text())
    display(report)


if __name__ == "__main__":
    main()
