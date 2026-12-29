"""Time successful peer broadcasts before and after enabling receiver recovery."""

import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import statistics
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
from scaling import sample


CASES = ("baseline", "default", "opt_in")


def orders(pilot):
    if pilot:
        return (CASES, CASES[::-1], ("opt_in", "baseline", "default"), ("default", "baseline", "opt_in"))
    return tuple(itertools.permutations(CASES))


def cgroup():
    try:
        rows = Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines()
    except OSError:
        return {}
    return {key: int(value) for key, value in (row.split() for row in rows)}


def binaries(before, after):
    return {name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in (("before", before), ("after", after))}


def measure(args):
    params = argparse.Namespace(samples=args.samples or (1000 if args.pilot else 2000), readers=12, size=1024)
    reports = []
    for index, order in enumerate(orders(args.pilot)):
        for case in order:
            binary = args.before if case == "baseline" else args.after
            with patch.dict(os.environ, BLOOD_LEGACY_JSON="2" if case == "opt_in" else "0"):
                start = cgroup()
                result = sample(binary, 2, params)
                stop = cgroup()
            result.update(order=index, case=case, before=start, after=stop)
            reports.append(result)
    return dict(parameters=vars(params), cpu=sorted(os.sched_getaffinity(0)), runs=reports,
                sha256=binaries(args.before, args.after))


def show(data):
    params = data["parameters"]
    runs = data["runs"]
    expected = [(index, case) for index, order in enumerate(orders(len(runs) == 12)) for case in order]
    assert [(run["order"], run["case"]) for run in runs] == expected
    for run in runs:
        assert run["nodes"] == 2 and run["layout"] == "round robin" and run["readers"] == params["readers"]
        times = run["elapsed_ns"]
        assert len(times) == params["samples"] and min(times) > 0
        assert statistics.median(times) / 1000 == run["median_us"]
        assert sorted(times)[math.ceil(0.95 * len(times)) - 1] / 1000 == run["p95_us"]
    for case in CASES:
        selected = [run for run in runs if run["case"] == case]
        for name, values in (
            ("median", [r["median_us"] for r in selected]),
            ("p95", [r["p95_us"] for r in selected]),
            ("sender CPU", [r["owner_cpu_us_by_node"][0] for r in selected]),
            ("receiver CPU", [r["owner_cpu_us_by_node"][1] for r in selected]),
        ):
            if None not in values:
                print(f"{case:8} {name:12} {statistics.median(values):7.2f} [{min(values):.2f}, {max(values):.2f}] µs",
                      file=sys.stderr)
    if all("nr_throttled" in run[stage] for run in runs for stage in ("before", "after")):
        total = sum(run["after"]["nr_throttled"] - run["before"]["nr_throttled"] for run in runs)
        print(f"{total} throttled group periods in {len(runs)} runs", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, nargs="?")
    parser.add_argument("after", type=Path, nargs="?")
    parser.add_argument("--samples", type=int)
    parser.add_argument("--pilot", action="store_true", help="repeat the four-order preliminary schedule")
    parser.add_argument("--check", type=Path, help="verify a saved JSON report")
    args = parser.parse_args()
    if args.check is not None:
        show(json.loads(args.check.read_text()))
    elif args.before is None or args.after is None or (args.samples is not None and args.samples < 1):
        parser.error("supply both builds and positive samples, or --check FILE")
    else:
        result = measure(args)
        show(result)
        print(json.dumps(result, separators=(",", ":")))
