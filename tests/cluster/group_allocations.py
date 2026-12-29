"""Check owner notification costs from blood bench examples/publisher_chat -k notify_ --json.

These limits cover the warmed owner and synchronous handlers. The
borrow, transfer and paged fixtures include a new 32 KiB body.
"""

import argparse
import json
import math
from pathlib import Path


MAXIMUM = {
    "1": (0, 0),
    "64": (0, 0),
    "64_binary": (1, 32776),
    "64_binary_borrow": (2, 65552),
    "64_binary_transfer": (1, 32776),
    "64_binary_paged": (1, 32776),
}


def check(report):
    if report.get("ok") is not True:
        raise ValueError("benchmark failed")
    prefix = "publisher_chat.bench_notify_"
    found = {}
    for row in report["benchmarks"]:
        if not row["name"].startswith(prefix):
            continue
        name = row["name"].removeprefix(prefix)
        stats = row["stats"]
        if name in found or not row["checksum"] or stats["samples"] < 1 or stats["total_iters"] < 1:
            raise ValueError(f"duplicate or incomplete fixture {name}")
        counts = stats["allocs_per_iter"], stats["heap_bytes_per_iter"]
        if any(not math.isfinite(x) or x < 0 for x in counts):
            raise ValueError(f"invalid counts for {name}")
        found[name] = counts
    # Historical reports predate rotating private group order.
    checks = dict(MAXIMUM)
    if "64_rotating" in found:
        checks["64_rotating"] = (0, 0)
    for name, (calls, size) in checks.items():
        allocations, heap = found[name]
        if allocations > calls + 0.05 or heap > size + 16:
            raise ValueError(f"{name} allocated {allocations:g} times for {heap:g} bytes")
        print(f"{name} allocated {allocations:g} times for {heap:g} bytes")
    if found["64_binary_transfer"][1] >= found["64_binary_borrow"][1]:
        raise ValueError("transferring an owned binary should save a copy")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    try:
        check(json.loads(parser.parse_args().report.read_text()))
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise SystemExit(f"Group allocation check failed: {error}") from error
