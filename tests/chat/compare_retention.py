"""Pair two chat builds on the same checked binary echoes and quiet connections."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys

sys.dont_write_bytecode = True
from retention import measure


def compare(rows):
    table = []
    assert rows and {r["payload_bytes"] for r in rows} == {512, 61440}
    assert {r["mode"] for r in rows} == {"before", "reuse"}
    assert len({(r["connections"], r["wait_ms"], r["echo"]["count"]) for r in rows}) == 1
    assert all(r["resumed_delta_kib"] == r["resumed"]["private_dirty_kib"] - r["warm"]["private_dirty_kib"]
               for r in rows)
    for size in (512, 61440):
        groups = [[r for r in rows if r["payload_bytes"] == size and r["mode"] == mode]
                  for mode in ("before", "reuse")]
        left, right = [sorted(group, key=lambda r: r["pair"]) for group in groups]
        assert len(left) == len(right) > 0 and len(left) * 4 == len(rows)
        for i, (a, b) in enumerate(zip(left, right)):
            assert a["pair"] == b["pair"] == i + 1
            assert a["connections"] == b["connections"]
            assert a["echo"]["count"] == b["echo"]["count"] > 0
            assert a["wait_ms"] == b["wait_ms"]
        for name in ("resumed_delta_kib", "server_main_thread_us", "median_us", "p95_us"):
            def value(item):
                return item[name] if name == "resumed_delta_kib" else item["echo"][name]
            x, y = [list(map(value, side)) for side in (left, right)]
            assert all(t is not None for t in x + y), "Linux schedstat required"
            table.append(dict(payload_bytes=size, metric=name, before=median(x), reuse=median(y),
                              median_paired_change=median(b - a for a, b in zip(x, y)),
                              lower=sum(b < a for a, b in zip(x, y)), pairs=len(x)))
    return table


def run(args):
    images = {"before": args.before.resolve(), "reuse": args.reuse.resolve()}
    digests = {k: sha256(p.read_bytes()).hexdigest() for k, p in images.items()}
    assert digests["before"] != digests["reuse"], "expected distinct builds"
    samples = []
    for i in range(args.pairs):
        for size in (512, 61440):
            for mode in (list(images) if i % 2 == 0 else list(reversed(images))):
                print("pair", i + 1, size, mode, file=sys.stderr, flush=True)
                row = measure(str(images[mode]), args.clients, size, args.wait_ms, args.samples)
                del row["echo"]["elapsed_ns"]
                row.update(pair=i + 1, mode=mode)
                samples.append(row)
    return dict(sha256=digests, blood=subprocess.check_output(["blood", "--version"], text=True).strip(),
                threads=os.environ.get("BLOOD_THREADS"), samples=samples, summary=compare(samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", nargs="?", type=Path)
    parser.add_argument("reuse", nargs="?", type=Path)
    parser.add_argument("--clients", type=int, default=16)
    parser.add_argument("--samples", type=int, default=256)
    parser.add_argument("--wait-ms", type=int, default=25)
    parser.add_argument("--pairs", type=int, default=8)
    parser.add_argument("--check", type=Path, help="recompute the summary from a saved report")
    args = parser.parse_args()
    if args.check:
        data = json.loads(args.check.read_text())
        assert data["sha256"]["before"] != data["sha256"]["reuse"]
        assert compare(data["samples"]) == data["summary"]
        for row in data["summary"]:
            print(row["payload_bytes"], row["metric"], row["before"], row["reuse"],
                  "paired change", row["median_paired_change"], "lower in", row["lower"], "of", row["pairs"])
    else:
        if not args.before or not args.reuse:
            parser.error("provide the earlier and current chat executables")
        if not (1 <= args.pairs <= 100 and 1 <= args.clients <= 900
                and 1 <= args.samples <= 1000 and 1 <= args.wait_ms <= 30000):
            parser.error("unsupported pairs, clients, samples or wait time")
        print(json.dumps(run(args), indent=2))
