"""Check eight private updates under a shared one-recipient input allowance."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, Nodes, PollClient
from inbox_work import control, panel_counts, settings, work
from publisher import post


COUNT = 8
POLICIES = ("membership", "rotating")
BATCHES = (0, 2)


def exercise(binary, order, batch):
    key = secrets.token_urlsafe(32)
    config = settings(key, 2, 120)
    config.update(BLOOD_NOTIFY_ORDER=order, BLOOD_NOTIFY_BATCH=str(batch))
    with patch.dict(os.environ, config), Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        readers = []
        for n in range(COUNT):
            name = f"viewer{n}"
            reader = PollClient(port, name) if n % 2 else stack.enter_context(Client(port, name))
            control(reader, "phx_join")
            readers.append(reader)
        # Including metadata, two copies exceed 96 KiB. Keep one in
        # progress long enough to visit all four pages even on a busy host.
        for i in range(COUNT):
            post(port, key, "/private/notify", {"items": "x" * 49_152})
            state = work(port, key, pending=0, completed=i + 1, input_rejected=(COUNT - 1) * (i + 1))
        counts = panel_counts(readers)
        return {"order": order, "batch": batch, "counts": counts, "pool": state}


def check(data):
    assert len(data["sha256"]) == 64 and int(data["sha256"], 16) > 0
    assert [(r["order"], r["batch"]) for r in data["runs"]] == [(p, n) for p in POLICIES for n in BATCHES]
    for row in data["runs"]:
        state = row["pool"]
        assert state["submitted"] == state["completed"] == COUNT and state["peak"] == 1
        assert state["input_rejected"] == state["rejected"] == COUNT * (COUNT - 1)
        assert state["pending"] == state["input_bytes"] == 0
        expected = [1] * COUNT if row["order"] == "rotating" else [COUNT] + [0] * (COUNT - 1)
        assert row["counts"] == expected, row
        budget = "all at once" if row["batch"] == 0 else f"{row['batch']} visits per turn"
        print(f"{row['order']}, {budget}, counts {row['counts']}", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif args.binary:
        results = {
            "sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(),
            "runs": [exercise(args.binary, p, n) for p in POLICIES for n in BATCHES],
        }
        check(results)
        print(json.dumps(results, indent=2))
    else:
        parser.error("provide the executable or --check FILE")
