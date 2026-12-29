"""Race more writes than there are HTTP workers while an external lock is held."""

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
from listener import BINARY, HOST, running
from readers import read

WRITES = 12


def edit(port, sent, tag, number):
    with closing(HTTPConnection(HOST, port, timeout=8)) as conn:
        conn.request("PATCH", "/api/books/1", json.dumps({"year": 2000 + number}),
                     {"Content-Type": "application/json", "If-Match": tag})
        sent.set()
        res = conn.getresponse()
        payload = res.read()
        if res.status == 200:
            assert json.loads(payload)["year"] == 2000 + number
        elif res.status == 503:
            assert res.getheader("Retry-After") == "1"
        else:
            assert res.status == 412, (res.status, payload[:100])
        return res.status, number


def trial(split, hold_ms):
    with TemporaryDirectory() as folder, ThreadPoolExecutor(WRITES + 1) as pool:
        path = Path(folder) / "shelf.sqlite3"
        with running(path, readers=2, split=split) as client:
            data, res = client.request("POST", "/api/books", [201], {
                "title": "Shared", "author": "A", "year": 1999,
            })
            tag = res.getheader("ETag")
            assert tag
            with closing(sqlite3.connect(path, timeout=2)) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    sent = [Event() for _ in range(WRITES)]
                    writes = [pool.submit(edit, client.port, gate, tag, i) for i, gate in enumerate(sent)]
                    assert all(gate.wait(2) for gate in sent)
                    sleep(.1)
                    lookup = pool.submit(read, client.port)
                    until = perf_counter_ns() + hold_ms * 1_000_000
                    try:
                        lookup.result(timeout=hold_ms / 1000)
                    except TimeoutError:
                        pass
                    sleep(max(0, (until - perf_counter_ns()) / 1e9))
                    early = [task.result()[0] for task in writes if task.done()]
                    assert all(status == 503 for status in early)
                finally:
                    released = perf_counter_ns()
                    db.rollback()
                finished, started, row = lookup.result(timeout=5)
                replies = [w.result(timeout=5) for w in writes]
                won = [i for status, i in replies if status == 200]
                assert len(won) == 1, replies
                if finished < released:
                    assert row == json.loads(data)
                assert db.execute("SELECT version, year FROM books WHERE id=1").fetchone() == (2, 2000 + won[0])
                return {"split": split, "held_ms": hold_ms, "read_before_release": finished < released,
                        "read_ms": (finished - started) / 1e6, "overloaded_before_release": len(early),
                        "stale": sum(status == 412 for status, _ in replies), "committed": len(won)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--hold-ms", type=int, default=850)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1 or not 100 <= args.hold_ms <= 1200:
        parser.error("use at least one round and a hold time between 100 and 1200 ms")
    samples = []
    for i in range(args.rounds):
        modes = [False, True] if args.compare else [True]
        for mode in (reversed(modes) if i % 2 else modes):
            samples.append({"round": i + 1, **trial(mode, args.hold_ms)})
    print(json.dumps({"sha256": sha256(BINARY.read_bytes()).hexdigest(), "writes": WRITES,
                      "samples": samples}, indent=2))
    for sample in samples:
        if sample["split"]:
            assert sample["read_before_release"], sample
            assert sample["overloaded_before_release"] == 4 and sample["stale"] == 7, sample
