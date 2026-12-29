"""Alternate chapter fixture processes. See bench/results/149d704 for the build commands."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import statistics
import subprocess


def load_counters():
    cpus = {f"cpu{n}" for n in os.sched_getaffinity(0)}
    data = {}
    try:
        rows = (line.split() for line in Path("/proc/stat").read_text().splitlines())
        clocks = [list(map(int, row[1:9])) for row in rows if row[0] in cpus]
        data["cpu_ticks"] = sum(sum(row) for row in clocks)
        data["stolen_ticks"] = sum(row[7] for row in clocks)
    except OSError:
        pass
    try:
        stats = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
        if "nr_throttled" in stats:
            data["nr_throttled"] = int(stats["nr_throttled"])
    except OSError:
        pass
    return data


def usage():
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    return child.ru_utime + child.ru_stime


def batch_size(case):
    return 128 if case == "addressed" else 1024


def frame_bytes(case):
    if case != "addressed":
        return 64 * len('[null,null,"room:books","message",{}]')
    message = {"body": "Please put this title back on the reading list", "tags": ["book", "review"],
               "status": {"read": True, "page": 42}}
    frames = [["1", None, "room:books", "addressed",
               {"reader": f"long-public-reader-identifier-{i}", "message": message}] for i in range(64)]
    return sum(len(json.dumps(frame, separators=(",", ":"))) for frame in frames)


def run(binary, case):
    start = usage()
    data = subprocess.check_output([binary], env={**os.environ, "CHAPTER_READERS": case}, timeout=30)
    cpu_ns = round((usage() - start) * 1e9)
    row = json.loads(data)
    stats = row["stats"]
    count = stats["total_iters"] + 4 * stats["iters_per_sample"]
    assert row["name"] == case and stats["samples"] == 20 and stats["iters_per_sample"] == batch_size(case)
    assert stats["total_ns"] == sum(row["batch_ns"]) and count == 24 * batch_size(case)
    assert cpu_ns > 0 and row["checksum"] > 0
    return {
        "cpu_ns": cpu_ns, "iterations_with_warmup": count, "checksum": row["checksum"],
        "batch_ns": row["batch_ns"], "allocs": stats["allocs_per_iter"],
        "bytes": stats["heap_bytes_per_iter"], "copies": stats["buffer_copies_per_iter"],
    }


def rate(row, clock):
    if clock == "process":
        return row["cpu_ns"] / row["iterations_with_warmup"] / 1000
    return statistics.median(row["batch_ns"]) / (row["iterations_with_warmup"] // 24) / 1000


def summarize(rows):
    out = {}
    for clock in ("process", "wall"):
        left = [rate(row["before"], clock) for row in rows]
        right = [rate(row["after"], clock) for row in rows]
        delta = [b - a for a, b in zip(left, right)]
        out[clock + "_us"] = {
            "before": statistics.median(left), "after": statistics.median(right),
            "paired_delta": statistics.median(delta), "paired_range": [min(delta), max(delta)],
        }
    return out


def check(report):
    pairs = report["pairs"]
    assert set(pairs) in ({"plain", "intercepted"}, {"addressed"})
    count = len(next(iter(pairs.values())))
    assert count > 0 and count % 2 == 0 and all(len(rows) == count for rows in pairs.values())
    for case, rows in pairs.items():
        assert report["summary"][case] == summarize(rows)
        for index, pair in enumerate(rows):
            assert pair["order"] == (["after", "before"] if index % 2 else ["before", "after"])
            for version in pair["order"]:
                row = pair[version]
                assert row["iterations_with_warmup"] == 24 * batch_size(case)
                assert row["checksum"] == frame_bytes(case) * row["iterations_with_warmup"]
                assert row["cpu_ns"] > 0 and len(row["batch_ns"]) == 20 and min(row["batch_ns"]) > 0
            for key in ("allocs", "bytes", "copies"):
                assert 0 <= pair["after"][key] <= pair["before"][key]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, nargs="?")
    parser.add_argument("after", type=Path, nargs="?")
    parser.add_argument("--check", type=Path)
    parser.add_argument("--pairs", type=int, default=8)
    parser.add_argument("--addressed", action="store_true", help="compare private replacements for long names")
    args = parser.parse_args()
    if args.check:
        report = json.loads(args.check.read_text())
        check(report)
        print(json.dumps(report["summary"], indent=2))
        return
    if not args.before or not args.after:
        parser.error("supply both builds, or --check FILE")
    if args.pairs <= 0 or args.pairs % 2:
        parser.error("--pairs must be positive and even")
    digests = {name: hashlib.sha256(getattr(args, name).read_bytes()).hexdigest()
               for name in ("before", "after")}
    data = {"addressed": []} if args.addressed else {"plain": [], "intercepted": []}
    start = load_counters()
    for index in range(args.pairs):
        order = ["after", "before"] if index % 2 else ["before", "after"]
        cases = reversed(data) if index % 4 >= 2 else data
        for case in cases:
            pair = {"order": order}
            for version in order:
                pair[version] = run(getattr(args, version).resolve(), case)
            assert pair["before"]["checksum"] == pair["after"]["checksum"]
            data[case].append(pair)
    summary = {case: summarize(rows) for case, rows in data.items()}
    report = {"summary": summary, "pairs": data, "sha256": digests,
              "affinity": sorted(os.sched_getaffinity(0)), "start": start, "end": load_counters()}
    check(report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
