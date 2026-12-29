"""Measure one clean build and one edit-to-retest cycle at HEAD in a private checkout."""

import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[1]


def measure(source, env, *args):
    start = perf_counter_ns()
    result = subprocess.run(["blood", *args], env=env, cwd=source, stdout=subprocess.PIPE, text=True)
    elapsed = perf_counter_ns() - start
    if result.returncode:
        print(result.stdout, file=sys.stderr)
    result.check_returncode()
    return {"command": ["blood", *args], "elapsed_ns": elapsed, "summary": result.stdout.strip()}


def main():
    with tempfile.TemporaryDirectory(prefix="blood-feedback-") as temp:
        checkout = Path(temp).resolve() / "src"
        subprocess.run(["git", "clone", "--quiet", "--local", "--no-hardlinks", ROOT, checkout], check=True)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
        env = dict(os.environ, BLOOD_CACHE_DIR=str(checkout.parent / "cache"))
        env.pop("BLOOD_DB", None)
        # Reuse only the package downloads. Blood's object and workspace caches start empty.
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        old_cache = Path(os.environ.get("BLOOD_CACHE_DIR", cache / "blood"))
        env.setdefault("BLOOD_PKG_CACHE", str(old_cache / "v1" / "pkgs"))
        toolchain = measure(checkout, env, "--version")["summary"]
        measure(checkout, env, "pkg", "fetch")
        clean = measure(checkout, env, "build", "catalog.main", "-o", "./catalog")
        initial = measure(checkout, env, "test", "examples/catalog")

        # Make a real code change to the ID parser without altering its contract.
        path = Path("examples/catalog/reference.blood")
        before, after = "raw.is_empty()", "raw.len() == 0"
        source = (checkout / path).read_text()
        if source.count(before) != 1:
            raise SystemExit(f"Choose a new edit for the current parser in {path}")
        (checkout / path).write_text(source.replace(before, after))
        retest = measure(checkout, env, "test", "examples/catalog")
        print(json.dumps({
            "revision": revision,
            "platform": platform.platform(),
            "blood": toolchain,
            "clean_build": clean,
            "first_test": initial,
            "edit": {"file": str(path), "before": before, "after": after},
            "retest": retest,
        }, indent=2))


if __name__ == "__main__":
    main()
