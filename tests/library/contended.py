"""Compare split workers with and without a per-book limit on the same release."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import sys
from threading import Event
from time import perf_counter_ns, sleep

sys.dont_write_bytecode = True
from cluster import postgres
from listener import BINARY, running
from postgres import contested, create_book, hold, wait_for_locks, write


def sample(db, app, pool, per_book, hold_ms):
    blocked, path, tag = create_book(app, "Locked")
    free, target, version = create_book(app, "Free")
    started = Event()

    def independent():
        start = perf_counter_ns()
        started.set()
        status, updated = write(app.port, target, version, 2002)
        end = perf_counter_ns()
        assert status == 200 and updated == {**free, "year": 2002, "version": 2}
        return start, end

    with hold(db, blocked["id"]):
        first = pool.submit(write, app.port, path, tag, 2001)
        wait_for_locks(db, [first])
        duplicates = [pool.submit(contested, app.port, path, tag) for _ in range(2)]
        if per_book:
            # Refusal proves the wait slot is occupied before we time the
            # independent operation. PostgreSQL sees only the first writer.
            assert next(as_completed(duplicates, timeout=5)).result() == 503
            assert sum(job.done() for job in duplicates) == 1
            wait_for_locks(db, [first])
        else:
            # Both workers must be inside the database, not just submitted.
            wait_for_locks(db, [first, *duplicates], count=2)
        before = perf_counter_ns()
        raw, _ = app.request("GET", path, [200])
        read_ns = perf_counter_ns() - before
        assert json.loads(raw) == blocked
        update = pool.submit(independent)
        assert started.wait(timeout=3)
        sleep(hold_ms / 1000)
        assert not first.done()
        releasing = perf_counter_ns()
    assert first.result(timeout=4) == (200, {**blocked, "year": 2001, "version": 2})
    start, end = update.result(timeout=4)
    statuses = sorted(job.result(timeout=4) for job in duplicates)
    assert statuses == ([412, 503] if per_book else [412, 412])
    for uri, record, year in ((path, blocked, 2001), (target, free, 2002)):
        raw, _ = app.request("GET", uri, [200])
        assert json.loads(raw) == {**record, "year": year, "version": 2}
    return {"per_book": per_book, "duplicates": statuses, "read_ns": read_ns,
            "elapsed_ns": end - start, "wait_ns": releasing - start, "before_release": end < releasing}


def run(rounds, hold_ms):
    rows = []
    with postgres() as db, ThreadPoolExecutor(max_workers=4) as pool:
        with running(db, readers=2, writers=2, split=True, per_book=0) as shared, \
                running(db, readers=2, writers=2, split=True, per_book=2) as keyed:
            cases = [(0, shared), (2, keyed)]
            for cap, app in cases:
                sample(db, app, pool, cap, hold_ms)
            for _ in range(rounds):
                for cap, app in cases:
                    rows.append(sample(db, app, pool, cap, hold_ms))
                cases.reverse()
    assert not any(r["before_release"] for r in rows if not r["per_book"])
    return {"binary_sha256": sha256(BINARY.read_bytes()).hexdigest(),
            "rounds": rounds, "hold_ms": hold_ms, "samples": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--hold-ms", type=int, default=120)
    args = parser.parse_args()
    if args.rounds < 1 or not 1 <= args.hold_ms <= 3000:
        parser.error("positive rounds and a hold from 1 to 3000 milliseconds required")
    print(json.dumps(run(args.rounds, args.hold_ms), indent=2))
