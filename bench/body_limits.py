"""Compare two compiled multiplex applications at the same body limits."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TEST = ROOT / "tests/http2/body_cost.mjs"


def limits():
    try:
        fields = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
        return {key: int(fields[key]) for key in ("nr_periods", "nr_throttled", "throttled_usec")}
    except (OSError, ValueError, KeyError):
        return {}


def sample(binary, baseline, n, listener_cpu, both_early=False, pending=False):
    command = ["node", str(TEST), str(binary), str(n)]
    if baseline:
        command.append("--baseline")
    if both_early:
        command.append("--both-early")
    if pending:
        command.append("--pending")
    env = os.environ.copy()
    env.pop("EAGLE_LISTENER_CPU", None)
    if listener_cpu is not None:
        env["EAGLE_LISTENER_CPU"] = str(listener_cpu)
    run = json.loads(subprocess.check_output(command, timeout=115, env=env))
    assert sha256(binary.read_bytes()).hexdigest() == run["sha256"]
    assert run["samples"] == n and run["limit"] == 131072 and run["baseline"] is baseline
    assert run["continued"] is (baseline and not both_early and not pending)
    assert run["pending_bytes"] == (1048576 if pending and not baseline else 0)
    return run


def verified(run):
    n = run["samples"]
    limit = run["limit"]
    rows = {}
    # Previously every baseline accepted the excess body before refusing it.
    continued = run.get("continued", run["baseline"])
    sizes = {"refused": (limit + 1 if continued else 0, n),
             "small": (1024, 10 * n), "full": (limit, n), "health": (0, 20 * n)}
    for row in run["rows"]:
        key = row["adapter"], row["protocol"], row["operation"]
        assert key not in rows
        rows[key] = row
        size, count = sizes[key[2]]
        assert row["count"] == count and row["bytes"] == count * size
        assert 0 < row["p50_ms"] <= row["p95_ms"] <= row["max_ms"] <= row["elapsed_ms"]
    assert set(rows) == {(adapter, protocol, operation)
                         for adapter in ["channels", "negotiate"]
                         for protocol in ["h2", "http/1.1"]
                         for operation in (sizes if protocol == "h2" else ["refused"])}
    return rows


def summary(runs):
    results = []
    for baseline in [True, False]:
        group = [run for run in runs if run["baseline"] is baseline]
        assert len({(run["sha256"], run["node"], run["samples"]) for run in group}) == 1
        assert len({run.get("pending_bytes", 0) for run in group}) == 1
        batches = [verified(run) for run in group]
        for key in sorted(batches[0]):
            rows = [records[key] for records in batches]
            counts = sum(row["count"] for row in rows)
            sent = sum(row["bytes"] for row in rows)
            times = [row["listener_us"] for row in rows]
            results.append(dict(baseline=baseline, adapter=key[0], protocol=key[1], operation=key[2],
                                count=counts, sent=sent,
                                median_ms=median(row["p50_ms"] for row in rows),
                                p95_ms=median(row["p95_ms"] for row in rows),
                                listener_us=None if None in times else median(times)))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--samples", type=int, default=24)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--listener-cpu", type=int, help="Pin server threads with Linux taskset")
    parser.add_argument("--both-early", action="store_true",
                        help="Require both servers to refuse oversized bodies before Continue")
    parser.add_argument("--pending", action="store_true",
                        help="Enable the 1 MiB listener limit for the second run of the same binary")
    args = parser.parse_args()
    if args.pending and args.before.resolve() != args.after.resolve():
        parser.error("Pass the same binary twice for --pending")
    if args.listener_cpu is not None and args.listener_cpu < 0:
        parser.error("listener CPU must be nonnegative")
    if not (1 <= args.samples <= 60 and 1 <= args.rounds <= 30):
        parser.error("Use 1..60 samples and 1..30 rounds")
    before = limits()
    runs = []
    for index in range(args.rounds):
        order = [(args.before, True), (args.after, False)]
        if index % 2:
            order.reverse()
        for binary, baseline in order:
            result = sample(binary.resolve(), baseline, args.samples, args.listener_cpu,
                            args.both_early, args.pending)
            verified(result)
            runs.append(dict(round=index, **result))
    if args.pending:
        assert len({run["sha256"] for run in runs}) == 1
    after = limits()
    throttle = {key: after[key] - before[key] for key in before.keys() & after.keys()}
    affinity = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
    print(json.dumps(dict(platform=platform.platform(), rounds=args.rounds, client_cpus=affinity,
                          listener_cpu=args.listener_cpu, cgroup=throttle,
                          summary=summary(runs), runs=runs), indent=2))
