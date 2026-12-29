"""Compare cleanup of a single overloaded long-poll session among idle sessions."""
import argparse
from hashlib import sha256
import json
from math import ceil, isclose, isfinite
from pathlib import Path
from statistics import median
import sys

sys.dont_write_bytecode = True
from poll_sessions import measure, verify

SIZES = (0, 64, 512, 1023)
MODES = ("before", "indexed")


def compare(report):
    rows = report["samples"]
    if report["pairs"] < 1 or len(rows) != report["pairs"] * len(SIZES) * len(MODES):
        raise ValueError("incomplete session comparison")
    if len(set(report["sha256"].values())) != 2 or set(report["sha256"]) != set(MODES):
        raise ValueError("expected different before and indexed executables")
    for row in rows:
        values = row["elapsed_ns"]
        if len(values) != row["samples"] or row["samples"] != report["overflows"] or not values:
            raise ValueError("incorrect sample count")
        if min(values) <= 0 or not isclose(median(values) / 1000, row["median_us"]):
            raise ValueError("invalid elapsed times")
        if not isclose(sorted(values)[ceil(.95 * len(values)) - 1] / 1000, row["p95_us"]):
            raise ValueError("incorrect p95")
        cpu = row["server_main_thread_us"]
        if cpu is None or not isfinite(cpu) or cpu <= 0:
            raise ValueError("positive Linux schedstat CPU readings required")
    result = []
    for parked in SIZES:
        groups = []
        for mode in MODES:
            side = [r for r in rows if r["mode"] == mode and r["parked"] == parked]
            side.sort(key=lambda r: r["pair"])
            if [r["pair"] for r in side] != list(range(1, report["pairs"] + 1)):
                raise ValueError(f"wrong pairs for {mode} with {parked} parked")
            groups.append(side)
        for metric in ("server_main_thread_us", "median_us", "p95_us"):
            x, y = [[r[metric] for r in side] for side in groups]
            result.append(dict(parked=parked, metric=metric, before=median(x), indexed=median(y),
                               median_paired_change=median(b - a for a, b in zip(x, y)),
                               lower=sum(b < a for a, b in zip(x, y)), pairs=len(x)))
    return result


def run(args):
    images = dict(before=args.before.resolve(), indexed=args.indexed.resolve())
    # The old implementation can fail this functional check. It is still
    # useful as a timing control for single overflows without broadcasts.
    verify(images["indexed"])
    report = dict(pairs=args.pairs, overflows=args.overflows, samples=[],
                  sha256={k: sha256(p.read_bytes()).hexdigest() for k, p in images.items()})
    for pair in range(1, args.pairs + 1):
        for i, parked in enumerate(SIZES):
            for mode in MODES if (pair + i) % 2 else reversed(MODES):
                row = measure(images[mode], parked, args.overflows)
                report["samples"].append(dict(pair=pair, mode=mode, **row))
        print(f"Checked pair {pair} of {args.pairs}", file=sys.stderr, flush=True)
    report["summary"] = compare(report)
    args.output.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    return report["summary"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--indexed", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pairs", type=int, default=8)
    parser.add_argument("--overflows", type=int, default=100)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        report = json.loads(args.check.read_text())
        result = compare(report)
        if result != report["summary"]:
            raise ValueError("reported summary differs from paired samples")
    else:
        if not (args.before and args.indexed and args.output):
            parser.error("provide --before, --indexed and --output or an existing --check report")
        if not 1 <= args.pairs <= 100 or not 1 <= args.overflows <= 2000:
            parser.error("expected 1–100 pairs of 1–2000 overflows")
        result = run(args)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
