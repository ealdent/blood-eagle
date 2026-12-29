"""Check task inbox copy costs from blood bench examples/publisher_chat -k task_feed_."""

import argparse
import json
import math
from pathlib import Path


BODIES = {"small": 16, "16k": 16_384, "512k": 524_288, "borrowed": 16_384}
PREFIX = "publisher_chat.bench_task_feed_"


def counters(path):
    report = json.loads(path.read_text())
    assert report["ok"] is True
    found = {}
    for row in report["benchmarks"]:
        if not row["name"].startswith(PREFIX):
            continue
        label = row["name"][len(PREFIX):]
        data = row["stats"]
        assert label not in found and row["checksum"] and data["total_iters"] > 0
        assert data["samples"] >= 1 and data["median_ns_per_iter"] > 0
        metrics = [data[key + "_per_iter"] for key in ("heap_bytes", "allocs", "buffer_copies")]
        assert all(math.isfinite(value) and value >= 0 for value in metrics)
        found[label] = metrics
    assert set(found) == {name + suffix for name in BODIES for suffix in ("", "_fanout")}
    return found


def check(current, before=None):
    for key, values in current.items():
        group = key.removesuffix("_fanout")
        shared = key.endswith("_fanout")
        size, allocations, copies = values
        expected = BODIES[group]
        if group == "small" and shared:
            assert size <= 2048 and copies <= 17.1, (key, values)
        else:
            # The initial capture or a borrowed publication needs one
            # body. A shared handle and queue descriptors cost extra.
            assert size <= expected + 1024 and copies <= 1.1 and allocations <= 4.1, (key, values)
        if before and group in ("16k", "512k"):
            assert before[key][0] - size >= expected * .95, (key, before[key], values)
        print(f"{key} used {size:g} bytes, {allocations:g} allocations and {copies:g} buffer copies per iteration")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--earlier", type=Path)
    args = parser.parse_args()
    check(counters(args.report), counters(args.earlier) if args.earlier else None)
