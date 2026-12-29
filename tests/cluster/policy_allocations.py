"""Check preparation of a broadcast for both direct and following channels."""

import argparse
import json
import math
from pathlib import Path


PREFIX = "publisher_chat.bench_policies_"
GROUPS = {"plain", "small", "direct", "follow", "mixed", "binary"}
GROUPS.update("alert_" + item for item in ("one", "short", "large", "binary", "distinct", "private"))


def allocations(path):
    data = json.loads(path.read_text())
    found = {}
    assert data["ok"] is True
    for row in data["benchmarks"]:
        name = row["name"]
        if not name.startswith(PREFIX):
            continue
        label = name[len(PREFIX):]
        stats = row["stats"]
        assert row["checksum"] and stats["total_iters"] > 0 and label not in found
        assert stats["samples"] >= 1 and stats["median_ns_per_iter"] > 0
        used = stats["heap_bytes_per_iter"]
        assert math.isfinite(used) and used >= 0
        found[label] = used
    assert set(found) == GROUPS
    return found


def check(after, earlier):
    assert after["mixed"] <= max(after["direct"], after["follow"]) + 8192, after
    assert after["binary"] <= 32768 + 8192, after
    assert after["alert_large"] <= after["alert_one"] + 8192, after
    assert after["alert_binary"] <= 32768 * 2 + 8192, after
    if earlier:
        for key in ("alert_large", "alert_binary"):
            assert after[key] * 5 < earlier[key], (key, earlier, after)
        for key in ("alert_one", "alert_distinct", "alert_private", "alert_short"):
            assert after[key] <= earlier[key] + 8192, (key, earlier, after)
        assert earlier["mixed"] - after["mixed"] >= 0.9 * earlier["direct"], (earlier, after)
        assert earlier["binary"] - after["binary"] >= 32000, (earlier, after)
        for key in ("plain", "direct", "follow", "small"):
            assert after[key] <= earlier[key] + 1024, (key, earlier, after)
    for key in sorted(after):
        print(f"{key}: {after[key]:,.0f} heap bytes per iteration")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--earlier", type=Path)
    args = parser.parse_args()
    check(allocations(args.report), allocations(args.earlier) if args.earlier else None)
