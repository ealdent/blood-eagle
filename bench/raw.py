"""Restore pinned run files from blood-eagle-benchmarks to their ignored paths."""
import argparse
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORT = "bench/results/phoenix-2d9710d"
ARCHIVE = "https://github.com/ealdent/blood-eagle-benchmarks.git"
CACHE = ROOT / "build" / "benchmark-data.git"


def snapshot(revision, prefix):
    # Keep archive objects and shallow history out of the framework's Git database.
    subprocess.run(["git", "init", "--bare", "--quiet", CACHE], check=True)
    git = ["git", "--git-dir", CACHE]
    if subprocess.run([*git, "cat-file", "-e", revision]).returncode:
        subprocess.run([*git, "fetch", "--no-tags", "--depth=1", ARCHIVE, revision], check=True)
    return subprocess.check_output([*git, "archive", revision, "--", prefix])


def fetch(report_only):
    revision = (HERE / "raw-revision").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise SystemExit("Expected a full blood-eagle-benchmarks commit ID in bench/raw-revision")

    # Never extract symlinks, source files or paths outside the ignored data locations.
    prefix = REPORT if report_only else "bench"
    pending = {}
    with tarfile.open(fileobj=BytesIO(snapshot(revision, prefix))) as archive:
        for entry in archive:
            if entry.isdir():
                continue
            path = ROOT / entry.name
            if (not entry.isfile() or not path.is_relative_to(ROOT / prefix)
                    or path.resolve() != path or path.suffix not in (".json", ".jsonl", ".txt")):
                raise SystemExit(f"Unexpected archive entry: {entry.name}")
            pending[path] = archive.extractfile(entry).read()

    if not pending:
        raise SystemExit(f"No samples found under {prefix}")
    ignored = subprocess.run(["git", "check-ignore", "-z", "--stdin"], cwd=ROOT,
                             input=b"".join(bytes(p.relative_to(ROOT)) + b"\0" for p in pending),
                             stdout=subprocess.PIPE, check=False)
    if ignored.returncode or len(ignored.stdout.split(b"\0")) != len(pending) + 1:
        raise SystemExit("Refusing to restore data over tracked or non-ignored paths")
    for path, data in pending.items():
        if path.exists() and path.read_bytes() != data:
            raise SystemExit(f"Different local data at {path}. Move it aside and retry.")
    for path, data in pending.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(data)
    print(f"{len(pending)} run files ready under {prefix} from {revision[:12]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["fetch"])
    parser.add_argument("--report-only", action="store_true", help="restore only the Phoenix comparison")
    fetch(parser.parse_args().report_only)
