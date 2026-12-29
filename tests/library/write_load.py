"""Time independent versioned writes without an artificial database lock."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
import sys
from threading import Barrier
from time import perf_counter_ns

sys.dont_write_bytecode = True
from bench import summary
from cluster import postgres
from listener import BINARY, HOST, running
from postgres import create_book


def update(conn, path, book):
    key, version = book["id"], book["version"]
    year = 1900 + version % 100
    conn.request("PATCH", path, json.dumps({"year": year}),
                 {"Content-Type": "application/json", "If-Match": f'"book-{key}-{version}"'})
    res = conn.getresponse()
    payload = res.read()
    assert res.status == 200 and json.loads(payload) == {**book, "version": version + 1, "year": year}
    assert res.getheader("ETag") == f'"book-{key}-{version + 1}"'
    book.update(version=version + 1, year=year)


def drive(port, gate, record, count):
    book, path, _ = record
    times = []
    with closing(HTTPConnection(HOST, port, timeout=10)) as conn:
        for _ in range(10):
            update(conn, path, book)
        gate.wait(timeout=15)
        start = perf_counter_ns()
        for _ in range(count):
            before = perf_counter_ns()
            update(conn, path, book)
            times.append(perf_counter_ns() - before)
        return start, perf_counter_ns(), times


def run(client, workers, writers, clients, count, per_book):
    records = [create_book(client, f"Sample {i}") for i in range(clients)]
    gate = Barrier(clients)
    pending = [workers.submit(drive, client.port, gate, record, count) for record in records]
    results = [p.result() for p in pending]
    ns = max(end for _, end, _ in results) - min(start for start, _, _ in results)
    stats = summary([t for _, _, times in results for t in times])
    for book, path, _ in records:
        raw, _ = client.request("GET", path, [200])
        assert json.loads(raw) == book and book["version"] == 11 + count
    return {**stats, "clients": clients, "writers": writers, "per_book": per_book, "elapsed_ns": ns,
            "updates_s": round(stats["count"] * 1e9 / ns, 2)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--compare-per-book", type=int, choices=range(1, 8),
                        help="keep two writers and compare the given admission cap against no cap")
    args = parser.parse_args()
    if min(args.count, args.rounds) < 1:
        parser.error("positive rounds and count required")
    samples = []
    baseline = 2 if args.compare_per_book else 1
    cap = args.compare_per_book or 0
    with postgres() as db, ThreadPoolExecutor(max_workers=6) as pool:
        with running(db, writers=baseline, readers=2, split=True, per_book=0) as first, \
                running(db, writers=2, readers=2, split=True, per_book=cap) as second:
            choices = [(baseline, 0, first), (2, cap, second)]
            for turn in range(args.rounds):
                for clients in ((1, 2, 6) if turn % 2 == 0 else (6, 2, 1)):
                    for writers, per_book, server in choices:
                        samples.append(run(server, pool, writers, clients, args.count, per_book))
                    choices.reverse()
    print(json.dumps({"binary_sha256": sha256(BINARY.read_bytes()).hexdigest(),
                      "rounds": args.rounds, "samples": samples}, indent=2))
