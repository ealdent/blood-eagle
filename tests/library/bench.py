"""Compare Common Shelf reader counts under a fixed mixture of checked requests."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from math import ceil
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from time import perf_counter_ns

sys.dont_write_bytecode = True
from listener import BINARY, HOST, running


BASE = "/api/books"
BOOKS = 16


def summary(values):
    times = sorted(values)
    return {"count": len(times), **{
        f"p{q}_us": round(times[ceil(q * len(times) / 100) - 1] / 1000, 3)
        for q in [50, 95, 99]
    }}


def check(row, minimum):
    assert minimum <= row["version"] and row["id"] == 1
    assert row["title"] == "Title 1" and row["author"] == "Author"
    assert row["year"] == 2000 + row["version"] % 20, row
    return row["version"]


def drive(port, index, begin, count):
    mode = "update" if index == 0 else "page" if index % 4 == 0 else "detail"
    seen, durations = 1, []
    with closing(HTTPConnection(HOST, port, timeout=8)) as conn:
        conn.request("GET", BASE + "/1")
        warm = conn.getresponse()
        assert warm.status == 200 and check(json.loads(warm.read()), 1) == 1
        begin.wait(timeout=10)
        started = perf_counter_ns()
        for _ in range(count):
            before = perf_counter_ns()
            if mode == "update":
                conn.request("PATCH", BASE + "/1", json.dumps({"year": 2000 + (seen + 1) % 20}),
                             {"If-Match": f'"book-1-{seen}"', "Content-Type": "application/json"})
            else:
                conn.request("GET", BASE if mode == "page" else BASE + "/1")
            res = conn.getresponse()
            data = json.loads(res.read())
            assert res.status == 200, (mode, res.status)
            if mode == "page":
                assert data["next"] is None and len(data["entries"]) == BOOKS
                assert data["entries"][-1]["id"] == BOOKS
                data = data["entries"][0]
            current = check(data, seen)
            if mode == "update":
                assert current == seen + 1
            if mode != "page":
                assert res.getheader("ETag") == f'"book-1-{current}"'
            seen = current
            durations.append(perf_counter_ns() - before)
        return mode, durations, started, perf_counter_ns()


def sample(readers, clients, count):
    with TemporaryDirectory() as tmp, running(Path(tmp) / "books.db", readers=readers) as app:
        for i in range(1, BOOKS + 1):
            raw, _ = app.request("POST", BASE, [201], {
                "title": f"Title {i}", "author": "Author", "year": 2001,
            })
            assert json.loads(raw)["id"] == i
        start = Barrier(clients)
        with ThreadPoolExecutor(clients) as workers:
            tasks = [workers.submit(drive, app.port, i, start, count) for i in range(clients)]
            sets = [task.result() for task in tasks]
        raw, _ = app.request("GET", BASE + "/1", [200])
        assert check(json.loads(raw), count + 1) == count + 1
    elapsed = max(row[3] for row in sets) - min(row[2] for row in sets)
    categories = {}
    for mode, values, _, _ in sets:
        categories.setdefault(mode, []).extend(values)
    return {
        "readers": readers, "elapsed_ns": elapsed, "requests_per_second": round(1e9 * clients * count / elapsed, 2),
        "by_operation": {name: summary(values) for name, values in categories.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--readers", type=int, choices=range(9), nargs="+", default=[0, 1, 2, 4])
    parser.add_argument("--clients", type=int, choices=range(2, 9), default=8)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--requests", type=int, default=100, help="requests per connection")
    args = parser.parse_args()
    if min(args.rounds, args.requests) < 1:
        parser.error("use at least one round and one request per client")
    samples = []
    for turn in range(args.rounds):
        for readers in (args.readers if turn % 2 == 0 else reversed(args.readers)):
            samples.append({"round": turn + 1, **sample(readers, args.clients, args.requests)})
    print(json.dumps({
        "sha256": sha256(BINARY.read_bytes()).hexdigest(),
        "clients": args.clients, "requests_per_client": args.requests, "books": BOOKS, "samples": samples,
    }, indent=2))
