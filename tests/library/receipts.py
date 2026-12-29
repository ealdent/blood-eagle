"""Compare ordinary creates, new receipt claims and valid replays on one HTTP connection."""

import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from itertools import permutations
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.dont_write_bytecode = True
from bench import summary
from cluster import postgres
from listener import BINARY, HOST, running


def post(conn, ref, mode):
    fields = dict(title=f"Bird {ref}", author="Sample", year=2000)
    headers = {"Content-Type": "application/json"}
    if mode != "plain":
        headers["Idempotency-Key"] = f"receipt-{ref}"
    conn.request("POST", "/api/books", json.dumps(fields), headers)
    res = conn.getresponse()
    data = json.loads(res.read())
    assert res.status == 201 and data == {**fields, "id": data["id"], "version": 1}
    assert res.getheader("Location") == f'/api/books/{data["id"]}'
    assert res.getheader("ETag") == f'"book-{data["id"]}-1"'
    assert res.getheader("Idempotency-Replayed") == ("true" if mode == "repeat" else None)
    return data["id"]


def batch(conn, round_no, count, prior, ids):
    report = {}
    fresh = []
    # On each pass replay the preceding pass's records. All three operations
    # visit count different keys, with no dependency on their order this pass.
    orders = list(permutations(["plain", "keyed", "repeat"]))
    for mode in orders[round_no % len(orders)]:
        times = []
        for j in range(count):
            ref = (round_no - int(mode == "repeat")) * count + j
            start = perf_counter_ns()
            book = post(conn, ref, mode)
            times.append(perf_counter_ns() - start)
            if mode == "repeat":
                assert book == prior[j]
            else:
                assert book not in ids
                ids.add(book)
                if mode == "keyed":
                    fresh.append(book)
        report[mode] = dict(**summary(times), total_ns=sum(times))
    return report, fresh


def compare(db, count):
    records = []
    with running(db, writers=1, readers=1) as client:
        with closing(HTTPConnection(HOST, client.port, timeout=10)) as conn:
            warm = [post(conn, j, "keyed") for j in range(count)]
            assert len(set(warm)) == count
            ids = set(warm)
            for j in range(10):
                ids.add(post(conn, -j - 1, "plain"))
                assert post(conn, j % count, "repeat") == warm[j % count]
            for round_no in range(1, 7):
                report, warm = batch(conn, round_no, count, warm, ids)
                records.append(report)
    for table, expected in (("books", 13 * count + 10), ("eagle_receipts", 7 * count)):
        query = f"SELECT COUNT(*) FROM {table}"
        if isinstance(db, Path):
            with closing(sqlite3.connect(db)) as conn:
                found, = conn.execute(query).fetchone()
        else:
            found = int(db.sql(query))
        assert found == expected, (table, found, expected)
    return records


def cleanup(db, size, expired):
    """Create through Blood while holding the number of live receipts fixed."""
    with running(db):
        pass  # Create both tables and the expiration index through real migrations.
    live_until = 4102444800
    group = "shelf.create.v1"
    insert = "INSERT INTO eagle_receipts(namespace,token,expires_at,result) VALUES(?,?,?,?)"
    with closing(sqlite3.connect(db)) as conn:
        conn.executemany(insert, ((group, f"live-{i}", live_until, "1") for i in range(size)))
        conn.executemany(insert, ((group, f"expired-{i}", 1, "1") for i in range(expired)))
        # An earlier expiration in another namespace must stay untouched.
        conn.execute(insert, ("another", "preserve", 0, "1"))
        conn.commit()
    with running(db, writers=1, readers=1) as client:
        with closing(HTTPConnection(HOST, client.port, timeout=10)) as conn:
            for j in range(10):
                post(conn, -j - 1, "plain")
            times = []
            for j in range(32):
                start = perf_counter_ns()
                post(conn, j, "keyed")
                times.append(perf_counter_ns() - start)
    with closing(sqlite3.connect(db)) as conn:
        def rows(query):
            return conn.execute("SELECT COUNT(*) FROM eagle_receipts WHERE " + query).fetchone()[0]

        assert rows("token LIKE 'expired-%'") == max(0, expired - 32 * 8)
        assert rows("token LIKE 'live-%'") == size
        assert rows("token LIKE 'receipt-%'") == 32
        assert rows("namespace='another' AND token='preserve'") == 1
        assert conn.execute("SELECT COUNT(*) FROM books").fetchone() == (42,)
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    return {"live": size, "expired": expired, **summary(times), "ns": times}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("binary", type=Path)
    args.add_argument("--count", type=int, default=200)
    args.add_argument("--sqlite-only", action="store_true")
    args.add_argument("--sweep", action="store_true", help="Time SQLite cleanup with and without expired rows")
    opts = args.parse_args()
    if opts.count < 1:
        args.error("--count must be positive")
    result = {"binary_sha256": sha256(BINARY.read_bytes()).hexdigest(), "count": opts.count}
    with TemporaryDirectory() as root:
        result["sqlite"] = compare(Path(root) / "shelf.db", opts.count)
        if opts.sweep:
            result["sweep"] = [
                cleanup(Path(root) / f"{size}-{expired}.db", size, expired)
                for size in (64, 2048, 8192) for expired in (0, 256)
            ]
    if not opts.sqlite_only:
        with postgres() as pg:
            result["postgres"] = compare(pg, opts.count)
    print(json.dumps(result, indent=2))
