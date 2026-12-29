"""Compare ordered generator invocations with one batch on fresh directories."""

import argparse
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns


def commands(count):
    out = [["new", "catalog", "--split", "--typed", "--binary-id"]]
    for i in range(count):
        args = ["gen.resource", "Shelf", f"Series{i}", f"series_{i}",
                "title", "code:unique", "state:enum:pending:ready"]
        if i:
            args.append(f"parent_id:references:series_{i - 1}")
        out.append(args)
    return out


def run(cli, cwd, args):
    subprocess.run([cli, *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL, timeout=120)


def measure(folder, cli, rows, mode):
    root = folder / mode
    root.mkdir()
    app = root / "catalog"
    (root / "jobs.json").write_text(json.dumps(rows))
    start = perf_counter_ns()
    if mode == "batch":
        run(cli, root, ["batch", "jobs.json"])
    else:
        run(cli, root, rows[0])
        for row in rows[1:]:
            run(cli, app, row)
    elapsed_ns = perf_counter_ns() - start
    files = {file.relative_to(app): file.read_bytes() for file in app.rglob("*") if file.is_file()}
    return elapsed_ns, files


def compare(root, cli, rows, modes):
    observed = None
    samples = {}
    for mode in modes:
        duration_ns, files = measure(root, cli, rows, mode)
        if observed is not None:
            assert files == observed
        observed = files
        samples[mode] = duration_ns / 1e6
    return samples, len(observed), sum(map(len, observed.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path)
    parser.add_argument("--resources", type=int, default=16)
    parser.add_argument("--rounds", type=int, default=8)
    opts = parser.parse_args()
    if not 1 <= opts.resources <= 128 or opts.rounds < 1:
        parser.error("expected 1..128 resources and at least one measured round")
    rows = commands(opts.resources)
    modes = ["individual", "batch"]
    cli = opts.cli.resolve()
    samples = []
    for i in range(opts.rounds + 1):
        with TemporaryDirectory() as scratch:
            times, files, size = compare(Path(scratch), cli, rows, modes if i % 2 else modes[::-1])
        if i > 0:
            samples.append(times)
    print(json.dumps({
        "platform": platform.system(),
        "machine": platform.machine(),
        "cli": cli.name,
        "resources": opts.resources,
        "layout": "split, typed, UUIDv7",
        "files": files,
        "bytes": size,
        "excluded": "one warmup pair, input construction, output comparison, deletion, builds",
        "samples_ms": samples,
        "median_ms": {m: median(row[m] for row in samples) for m in modes},
    }, indent=2))


if __name__ == "__main__":
    main()
