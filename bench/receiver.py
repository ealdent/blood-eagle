"""Replay one deterministic, pre-encoded HTTP/2 request flight across revisions."""

import argparse
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import NamedTuple

from body_limits import ROOT, limits

DRIVER = ROOT / "bench/receiver/driver.blood.in"
RUNNER = ROOT / "bench/receiver/runner.blood.in"
PACKAGE = "pkg/endpoint/http2"
BUILD = ["blood", "build", "multiplex.main", "--release", "--frozen", "-o"]
PREFIX = "http2.bench_receive_"
NAMES = ("1k", "16k", "48k", "unknown_48k", "split_48k", "trailers_48k",
         "192_frames", "768_frames", "16_streams", "32_streams")
COSTS = ("median_ns_per_iter", "allocs_per_iter", "heap_bytes_per_iter", "buffer_copies_per_iter")


class Suite(NamedTuple):
    driver: Path
    runner: Path
    names: tuple


BURST = Suite(DRIVER, RUNNER, NAMES)
PACED = Suite(DRIVER.with_name("paced.blood.in"), RUNNER.with_name("paced_runner.blood.in"),
              ("single", "eight", "many", "unknown", "split", "final", "fine", "coarse"))


def resolve(name):
    return subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", name + "^{commit}"],
                                   text=True, cwd=ROOT).strip()


def prepare(parent, revision, suite=BURST):
    # A fresh archive keeps the harness out of both the checkout and the
    # library's public API. Use the identical fixture for every revision.
    tree = parent / revision
    tree.mkdir()
    archive = parent / "tree.tar"
    subprocess.run(["git", "archive", "-o", archive, "--format=tar", revision], check=True, cwd=ROOT)
    subprocess.run(["tar", "-xf", archive, "-C", tree], check=True)
    with (tree / PACKAGE / "profile_receiver.blood").open("xb") as source:
        source.write(suite.driver.read_bytes())
    # Use just this program's package manifest inside the private archive.
    # It already depends on HTTP/2 with the right capabilities.
    app = tree / "examples/multiplex"
    original = app.rename(parent / "listener")
    app.mkdir()
    (original / "package.blood").rename(app / "package.blood")
    (app / "main.blood").write_bytes(suite.runner.read_bytes())
    lock = (tree / "package.lock").read_bytes()
    subprocess.run(["blood", "pkg", "fetch"], cwd=tree, check=True, stdout=sys.stderr)
    if lock != (tree / "package.lock").read_bytes():
        raise ValueError(f"{revision} changed its dependency lock")
    return sha256(lock).hexdigest()


def build(directory, revision, identity, suite):
    # Retain executables only if the caller explicitly chose a directory.
    # Check the build inputs and the full executable before every reuse.
    binary = directory / revision
    record = binary.with_suffix(".json")
    if record.is_file():
        manifest = json.loads(record.read_text())
        if (manifest["revision"] != revision or manifest["identity"] != identity
                or manifest["sha256"] != sha256(binary.read_bytes()).hexdigest()):
            raise ValueError(f"stale build in {directory}, choose a fresh directory")
        return manifest
    print(f"Building {revision[:10]}", file=sys.stderr, flush=True)
    with TemporaryDirectory(prefix="receiver-tree-") as temp:
        parent = Path(temp)
        lock = prepare(parent, revision, suite)
        subprocess.run([*BUILD, binary], cwd=parent / revision, check=True, stdout=sys.stderr)
    manifest = dict(identity=identity, revision=revision, lock=lock, sha256=sha256(binary.read_bytes()).hexdigest())
    record.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def verify(report, suite=BURST):
    if report.get("ok") is not True:
        raise ValueError("unsuccessful native measurement")
    samples = {}
    for row in report["benchmarks"]:
        name = row["name"].removeprefix(PREFIX)
        if name not in suite.names or name in samples or not row["name"].startswith(PREFIX):
            raise ValueError(f"unexpected or duplicate fixture {name}")
        stats = row["stats"]
        if not row["checksum"] or stats["total_iters"] < 1 or not stats["samples"]:
            raise ValueError(f"incomplete receiver check in {name}")
        if any(not isfinite(stats[key]) or stats[key] < 0 for key in COSTS):
            raise ValueError(f"invalid cost in {name}")
        if not stats["heap_bytes_per_iter"] or not stats["median_ns_per_iter"]:
            raise ValueError(f"missing receiver work in {name}")
        samples[name] = stats
    if set(samples) != set(suite.names):
        raise ValueError(f"missing fixtures {set(suite.names) - set(samples)}")
    return samples


def summarize(revisions, runs, suite=BURST):
    rows = []
    for revision in revisions:
        series = [verify(r["report"], suite) for r in runs if r["revision"] == revision]
        for name in suite.names:
            stats = {key: median(s[name][key] for s in series) for key in COSTS}
            rows.append(dict(revision=revision, name=name, **stats))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revisions", nargs="+", help="Git commits in baseline-first order")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--min-ms", type=int, default=10)
    parser.add_argument("--build-dir", type=Path, help="keep and reuse release executables here")
    parser.add_argument("--paced", action="store_true", help="replay uploads across flow-control windows")
    opts = parser.parse_args()
    suite = PACED if opts.paced else BURST
    if not (1 <= opts.rounds <= 30 and 1 <= opts.samples <= 100 and 1 <= opts.min_ms <= 1000):
        parser.error("use 1..30 rounds, 1..100 samples and 1..1000 milliseconds per sample")
    revisions = [resolve(name) for name in opts.revisions]
    if len(set(revisions)) != len(revisions):
        parser.error("each revision must be distinct")
    compiler = subprocess.check_output(["blood", "--version"], text=True).strip()
    identity = dict(compiler=compiler, command=BUILD, driver_sha256=sha256(suite.driver.read_bytes()).hexdigest(),
                    runner_sha256=sha256(suite.runner.read_bytes()).hexdigest())
    env = dict(os.environ, RECEIVER_MS=str(opts.min_ms), RECEIVER_SAMPLES=str(opts.samples))
    with TemporaryDirectory(prefix="receiver-") as temp:
        parent = opts.build_dir.resolve() if opts.build_dir else Path(temp)
        parent.mkdir(parents=True, exist_ok=True)
        builds = {rev: build(parent, rev, identity, suite) for rev in revisions}
        locks = {rev: builds[rev]["lock"] for rev in revisions}
        if len(set(locks.values())) != 1:
            raise ValueError("comparison would also change the dependency lock")
        runs = []
        for index in range(opts.rounds):
            # Rotate the first measurement. Reverse each completed cycle
            # to expose drift rather than always putting one build last.
            first = index % len(revisions)
            order = revisions[first:] + revisions[:first]
            if (index // len(revisions)) % 2 and len(revisions) > 2:
                order[1:] = reversed(order[1:])
            for revision in order:
                print(f"Round {index + 1} of {opts.rounds} at {revision[:10]}", file=sys.stderr, flush=True)
                start = limits()
                output = subprocess.check_output([parent / revision], env=env)
                end = limits()
                report = dict(ok=True, benchmarks=[json.loads(line) for line in output.splitlines()])
                measured = verify(report, suite)
                if any(stats["samples"] != opts.samples for stats in measured.values()):
                    raise ValueError("incomplete sample count")
                delta = {key: end[key] - start[key] for key in sorted(end.keys() & start.keys())}
                runs.append(dict(round=index, revision=revision, cgroup=delta, report=report))

    cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
    print(json.dumps(dict(**identity, platform=platform.platform(), cpus=cpus, locks=locks,
                          samples=opts.samples, min_ms=opts.min_ms,
                          binaries={k: v["sha256"] for k, v in builds.items()},
                          revisions=revisions, rounds=opts.rounds, summary=summarize(revisions, runs, suite),
                          runs=runs), indent=2))


if __name__ == "__main__":
    main()
