"""Measure an independent conditional update while another row is locked."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from statistics import median
import sys
from threading import Event
from time import perf_counter_ns, sleep

sys.dont_write_bytecode = True
from cluster import postgres
from listener import BINARY, running
from postgres import create_book, hold, wait_for_locks, write


def sample(db, client, pool, writers, hold_ms):
    blocked, path, tag = create_book(client, "Locked")
    free, target, version = create_book(client, "Free")
    ready = Event()

    def independent():
        start = perf_counter_ns()
        ready.set()
        status, result = write(client.port, target, version, 2002)
        end = perf_counter_ns()
        assert status == 200 and result == {**free, "year": 2002, "version": 2}
        return start, end

    with hold(db, blocked["id"]):
        pending = pool.submit(write, client.port, path, tag, 2001)
        wait_for_locks(db, [pending])
        update = pool.submit(independent)
        assert ready.wait(2)
        sleep(hold_ms / 1000)
        assert not pending.done(), "the first writer left the lock early"
        releasing = perf_counter_ns()
    assert pending.result(timeout=4) == (200, {**blocked, "year": 2001, "version": 2})
    start, end = update.result(timeout=4)
    for uri, row, year in ((path, blocked, 2001), (target, free, 2002)):
        body, _ = client.request("GET", uri, [200])
        assert json.loads(body) == {**row, "year": year, "version": 2}
    return {"writers": writers, "wait_ns": releasing - start,
            "elapsed_ns": end - start, "before_release": end < releasing}


def run(rounds, hold_ms):
    samples = []
    with postgres() as db, ThreadPoolExecutor(max_workers=2) as pool:
        with running(db, readers=2, writers=1, split=True) as serial, \
                running(db, readers=2, writers=2, split=True) as parallel:
            cases = [(serial, 1), (parallel, 2)]
            for client, count in cases:
                sample(db, client, pool, count, hold_ms)
            for turn in range(rounds):
                for client, count in (cases if turn % 2 == 0 else reversed(cases)):
                    samples.append(sample(db, client, pool, count, hold_ms))
    assert all(not s["before_release"] for s in samples if s["writers"] == 1)
    return samples


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--hold-ms", type=int, default=120)
    args = parser.parse_args()
    if args.rounds < 1 or not 1 <= args.hold_ms <= 1000:
        parser.error("use positive rounds and hold the lock for 1 to 1000 ms")
    rows = run(args.rounds, args.hold_ms)
    print(json.dumps({"binary_sha256": sha256(BINARY.read_bytes()).hexdigest(),
                      "rounds": args.rounds, "hold_ms": args.hold_ms, "samples": rows,
                      "median_ms": {count: median(s["elapsed_ns"] for s in rows
                                                  if s["writers"] == count) / 1e6
                                    for count in (1, 2)}}, indent=2))
