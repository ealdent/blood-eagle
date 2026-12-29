"""Run the full layers package with bounded Blood benchmark drivers."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
# Blood 0.0.25 failed to resolve the generated 187-case driver. Keep
# related fixtures in one process without depending on a compiler limit.
MAX_CASES = 96


def batches(directory):
    paths, expected = [], set()
    for path in sorted(directory.rglob("*.blood")):
        if path.name == "package.blood":
            continue
        names = re.findall(r"^\s*pub\s+fn\s+(bench_\w+)", path.read_text(), re.MULTILINE)
        if len(names) > MAX_CASES:
            raise ValueError(f"split {path} into files of up to {MAX_CASES} benchmarks")
        if len(expected) + len(names) > MAX_CASES:
            yield paths, expected
            paths, expected = [], set()
        paths.append(path)
        expected.update("layers." + name for name in names)
    if paths:
        yield paths, expected


def validate(report, expected):
    if report.get("ok") is not True:
        raise ValueError("Blood reported an unsuccessful layer run")
    observed = [row["name"] for row in report["benchmarks"]]
    if len(observed) != len(set(observed)):
        raise ValueError("duplicate layer measurement")
    if set(observed) != expected:
        raise ValueError(f"layer selection mismatch: {sorted(expected.symmetric_difference(observed))}")


def measure(samples, warmup_ms, min_ms):
    rows = []
    seen = set()
    for paths, expected in batches(ROOT / "bench/layers"):
        if expected & seen:
            raise ValueError(f"duplicate layer definitions: {sorted(expected & seen)}")
        targets = [str(path.relative_to(ROOT)) for path in paths]
        print(f"Running {len(expected)} layers from {targets[0]} to {targets[-1]}", file=sys.stderr, flush=True)
        command = ["blood", "bench", *targets, "--frozen", "--json", "--samples", str(samples),
                   "--warmup-ms", str(warmup_ms), "--min-ms", str(min_ms)]
        result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE)
        if result.returncode:
            sys.stderr.buffer.write(result.stdout)
            raise SystemExit(result.returncode)
        report = json.loads(result.stdout)
        validate(report, expected)
        rows.extend(report["benchmarks"])
        seen.update(expected)
    if not rows:
        raise ValueError("no layer measurements")
    print(f"Verified {len(rows)} distinct layer measurements", file=sys.stderr, flush=True)
    return {"ok": True, "benchmarks": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--warmup-ms", type=int, default=25)
    parser.add_argument("--min-ms", type=int, default=25)
    args = parser.parse_args()
    print(json.dumps(measure(args.samples, args.warmup_ms, args.min_ms)))
