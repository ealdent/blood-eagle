"""Longer, equal-count repeats of the two 64-client 50/50 mixes."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import random
import signal
import sys

from paired import SERVERS, ensure, metadata, postgres, preflight, run, sample
from results import validate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path, help="Completed output of paired.py")
    args = parser.parse_args()
    with args.primary.open() as f:
        base, *rows = map(json.loads, f)
    validate(base, rows, check_source=True)
    cpus = base["cpus"]
    available = os.sched_getaffinity(0)
    assigned = set(sum(cpus.values(), []))
    ensure(assigned <= available, "primary CPU assignments unavailable")
    os.sched_setaffinity(0, available - assigned or cpus["driver"])
    ensure(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot reap helpers")
    signal.signal(signal.SIGALRM, run.timeout)
    cells = [(case, 8, 64, 120, 20) for case in ("mixed50", "spread")]
    rounds = 6
    with postgres(cpus["db"]) as db:
        # The saved JSON represents each (name, SQL) tuple as an array.
        verified = {app: [list(item) for item in statements]
                    for app, statements in preflight(db, cpus).items()}
        meta = metadata(cpus, cells, rounds, db, verified)
        for k in ("head", "prepared", "sha256", "model", "kernel", "cpu_max", "memory_max"):
            ensure(meta[k] == base[k], f"changed since primary: {k}")
        for k in ("version", "settings"):
            ensure(meta["postgres"][k] == base["postgres"][k], f"PostgreSQL {k} changed")
        meta["sha256"][str(Path(__file__).relative_to(run.ROOT))] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        meta["primary_sha256"] = hashlib.sha256(args.primary.read_bytes()).hexdigest()
        print(json.dumps(meta), flush=True)
        for r in range(rounds):
            order = list(enumerate(cells))
            random.Random(1806+r).shuffle(order)
            for i, cell in order:
                for name in list(SERVERS)[::1 if (r+i)%2 == 0 else -1]:
                    print(r+1, name, cell, file=sys.stderr, flush=True)
                    signal.alarm(90)
                    data = sample(db, cpus, name, *cell)
                    signal.alarm(0)
                    print(json.dumps(dict(round=r+1, **data)), flush=True)
        ensure(meta["postgres"] == db.settings(), "PostgreSQL restarted or settings changed")


if __name__ == "__main__":
    main()
