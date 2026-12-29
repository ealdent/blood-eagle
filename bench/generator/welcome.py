"""Benchmark complete HTTP responses from a real standalone starter."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory

TEMPLATE = Path(__file__).with_suffix(".blood.in")


def fixture(app):
    # Register the generated site's actual providers, including a prepared
    # page set if the generator takes that argument. Timings start at b.step.
    site = (app / "app.blood").read_text()
    prepared = "Web(move pages: PublicPages)" in site
    if "views.welcome(" not in site:
        raise ValueError("the CLI must generate an illustrated home page")
    source = TEMPLATE.read_text()
    variants = "controller.Document.html(" in site
    if variants:
        source += "\n" + TEMPLATE.with_name("document.blood.in").read_text()
    pages = "let pages = public_pages() ?? return 0\n    " if prepared else ""
    provider = "Web(move pages)" if prepared else "Web"
    (app / "perf.blood").write_text(source.replace("@pages@", pages).replace("@web@", provider))
    return prepared, variants


def checked(report):
    expected = {"nordmark.bench_eagle_" + path for path in ("text", "home", "error")}
    if report.get("variants", False):
        expected.update("nordmark.bench_eagle_" + path for path in ("gzip", "head", "revalidate"))
    if report.get("ok") is not True or type(report.get("prepared")) is not bool:
        raise ValueError("missing benchmark or page policy")
    for row in report["benchmarks"]:
        expected.remove(row["name"])
        stats = row["stats"]
        if (not row["checksum"] or stats["total_iters"] <= 0 or not stats["samples"]
                or len(row["batch_ns"]) != stats["samples"] or min(row["batch_ns"]) <= 0):
            raise ValueError("an HTTP fixture did not complete")
        if stats["total_iters"] != stats["samples"] * stats["iters_per_sample"]:
            raise ValueError("inconsistent iteration count")
        if sum(row["batch_ns"]) != stats["total_ns"]:
            raise ValueError("elapsed time disagrees with samples")
        for key in ("allocs_per_iter", "heap_bytes_per_iter", "buffer_copies_per_iter"):
            if not math.isfinite(stats[key]) or stats[key] < 0:
                raise ValueError(f"invalid counter {key}")
    if expected:
        raise ValueError("missing fixture")
    return report


def run(cli, root, rev):
    options = ["--rev", rev] if rev else []
    subprocess.run([cli, "new", "nordmark", "--install", *options], cwd=root, check=True, stdout=subprocess.DEVNULL)
    app = root / "nordmark"
    prepared, variants = fixture(app)
    result = subprocess.check_output(
        ["blood", "bench", ".", "--frozen", "-k", "eagle_", "--min-ms", "300",
         "--samples", "15", "--warmup-ms", "100", "--json"], cwd=app,
    )
    report = json.loads(result)
    report.update(prepared=prepared, variants=variants, blood=subprocess.check_output(["blood", "--version"], text=True).strip(),
                  platform=platform.platform(), eagle_sha256=sha256(cli.read_bytes()).hexdigest(),
                  framework_revision=json.loads((app / "eagle.json").read_bytes())["revision"])
    return checked(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path, nargs="?")
    parser.add_argument("--rev", help="override the generated application's framework revision")
    parser.add_argument("--check", type=Path, nargs="+", help="validate saved reports offline")
    args = parser.parse_args()
    if args.check:
        for path in args.check:
            checked(json.loads(path.read_bytes()))
            print(path, "passed")
    elif args.eagle:
        with TemporaryDirectory() as scratch:
            print(json.dumps(run(args.eagle.resolve(), Path(scratch), args.rev), indent=2))
    else:
        parser.error("supply an eagle binary or use --check")
