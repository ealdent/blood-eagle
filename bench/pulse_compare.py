"""Run the same saved edit in four clean, prebuilt source trees, in balanced order."""

from collections import defaultdict
import hashlib
import json
from math import ceil
import os
from pathlib import Path
from statistics import mean, median
import subprocess
import sys


def order():
    # Across four rounds each binary runs once in every position and
    # immediately follows every other binary once within a round.
    for i in (0, 1, 2, 3, 3, 2, 1, 0):
        yield [(i + j) % 4 for j in (0, 1, 3, 2)]


def checkout(path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=path, text=True).strip()

    if git("status", "--porcelain"):
        raise ValueError(f"{path} has uncommitted changes")
    return dict(revision=git("rev-parse", "HEAD"),
                executable=hashlib.sha256((path / "build/phxboard").read_bytes()).hexdigest())


def run(trees, out):
    builds = [checkout(path) for path in trees]
    assert len({item["revision"] for item in builds}) == 4
    trials = []
    for trial, sequence in enumerate(order(), 1):
        for i in sequence:
            label = builds[i]["revision"][:7]
            print(f"Round {trial}, {label}", flush=True)
            script = "tests/pulse/phoenix-bench.mjs"
            if not (trees[i] / script).is_file():
                # Historical releases ship the benchmark at its original path.
                script = "tests/live/phoenix-bench.mjs"
            raw = subprocess.check_output(
                ["node", script, "build/phxboard", "100", "--summary"],
                cwd=trees[i], timeout=90, env={**os.environ, "BLOOD_THREADS": "4"})
            data = json.loads(raw)
            assert data["checkout"] == {"revision": builds[i]["revision"], "modified": False}
            trials.append(data)
    assert builds == [checkout(path) for path in trees]
    report = dict(builds=builds, trials=trials)
    summarize(report)
    out.write_text(json.dumps(report, separators=(",", ":")) + "\n")


def summarize(report):
    builds, trials = report["builds"], report["trials"]
    expected = [i for sequence in order() for i in sequence]
    assert len(trials) == len(expected)
    cases = defaultdict(list)
    browsers, assets, processors = set(), set(), set()
    for trial, i in zip(trials, expected):
        assert not trial["checkout"]["modified"]
        assert trial["checkout"]["revision"] == builds[i]["revision"]
        assert trial["scenario"] == "Saved star in review and updated summary total"
        assert trial["warmup"] == 10 and [r["rows"] for r in trial["results"]] == [3, 40]
        browsers.add(trial["browser"])
        processors.add(trial["cpu"])
        for row in trial["results"]:
            samples = row["raw"]
            assert len(samples) == row["samples"] == 100
            times = sorted(event["ms"] for event in samples)
            assert times[49] == row["median_ms"] and times[94] == row["p95_ms"]
            assert mean(event["bytes"] for event in samples) == row["mean_reply_bytes"]
            assets.add(tuple((s["path"], s["bytes"]) for s in row["scripts"]))
            cases[row["rows"], i].append(row)
    assert len(browsers) == len(assets) == len(processors) == 1
    print("Chromium", browsers.pop(), processors.pop(), assets.pop())
    print("Rows, release, HTML, join, edit B, median p50/p95, pooled p99, max ms")
    for (count, i), rows in sorted(cases.items()):
        assert len(rows) == 8
        shape = {(r["first_document_bytes"], r["join_bytes"], r["mean_reply_bytes"]) for r in rows}
        assert len(shape) == 1
        durations = sorted(event["ms"] for r in rows for event in r["raw"])
        print(count, builds[i]["revision"][:7], *shape.pop(),
              round(median(r["median_ms"] for r in rows), 3),
              round(median(r["p95_ms"] for r in rows), 3),
              round(durations[ceil(.99 * len(durations)) - 1], 3), round(max(durations), 3))

    print("Rows, final minus original paired p50/p95 ms, min / median / max")
    for count in (3, 40):
        for field in ("median_ms", "p95_ms"):
            delta = [end[field] - start[field] for start, end in zip(cases[count, 0], cases[count, 3])]
            print(count, field, *(round(f(delta), 3) for f in (min, median, max)))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        summarize(json.loads(Path(sys.argv[1]).read_text()))
    elif len(sys.argv) == 6:
        run([Path(p).resolve() for p in sys.argv[2:]], Path(sys.argv[1]))
    else:
        sys.exit("Usage: python3 bench/pulse_compare.py REPORT.json [FIRST SECOND THIRD FOURTH]")
