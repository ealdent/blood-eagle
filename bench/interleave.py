"""Compare concurrent HTTP/2 input scheduling under the same health workload."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess

from body_limits import ROOT, limits

TEST = ROOT / "tests/http2/interleave.mjs"


def sample(binary, batches, listener_cpu, pending=False):
    env = os.environ.copy()
    env.pop("EAGLE_LISTENER_CPU", None)
    if listener_cpu is not None:
        env["EAGLE_LISTENER_CPU"] = str(listener_cpu)
    command = ["node", TEST, binary.resolve(), str(batches)]
    if pending:
        command.append("--pending")
    run = json.loads(subprocess.check_output(command, cwd=ROOT, env=env, timeout=140))
    assert run["pending_bytes"] == (2097152 if pending else 0)
    assert run["sha256"] == sha256(binary.read_bytes()).hexdigest()
    assert run["samples"] == batches
    return run


def verified(run):
    batches = run["samples"]
    assert run["steps"] == 64 and run["block"] == 1024 and 1 <= batches <= 30
    assert len(run["rows"]) == 6
    assert {(r["adapter"], r["streams"]) for r in run["rows"]} == {
        (mode, streams) for mode in ("h2c", "channels", "negotiate") for streams in (1, 32)}
    for row in run["rows"]:
        assert row["checks"] == 64 * batches
        assert row["echoes"] == row["streams"] * batches
        assert row["writes"] == row["streams"] * row["checks"]
        assert row["bytes"] == row["writes"] * 1024
        assert 0 < row["p50_ms"] <= row["p95_ms"] <= row["max_ms"] <= row["elapsed_ms"]
        assert row["listener_ns"] > 0
        assert row["listener_us"] == row["listener_ns"] / (1000 * row["writes"])


def summary(runs):
    assert runs and len(runs) % 2 == 0
    assert len({(r["node"], r["samples"]) for r in runs}) == 1
    pending = any(r.get("pending_bytes", 0) for r in runs)
    if pending:
        assert len({r["sha256"] for r in runs}) == 1
    for index, run in enumerate(runs):
        assert run.get("pending_bytes", 0) == (2097152 if pending and not run["baseline"] else 0)
        assert run["round"] == index // 2 and run["baseline"] is (index % 4 in (0, 3))
        verified(run)
    return [dict(baseline=baseline, **row) for baseline in (True, False)
            for row in summarize_build([r for r in runs if r["baseline"] == baseline])]


def summarize_build(group):
    """Aggregate one executable after validating the experiment order."""
    rows = []
    assert len({r["sha256"] for r in group}) == 1
    for adapter in ("h2c", "negotiate", "channels"):
        for streams in (1, 32):
            series = [row for run in group for row in run["rows"]
                      if row["adapter"] == adapter and row["streams"] == streams]
            totals = {k: sum(r[k] for r in series) for k in ("writes", "bytes", "echoes", "checks")}
            times = {k: median(r[k] for r in series) for k in ("listener_us", "p50_ms", "p95_ms")}
            rates = [1000 * r["writes"] / r["elapsed_ms"] for r in series]
            rows.append(dict(adapter=adapter, streams=streams,
                             writes_per_s=median(rates), **totals, **times))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--rounds", type=int, choices=range(1, 31), default=6)
    parser.add_argument("--batches", type=int, choices=range(1, 31), default=4)
    parser.add_argument("--listener-cpu", type=int)
    parser.add_argument("--pending", action="store_true",
                        help="Set the listener limit to 32 × 64 KiB in the candidate run of each pair")
    args = parser.parse_args()
    if args.pending and args.before.resolve() != args.after.resolve():
        parser.error("Pass the same binary twice for --pending")
    if args.listener_cpu is not None and args.listener_cpu < 0:
        parser.error("listener CPU must be nonnegative")
    if not Path("/proc/self/schedstat").is_file():
        parser.error("listener runtime requires Linux /proc/<pid>/schedstat")
    affinity = sorted(os.sched_getaffinity(0))
    before = limits()
    runs = []
    for index in range(args.rounds):
        order = [(args.before, True), (args.after, False)]
        if index % 2:
            order.reverse()
        for binary, baseline in order:
            result = sample(binary, args.batches, args.listener_cpu, args.pending and not baseline)
            runs.append(dict(round=index, baseline=baseline, **result))
    after = limits()
    delta = {k: after[k] - before[k] for k in before.keys() & after.keys()}
    print(json.dumps(dict(platform=platform.platform(), rounds=args.rounds, client_cpus=affinity,
                          listener_cpu=args.listener_cpu, threads=os.environ.get("BLOOD_THREADS"),
                          cgroup=delta, summary=summary(runs), runs=runs), indent=2))
