"""Run native allocation fixtures, or check saved Blood JSON reports."""

import argparse
import json
from math import isfinite
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]

# Checked with Blood 0.0.25 and the route_ filter. Allow capacity growth
# around the measured 32-byte owned capture and 704-byte encoded query.
# Borrowed matches and terminal forwarding must still use no heap.
ROUTING = {
    "dense_route_index": (0, 0),
    "sparse_route_index": (0, 0),
    "route_wildcard_host": (0, 0),
    "route_info_128": (0, 0),
    "route_info_capture_128": (0, 0),
    "route_resolve_128": (1, 48),
    "route_verified_path": (1, 96),
    "route_verified_url": (1, 96),
    "route_hosted_url": (1, 96),
    "route_forwarded_url": (2, 192),
    "route_prefix_bound": (1, 128),
    "route_prefix_plain": (2, 224),
    "route_form_query_reuse": (1, 192),
    "route_form_query_encode": (12, 832),
    "route_forward_terminal_64k": (0, 0),
    "route_forward_copy_64k": (2, 96 * 1024),
    "route_compile": (48, 6 * 1024),
}


# Vitals starts and finishes an event after the label registry warms.
COMPLETIONS = {
    "complete_active_128": (0, 0),
    "complete_aggregate": (0, 0),
    "complete_cause_128": (0, 0),
    "complete_ignore_128": (0, 0),
    "complete_label_1": (0, 0),
    "complete_label_128": (0, 0),
    "complete_label_full": (0, 0),
    "complete_watch_128": (0, 0),
}


TELEMETRY = {
    "telemetry_parameters": (3, 168),
    "telemetry_cycle": (0, 0),
    "telemetry_expiry": (0, 0),
    "telemetry_refusal": (0, 0),
    "telemetry_failure": (0, 0),
    "telemetry_queue": (2, 50_448),
}


OBSERVATION = {
    **COMPLETIONS,
    # The two Vitals paths include reconstructing one received request.
    "collect_admission": (1, 72),
    "collect_occupancy": (1, 72),
    "expiry_default": (0, 0),
    "expiry_custom": (1, 64),
    **TELEMETRY,
}


# Matched application dispatch includes the request ID. The large cases
# reserve one 64 KiB array. Existing metadata may grow the header string.
REPLIES = {
    "ready_small": (0, 0),
    "ready_large": (1, 65_544),
    "ready_headers": (2, 65_608),
}


# One owned POST buffer per offer. A warmed payload ledger should add
# neither allocations nor copies, even on rollback after a slot refusal.
PAYLOADS = {
    "payload_empty": (1, 72),
    "payload_empty_capped": (1, 72),
    "payload_full": (1, 4162),
    "payload_full_capped": (1, 4162),
    "payload_busy": (1, 4162),
    "payload_rollback": (1, 4162),
    "payload_reject": (1, 4162),
}


NO_BUFFER_COPIES = REPLIES.keys() | COMPLETIONS.keys() | PAYLOADS.keys() | TELEMETRY.keys()


# Integer jobs reuse queue capacity after warmup. Larger limits allow modest
# changes to collection growth without paying for another whole page copy.
COSTS = {
    **OBSERVATION,
    **REPLIES,
    **PAYLOADS,
    "asset_encoding_gzip": (0, 0),
    "asset_encoding_variants": (0, 0),
    **ROUTING,
    "flow": (0, 0),
    "context_pipeline": (0, 0),
    "context_guarded": (0, 0),
    "linked_worker": (0, 0),
    "linked_watch": (1, 256),
    "controller_negotiate": (0, 0),
    "controller_media": (0, 0),
    "controller_form_group": (12, 2048),
    "controller_form_single": (1, 448),
    "controller_query_format": (1, 128),
    "controller_query_once": (2, 544),
    "controller_query_twice": (3, 672),
    "views_nested": (48, 18 * 1024),
    "views_nested_read": (48, 18 * 1024),
    "pulse_jobs_cycle_1": (0, 0),
    "pulse_jobs_cycle_4096": (0, 0),
    "pulse_jobs_cancel": (0, 0),
    "pulse_jobs_reuse": (0, 0),
    "pulse_jobs_replace": (0, 0),
    "pulse_jobs_prepare": (0, 0),
    "pulse_async_stale_1024": (0, 0),
    "pulse_async_stage_append_1024": (16, 96 * 1024),
    "pulse_async_stage_append_64": (16, 9 * 1024),
    "source_plain": (18, 1536),
    "source_idle": (18, 1536),
    "source_follow": (20, 4096),
    "source_suppress": (3, 512),
}


ARTWORK = {
    "art_dashboard": (22, 96 * 1024),
    "art_error": (26, 80 * 1024),
    "art_not_found": (26, 80 * 1024),
    "art_welcome": (40, 100 * 1024),
    "art_welcome_copy": (1, 33 * 1024),
}


def check_costs(counters, budgets, prefix="layers.bench_"):
    for name, (calls, size) in budgets.items():
        allocs, heap = counters[prefix + name]
        if allocs > calls or heap > size:
            raise ValueError(f"{name} used {allocs:g} allocations and {heap:g} bytes, budget {calls} and {size}")
        print(f"{name} used {allocs:g} allocations and {heap:g} bytes", flush=True)


def measure(package, path):
    if package == "bench/layers":
        from layer_runs import measure as measure_layers
        path.write_text(json.dumps(measure_layers(3, 1, 1)))
        return
    cmd = ["blood", "bench", package, "--frozen", "--samples", "3",
           "--warmup-ms", "1", "--min-ms", "1", "--json"]
    print(" ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE)
    if result.returncode:
        sys.stderr.buffer.write(result.stdout)
        raise SystemExit(result.returncode)
    path.write_bytes(result.stdout)


def counts(path, prefix):
    data = json.loads(path.read_text())
    if data["ok"] is not True or not data["benchmarks"]:
        raise ValueError(f"missing or unsuccessful benchmark run in {path}")
    observed = {}
    for row in data["benchmarks"]:
        name = row["name"].replace("layers.bench_live_", "layers.bench_pulse_", 1)
        if not name.startswith(prefix) or name in observed:
            raise ValueError(f"unexpected or duplicate fixture {name}")
        stats = row["stats"]
        if stats["total_iters"] < 1 or stats["samples"] < 1 or not row["checksum"]:
            raise ValueError(f"incomplete fixture {name}")
        size = stats["allocs_per_iter"], stats["heap_bytes_per_iter"]
        if not all(isfinite(x) and x >= 0 for x in size):
            raise ValueError(f"invalid allocation counters for {name}")
        if name in ("layers.bench_route_forward_terminal_64k", "layers.bench_route_forward_copy_64k") or (
            name.startswith("layers.bench_") and name.removeprefix("layers.bench_") in NO_BUFFER_COPIES
        ):
            copies = stats["buffer_copies_per_iter"]
            limit = 1 if name.endswith("_copy_64k") else 0
            if not isfinite(copies) or not 0 <= copies <= limit:
                raise ValueError(f"{name} used {copies:g} buffer copies, budget {limit}")
        observed[name] = size
    print(f"Checked {len(observed)} fixtures in {path.name}", flush=True)
    return observed


def check_artwork(path):
    prefix = "rendering.bench_"
    check_costs(counts(path, prefix), ARTWORK, prefix)


def check(layers, board, languages=None, subjects=None):
    counters = counts(layers, "layers.bench_")
    counts(board, "phxboard.bench_")
    check_costs(counters, COSTS)

    if languages:
        localized = counts(languages, "languages.bench_")
        for name in ("language_selection", "translate_10", "translate_1000", "translate_plural"):
            if localized["languages.bench_" + name] != (0, 0):
                raise ValueError(f"{name} allocated heap space on the short translation path")
        print("Language selection and short translations used no heap", flush=True)

    for script, reports in (
        ("chat/allocations", [layers]),
        ("chat/allocations", ["--admission", layers]),
        ("chat/allocations", ["--binary", layers]),
        ("cluster/presence_allocations", [layers]),
        ("cluster/presence_allocations", ["--replica", layers]),
        ("cluster/presence_allocations", ["--projection", layers]),
        ("cluster/broker_allocations", [layers]),
        ("pulse/allocations", [layers, board]),
    ):
        subprocess.run([sys.executable, ROOT / "tests" / f"{script}.py", *reports], check=True)
    if subjects:
        subprocess.run([sys.executable, ROOT / "tests/cluster/presence_allocations.py",
                        "--subjects", subjects], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, metavar="LAYERS",
                        help="check a saved route_ benchmark report in isolation")
    parser.add_argument("--check", nargs=2, type=Path, metavar=("LAYERS", "BOARD"),
                        help="read existing reports without invoking Blood")
    parser.add_argument("--languages", type=Path, help="include a translation report with --check")
    parser.add_argument("--subjects", type=Path, help="include a large-room Presence report with --check")
    parser.add_argument("--artwork", type=Path, help="check a rendering report independently or with --check")
    args = parser.parse_args()
    if args.routes:
        if any(value for name, value in vars(args).items() if name != "routes"):
            parser.error("--routes expects only a routing report")
        check_costs(counts(args.routes, "layers.bench_"), ROUTING)
        return
    if args.artwork:
        check_artwork(args.artwork)
    if args.check:
        check(*args.check, args.languages, args.subjects)
        return
    if args.languages or args.subjects:
        parser.error("--languages and --subjects require --check")
    if args.artwork:
        return
    with TemporaryDirectory() as root:
        layers, board = Path(root) / "layers.json", Path(root) / "board.json"
        measure("bench/layers", layers)
        measure("examples/pulse/phoenix", board)
        languages = Path(root) / "languages.json"
        measure("examples/languages", languages)
        subjects = Path(root) / "subjects.json"
        measure("examples/cluster_chat", subjects)
        artwork = Path(root) / "rendering.json"
        measure("bench/rendering", artwork)
        check_artwork(artwork)
        check(layers, board, languages, subjects)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Allocation checks failed: {error}") from error
