"""Check the cost of visiting a full LiveView directory and updating an inactive page."""

import argparse
import json
import math
from pathlib import Path


# Only check hot paths for which the fixtures establish a clear contract.
# These limits cover cumulative allocation traffic, irrespective of CPU speed.
LIMITS = {
    "layers.bench_pulse_owners_reject_64": (0, 0),
    "layers.bench_pulse_owners_reject_4096": (0, 0),
    "layers.bench_pulse_owners_jobs_reject_4096": (0, 0),
    "layers.bench_pulse_owners_prune_4096": (0, 0),
    "layers.bench_pulse_owners_upload_reject_256": (0, 0),
    "layers.bench_pulse_owners_visit_4096": (0, 0),
    "layers.bench_pulse_owners_store_reject_4096": (5, 320),
    "phxboard.bench_tally_round_trip": (105, 48 * 1024),
    "phxboard.bench_tally_species": (10, 7 * 1024),
    "phxboard.bench_review_join_forty_payload": (120, 96 * 1024),
    "phxboard.bench_review_saved_star": (53, 19 * 1024),
    "phxboard.bench_detached_mark": (7, 4096),
    "phxboard.bench_detached_filter": (200, 128 * 1024),
}


def check(paths):
    found = {}
    for path in paths:
        report = json.loads(path.read_text())
        if report["ok"] is not True:
            raise ValueError(f"{path} contains failed benchmarks")
        for row in report["benchmarks"]:
            name = row["name"].replace("layers.bench_live_", "layers.bench_pulse_", 1)
            if name not in LIMITS:
                continue
            if name in found:
                raise ValueError(f"duplicate fixture {name}")
            stats = row["stats"]
            if not row["checksum"] or stats["total_iters"] < 1 or stats["samples"] < 1:
                raise ValueError(f"{name} did not complete")
            used = stats["allocs_per_iter"], stats["heap_bytes_per_iter"]
            if not all(math.isfinite(n) and 0 <= n <= cap for n, cap in zip(used, LIMITS[name])):
                raise ValueError(f"{name} used {used} allocations and bytes, budget {LIMITS[name]}")
            found[name] = used
    missing = sorted(LIMITS.keys() - found.keys())
    if missing:
        raise ValueError(f"missing fixtures {missing}")
    for name, (calls, size) in sorted(found.items()):
        print(f"{name} used {calls:g} allocations and {size:g} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    try:
        check(parser.parse_args().reports)
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"LiveView allocation check failed: {error}") from error
