"""Compare two Blood releases on one unchanged source tree using isolated caches."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
from resource import getrusage, RUSAGE_CHILDREN
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def pin(ref):
    revision = git("rev-parse", "--verify", f"{ref}^{{commit}}")
    workspace = git("show", f"{revision}:workspace.blood")
    lock = git("show", f"{revision}:package.lock")
    version, = re.findall(r'toolchain: "([0-9.]+)"', workspace)
    return revision, version, workspace, lock


def normalize(workspace, lock):
    # A comparison with different dependencies needs its own methodology.
    # Keep all grants, members, package names and content hashes intact.
    return (re.sub(r'toolchain: "[0-9.]+"', "", workspace),
            re.sub(r'(commit: "[0-9a-f]{40}"|ref: "refs/tags/v[0-9.]+")', "", lock))


def cpu():
    usage = getrusage(RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1e9)


def one(base, revision, compiler, spec, build):
    pin_revision, version, workspace, lock = spec
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    old_cache = Path(os.environ.get("BLOOD_CACHE_DIR", cache / "blood"))
    env = dict(os.environ, BLOOD_CACHE_DIR=str(base / "cache"), BLOOD_TOOLCHAIN="local")
    env.setdefault("BLOOD_PKG_CACHE", str(old_cache / "v1" / "pkgs"))
    env.pop("BLOOD_DB", None)
    source = base / "src"
    subprocess.run(["git", "clone", "--quiet", "--local", "--no-hardlinks", "--no-checkout", ROOT, source],
                   check=True)
    subprocess.run(["git", "checkout", "--quiet", "--detach", revision], cwd=source, check=True)
    (source / "workspace.blood").write_text(workspace + "\n")
    (source / "package.lock").write_text(lock + "\n")

    def run(*args):
        return subprocess.check_output([compiler, *args], cwd=source, env=env, text=True).strip()

    def timed(*args):
        start_cpu, start = cpu(), perf_counter_ns()
        output = run(*args)
        elapsed, used = perf_counter_ns() - start, cpu() - start_cpu
        return {"wall_ns": elapsed, "cpu_ns": used, "output": output}

    actual = run("--version")
    if actual.split()[:2] != ["blood", version]:
        raise ValueError(f"{compiler} returned {actual}, expected blood {version}")
    run("pkg", "fetch")
    if (source / "package.lock").read_text() != lock + "\n":
        raise ValueError("package resolution changed the supplied lock")
    run("pkg", "fetch", "--frozen")
    row = {"pin": pin_revision, "compiler": actual, "compiler_sha256": sha256(compiler.read_bytes()).hexdigest()}
    if build:
        row["build"] = timed("build", "catalog.main", "--frozen", "-o", "catalog")
        binary = source / "catalog"
        row["catalog_sha256"] = sha256(binary.read_bytes()).hexdigest()
        shutil.copy2(binary, build)
    else:
        row["cold"] = timed("check", "--frozen")
        row["warm"] = timed("check", "--frozen")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", help="earlier Git revision supplying just the workspace and lock")
    parser.add_argument("previous_blood", type=Path, help="previous blood binary")
    parser.add_argument("--blood", type=Path, default=shutil.which("blood"))
    parser.add_argument("--revision", default="HEAD", help="one source revision for both releases")
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--rounds", type=int, default=3)
    task.add_argument("--build", type=Path, help="instead build both release servers in a new output directory")
    args = parser.parse_args()
    if args.rounds < 1 or not args.blood:
        parser.error("set positive rounds and select a Blood compiler")
    current = pin(args.revision)
    previous = pin(args.previous)
    if normalize(*previous[2:]) != normalize(*current[2:]):
        parser.error("members, grants or dependency contents differ across releases")
    if args.build:
        args.build.mkdir(parents=True)
    entries = [
        ("baseline", args.previous_blood.resolve(), previous),
        ("candidate", args.blood.resolve(), current),
    ]
    rows = []
    rounds = 1 if args.build else args.rounds
    for i in range(1, rounds + 1):
        for name, compiler, spec in entries:
            print(f"Round {i} with Blood {spec[1]}", file=sys.stderr, flush=True)
            with TemporaryDirectory(prefix="eagle-compiler-") as base:
                target = args.build / name if args.build else None
                row = one(Path(base).resolve(), current[0], compiler, spec, target)
                rows.append({"round": i, "role": name, **row})
        entries.reverse()
    print(json.dumps({"revision": current[0], "platform": platform.platform(),
                      "threads": os.getenv("BLOOD_THREADS", "default"), "samples": rows}, indent=2))


if __name__ == "__main__":
    main()
