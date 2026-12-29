"""Run the interleaved HTTP/2 listener workload in balanced build order."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys

from body_limits import limits
from interleave import TEST, sample, summarize_build, verified


def orders(builds):
    """Each build sees every position and every immediate predecessor equally often."""
    n = len(builds)
    if n < 2 or n > 10 or len(set(builds)) != n:
        raise ValueError("provide 2..10 distinct builds")
    base = [0] + [(i + 1) // 2 if i % 2 else n - i // 2 for i in range(1, n)]
    forward = [[builds[(offset + i) % n] for i in base] for offset in range(n)]
    return forward + ([order[::-1] for order in forward] if n % 2 else [])


def summary(data):
    builds = data["build_order"]
    runs = data["runs"]
    assert set(builds) == set(data["binaries"])
    assert 1 <= data["cycles"] <= 10
    plan = orders(builds) * data["cycles"]
    assert len(runs) == len(plan) * len(builds)
    assert len({(r["node"], r["samples"]) for r in runs}) == 1
    adjacent = Counter((a, b) for order in plan for a, b in zip(order, order[1:]))
    assert len(adjacent) == len(builds) * (len(builds) - 1)
    assert len(set(adjacent.values())) == 1
    groups = {build: [] for build in builds}
    for index, result in enumerate(runs):
        turn, position = divmod(index, len(builds))
        name = plan[turn][position]
        assert (result["round"], result["build"]) == (turn, name)
        assert result["sha256"] == data["binaries"][name]
        assert result["samples"] == data["batches"]
        verified(result)
        groups[name].append(result)
    return [dict(build=name, **row) for name, group in groups.items() for row in summarize_build(group)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", metavar="NAME=PATH", nargs="+")
    parser.add_argument("--cycles", type=int, choices=range(1, 11), default=1)
    parser.add_argument("--batches", type=int, choices=range(1, 31), default=9)
    parser.add_argument("--listener-cpu", type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O to keep fixture validation enabled")
    if args.listener_cpu is not None and args.listener_cpu < 0:
        parser.error("listener CPU must be nonnegative")
    files = {}
    for pair in args.binaries:
        name, _, filename = pair.partition("=")
        if not name or name in files or not Path(filename).is_file():
            parser.error("use distinct NAME=PATH pairs for existing executables")
        files[name] = Path(filename)
    try:
        plan = orders(list(files)) * args.cycles
    except ValueError as exc:
        parser.error(str(exc))
    data = dict(build_order=list(files),
                binaries={k: sha256(p.read_bytes()).hexdigest() for k, p in files.items()},
                client_sha256=sha256(TEST.read_bytes()).hexdigest(), cycles=args.cycles,
                batches=args.batches, listener_cpu=args.listener_cpu, platform=platform.platform(),
                client_cpus=sorted(os.sched_getaffinity(0)), threads=os.environ.get("BLOOD_THREADS"))
    runs = []
    for index, order in enumerate(plan):
        print(f"Round {index + 1} of {len(plan)}", *(s[:8] for s in order), file=sys.stderr)
        for name in order:
            before = limits()
            result = sample(files[name], args.batches, args.listener_cpu)
            after = limits()
            delta = {k: after[k] - before[k] for k in sorted(before.keys() & after.keys())}
            runs.append(dict(round=index, build=name, cgroup=delta, **result))
    data["runs"] = runs
    data["summary"] = summary(data)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
