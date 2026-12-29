"""Hold the SQLite writer, then read the previous committed version over HTTP."""

import argparse
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter_ns, sleep

sys.dont_write_bytecode = True
from listener import BINARY, Client, HOST, running


def write(port, sent, etag):
    with closing(HTTPConnection(HOST, port, timeout=8)) as connection:
        begin = perf_counter_ns()
        connection.request("PATCH", "/api/books/1", '{"year":2025}', {
            "Content-Type": "application/json", "If-Match": etag,
        })
        sent.set()
        reply = connection.getresponse()
        data = json.loads(reply.read())
        done = perf_counter_ns()
        assert reply.status == 200 and data["version"] == 2 and data["year"] == 2025, data
        return (done - begin) / 1e6


def read(port):
    start = perf_counter_ns()
    raw, _ = Client(port).request("GET", "/api/books/1", [200])
    book = json.loads(raw)
    return perf_counter_ns(), start, book


def trial(readers, hold_ms):
    with TemporaryDirectory() as folder, ThreadPoolExecutor(2) as pool:
        path = Path(folder) / "shelf.sqlite3"
        with running(path, readers=readers) as client:
            raw, created = client.request("POST", "/api/books", [201], {
                "title": "Sample", "author": "Reader", "year": 2024,
            })
            original = json.loads(raw)
            assert original["version"] == 1
            # A real second database connection holds the writer slot. It never
            # changes the data. A read-only WAL connection can still serve a snapshot.
            with closing(sqlite3.connect(path, timeout=2)) as db:
                assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
                db.execute("BEGIN IMMEDIATE")
                try:
                    sent = Event()
                    update = pool.submit(write, client.port, sent, created.getheader("ETag"))
                    assert sent.wait(3)
                    sleep(0.075)
                    assert not update.done(), "the writer must remain blocked"
                    lookup = pool.submit(read, client.port)
                    until = perf_counter_ns() + hold_ms * 1_000_000
                    try:
                        lookup.result(timeout=hold_ms / 1000)
                    except TimeoutError:
                        pass
                    sleep(max(0, (until - perf_counter_ns()) / 1e9))
                    assert not update.done(), "the writer finished before release"
                finally:
                    released = perf_counter_ns()
                    db.rollback()
                finished, started, snapshot = lookup.result(timeout=5)
                elapsed = update.result(timeout=5)
                assert (snapshot["version"], snapshot["year"]) in ((1, 2024), (2, 2025))
                if finished < released:
                    assert snapshot == original
                assert db.execute("SELECT version, year FROM books WHERE id=1").fetchone() == (2, 2025)
            after = read(client.port)[2]
            assert after["version"] == 2 and after["year"] == 2025
            return {"readers": readers, "held_ms": hold_ms, "snapshot": snapshot["version"],
                    "read_before_release": finished < released, "read_ms": (finished - started) / 1e6,
                    "update_ms": elapsed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--readers", type=int, choices=range(9), nargs="+", default=[2])
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--hold-ms", type=int, default=850)
    args = parser.parse_args()
    if args.rounds < 1 or not 100 <= args.hold_ms <= 1200:
        parser.error("use at least one round and a hold time between 100 and 1200 ms")
    samples = []
    for i in range(args.rounds):
        for count in (args.readers if i % 2 == 0 else reversed(args.readers)):
            samples.append({"round": i + 1, **trial(count, args.hold_ms)})
    print(json.dumps({"sha256": sha256(BINARY.read_bytes()).hexdigest(), "samples": samples}, indent=2))
    assert all(s["read_before_release"] for s in samples if s["readers"])


if __name__ == "__main__":
    main()
