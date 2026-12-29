"""Run the same HTTP upload client against a change and its first parent."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bench/body_limits.py"
MARKER = "Benchmark-HTTP2:"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def revisions(changes):
    if not changes:
        message = git("log", "-1", "--format=%B")
        changes = [word for line in message.splitlines() if line.startswith(MARKER)
                   for word in line[len(MARKER):].split()]
    if not 1 <= len(changes) <= 2 or len(changes) != len(set(changes)):
        raise SystemExit("Give one or two distinct commits to measure")
    pairs = []
    for change in changes:
        if not re.fullmatch("[0-9a-f]{40}", change):
            raise SystemExit("A comparison needs full commit IDs")
        git("merge-base", "--is-ancestor", change, "HEAD")
        parent = git("rev-parse", "--verify", change + "^1")
        pairs.append((parent, change))
    return pairs


def build(directory, revision):
    tree = directory / revision
    tree.mkdir()
    archive = directory / "source.tar"
    subprocess.run(["git", "archive", "--format=tar", "-o", archive, revision], cwd=ROOT, check=True)
    subprocess.run(["tar", "-xf", archive, "-C", tree], check=True)
    lock = (tree / "package.lock").read_bytes()
    binary = directory / (revision + ".bin")
    for command in (["blood", "pkg", "fetch"],
                    ["blood", "build", "multiplex.main", "--release", "--frozen", "-o", binary]):
        subprocess.run(command, stdout=sys.stderr, cwd=tree, check=True)
    assert lock == (tree / "package.lock").read_bytes(), "dependency resolution changed the build"
    return binary


def compare(parent, change):
    with TemporaryDirectory() as root:
        before, after = (build(Path(root), rev) for rev in (parent, change))
        command = [sys.executable, DRIVER, before, after, "--both-early"]
        cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
        if len(cpus) >= 2:
            command = ["taskset", "-c", str(cpus[0]), *command, "--listener-cpu", str(cpus[-1])]
        env = dict(os.environ, BLOOD_THREADS="2")
        report = json.loads(subprocess.check_output(command, cwd=ROOT, env=env))
        report.update(before=parent, after=change, threads=2)
        assert sum(row["count"] for row in report["summary"]) == 19008
        assert all(row["sent"] == 0 for row in report["summary"] if row["operation"] == "refused")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("changes", nargs="*", help="Full commit IDs, default to the Benchmark-HTTP2 trailer")
    parser.add_argument("--split", action="store_true", help="Write individual runs on separate lines for CI logs")
    args = parser.parse_args()
    for pair in revisions(args.changes):
        report = compare(*pair)
        runs = report.pop("runs") if args.split else []
        print(json.dumps(report, separators=(",", ":")), flush=True)
        for sample in runs:
            print(json.dumps(dict(after=pair[1], run=sample), separators=(",", ":")), flush=True)
