"""Check or refresh the saved comparison with Python 3.10+. Never launch a benchmark.

Run from any working directory. Only the source inputs recorded in each sample
manifest are hashed. The original machines' binaries are not required.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "bench/compare"
DATA = ROOT / "bench/results/phoenix-2d9710d"
PG = DATA / "postgres"
STUDY = DATA / "contention"
MODES = ("pilot", "profile", "focus", "matrix", "web", "bookwide", "webcheck")
STUDIES = [STUDY / f"{mode}.jsonl" for mode in MODES]
SAMPLES = [DATA / "samples.jsonl", DATA / "workers.jsonl", DATA / "retention.jsonl",
           PG / "samples.jsonl", PG / "repeat.jsonl", PG / "traffic.jsonl", *STUDIES]


def require_samples():
    for path in (STUDY / "blocked.json", *SAMPLES):
        if not path.is_file():
            raise SystemExit(f"Missing {path.relative_to(ROOT)}. Run python3 bench/raw.py fetch --report-only")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sample_url(path):
    """Link published tables and report downloads to the same archived run."""
    revision = (ROOT / "bench/raw-revision").read_text().strip()
    require(re.fullmatch("[0-9a-f]{40}", revision), "Invalid benchmark data revision")
    kind = "tree" if path == STUDY else "blob"
    return f"https://github.com/ealdent/blood-eagle-benchmarks/{kind}/{revision}/{path.relative_to(ROOT)}"


def check_manifest(path, meta):
    cpus = [cpu for group in meta["cpus"].values() for cpu in group]
    require(cpus and len(cpus) == len(set(cpus)), f"{path.name}: overlapping CPU sets")
    inputs = set()
    for name, expected in meta["sha256"].items():
        if name.startswith("build/") or "/_build/" in name:
            continue
        require(name in ("package.lock", "workspace.blood") or name.startswith("bench/compare/"),
                f"unexpected source {name}")
        # The measured workspace predates the public repository's gallery package.
        source = (SUITE / "baseline/workspace.blood.txt" if name == "workspace.blood"
                  else ROOT / name).resolve()
        require(source.is_relative_to(ROOT), f"source outside checkout: {name}")
        content = source.read_bytes()
        if path == DATA / "workers.jsonl" and name == "bench/compare/eagle/main.blood":
            # Reproduce workers.sh's private source change without writing it.
            before = b"workers: 32, max_in_flight: 128"
            require(content.count(before) == 1, "cannot reconstruct the 64-worker variant")
            content = content.replace(before, b"workers: 64, max_in_flight: 128")
        require(sha256(content).hexdigest() == expected,
                f"{path.relative_to(DATA)}: source mismatch for {name}")
        inputs.add(name)
    require(inputs, f"{path.name}: no recorded sources")
    return inputs


def analyze(tool, *args, stdin=""):
    """Run a read-only analyzer and return its output without temporary files."""
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", SUITE / tool, *args],
                          cwd=ROOT, input=stdin, capture_output=True, encoding="utf-8")
    require(proc.returncode == 0, f"{tool} failed\n{proc.stderr}")
    return proc.stdout


def compare(output, generated):
    saved = output.read_text(encoding="utf-8")
    if generated != saved:
        line = next((i for i, (a, b) in enumerate(zip(saved.splitlines(True),
                                                     generated.splitlines(True)), 1) if a != b),
                    min(len(saved.splitlines()), len(generated.splitlines())) + 1)
        raise ValueError(f"{output.relative_to(DATA)} differs from regenerated data at line {line}")
    print(f"Verified {output.relative_to(DATA)}")


def check_retention(meta, rows):
    # This independent memory trace has no CPU samples or generated table.
    require(meta["matrix"] == [["echo", 16]] and meta["duration_ms"] == 20_000,
            "unexpected retention workload")
    require([(r["round"], r["server"]) for r in rows] ==
            [(1, "eagle"), (1, "phoenix"), (2, "phoenix"), (2, "eagle")],
            "incomplete or reordered retention trace")
    for r in rows:
        a = r["all"]
        n = a["count"]
        require(n > 0 and r["warm_count"] > 0 and r["sent"] == 65_645 * n
                and r["received"] > 65_536 * n, "incomplete retention echo")
        require(r["elapsed_ns"] >= 20_000_000_000 and
                0 < a["p50_ns"] <= a["p95_ns"] <= a["p99_ns"] <= a["max_ns"] <= r["elapsed_ns"],
                "invalid retention timing")
        times = [0, *(s["seconds"] for s in r["samples"]), r["elapsed_ns"] / 1e9]
        require(len(r["samples"]) == 19 and all(x < y for x, y in zip(times, times[1:])),
                "missing or unordered retention samples")
        snapshots = [r["base"], r["warm"], *r["samples"], r["end"], r["closed"]]
        require(all(min(s["threads"], s["rss_kib"], s["hwm_kib"]) > 0 for s in snapshots),
                "invalid retention memory snapshot")


def check_blocked():
    path = STUDY / "blocked.json"
    data = json.loads(path.read_bytes())
    order = ["eagle", "phoenix", "cap4"]
    expected = []
    for number, apps in enumerate((order, reversed(order)), 1):
        for app in apps:
            capped = app == "cap4"
            expected.append(dict(round=number, server=app, blocked=4 if capped else 8,
                                 read_before_release=capped, other_write_before_release=capped,
                                 versions={"42": 16, "1001": 1}))
    require(data["samples"] == expected, "blocked-row results do not match the functional check")
    return check_manifest(path, data)


def main(refresh=False):
    require_samples()
    sources = check_blocked()
    primary = sha256((PG / "samples.jsonl").read_bytes()).hexdigest()
    for path in SAMPLES:
        with path.open(encoding="utf-8") as stream:
            meta = json.loads(next(stream))
            sources.update(check_manifest(path, meta))
            if path in (PG / "repeat.jsonl", PG / "traffic.jsonl"):
                require(meta["primary_sha256"] == primary, f"{path.name}: wrong primary data")
            if path == DATA / "retention.jsonl":
                check_retention(meta, list(map(json.loads, stream)))
    print(f"Verified {len(sources)} source inputs, {len(SAMPLES)} manifests and the blocked-row check")

    # The original analyzers validate run order, workload counts, latency
    # distributions, protocol counters and SQL totals before writing stdout.
    summaries = {}
    for directory, analyzer in ((DATA, "summarize.py"), (PG, "postgres/results.py")):
        summaries[directory / "tables.md"] = analyze(analyzer, directory / "samples.jsonl")
        summaries[directory / "summary.csv"] = analyze(analyzer, directory / "samples.jsonl", "--csv")
    summaries[DATA / "workers.md"] = analyze("summarize.py", DATA / "workers.jsonl")
    summaries[PG / "repeat.md"] = analyze("postgres/results.py", PG / "repeat.jsonl")
    for name in ("repeat", "traffic"):
        summaries[PG / f"{name}.csv"] = analyze("postgres/results.py", PG / f"{name}.jsonl", "--csv")
    summaries[STUDY / "tables.md"] = analyze("postgres/contention/analyze.py", *STUDIES)
    summaries[STUDY / "summary.csv"] = analyze("postgres/contention/analyze.py", *STUDIES, "--csv")
    schedule = analyze("postgres/contention/scheduling.py", STUDY)
    summaries[STUDY / "scheduling.csv"] = schedule
    summaries[STUDY / "scheduling.svg"] = analyze("postgres/contention/plot.py", stdin=schedule)

    # Wait until all analyzers succeed before replacing any tracked files.
    for output, content in summaries.items():
        # Keep local analyzer output portable. Only published tables link to the archive.
        if output.suffix == ".md":
            content = re.sub(r"\]\(([\w.-]+\.jsonl?)\)",
                             lambda m: f"]({sample_url(output.parent / m[1])})", content)
        if refresh:
            output.write_text(content, encoding="utf-8")
            print(f"Generated {output.relative_to(DATA)}")
        else:
            compare(output, content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true",
                        help="write derived tables, CSVs and scheduling plot after validating the samples")
    args = parser.parse_args()
    try:
        main(args.refresh)
    except (KeyError, OSError, StopIteration, ValueError) as exc:
        sys.exit(f"Benchmark verification failed: {exc}")
