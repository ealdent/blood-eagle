"""Compare a page saved in one transaction with individual versioned updates."""

import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.dont_write_bytecode = True
from listener import BINARY, HOST, running

BASE = "/api/books"
JSON = {"Content-Type": "application/json"}


def call(conn, method, path, body=None, headers=JSON):
    conn.request(method, path, None if body is None else json.dumps(body), headers)
    result = conn.getresponse()
    raw = result.read()
    assert result.status in (200, 201), (result.status, raw[:160])
    return json.loads(raw)


def sample(conn, atomic, rows):
    started = perf_counter_ns()
    if atomic:
        assert call(conn, "POST", BASE + "/batch/edit", {"books": rows}) == {"updated": len(rows)}
    else:
        for item in rows:
            key = item["id"]
            version = item["version"]
            values = {k: item[k] for k in ("title", "author", "year")}
            reply = call(conn, "PUT", f"{BASE}/{key}", values,
                         {**JSON, "If-Match": f'"book-{key}-{version}"'})
            assert reply == {**item, "version": version + 1}
    elapsed = perf_counter_ns() - started
    for row in rows:
        row["version"] += 1
    return elapsed


def measure(db, count, rounds):
    with running(db, readers=0) as app, closing(HTTPConnection(HOST, app.port, timeout=15)) as conn:
        rows = [call(conn, "POST", BASE, {"title": f"Volume {i}", "year": 1920, "author": "Morgan"})
                for i in range(count)]
        assert call(conn, "GET", BASE)["entries"] == rows
        for atomic in (True, False):
            sample(conn, atomic, rows)
        times = {"batch": [], "individual": []}
        for turn in range(rounds):
            for atomic in ((False, True) if turn % 2 == 0 else (True, False)):
                for row in rows:
                    row["year"] = 1920 + row["version"] % 100
                elapsed = sample(conn, atomic, rows)
                times["batch" if atomic else "individual"].append(elapsed)
                # Verify every row on the wire outside the timing interval.
                assert call(conn, "GET", BASE)["entries"] == rows
    return {"rows": count, "rounds": rounds,
            "median_us": {name: median(ns) / 1000 for name, ns in times.items()}, "elapsed_ns": times}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--rounds", type=int, default=60)
    parser.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("at least one round is required")

    results = []
    for count in (1, 8, 32):
        if args.postgres:
            from cluster import postgres
            with postgres() as db:
                results.append(measure(db, count, args.rounds))
        else:
            with TemporaryDirectory() as directory:
                results.append(measure(Path(directory) / "batch.db", count, args.rounds))
    print(json.dumps({"binary_sha256": sha256(BINARY.read_bytes()).hexdigest(),
                      "database": "postgres" if args.postgres else "sqlite", "results": results}))
