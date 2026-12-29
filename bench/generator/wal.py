"""Measure unrelated HTTP reads during an independently held SQLite WAL write lock."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter_ns, sleep

sys.dont_write_bytecode = True
# Both the example library and generator expose a readers test. Load
# the generated-app fixture before owners adds the library's PG helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "generator"))
from readers import create
from owners import create_book, fresh, listener, summary, timed


def count(db, title):
    return db.execute("SELECT COUNT(*) FROM books WHERE title=?", (title,)).fetchone()[0]


def trial(db, port, jobs, title, path, row, hold_ms):
    # Warm and sample both paths with no lock on the same server, using
    # the same two clients before the measured blocked write.
    free = {"read": jobs.submit(timed, port, path, row), "health": jobs.submit(timed, port, "/health")}
    results = {}
    for name, future in free.items():
        event = future.result()
        results[name + "_idle_ms"] = round((event["end"] - event["start"]) / 1e6, 3)
    db.execute("BEGIN IMMEDIATE")
    try:
        submitted = perf_counter_ns()
        status, headers, _ = create_book(port, title)
        response = perf_counter_ns()
        # A worker has claimed this command. Releasing the caller's
        # deadline cannot cancel the eventual effect.
        assert status == 504 and headers["X-Command-Outcome"] == "unconfirmed", (
            "write", status, headers.get("X-Command-Outcome"), round((response - submitted) / 1e6, 3),
        )
        assert count(db, title) == 0
        start = perf_counter_ns()
        read = jobs.submit(timed, port, path, row)
        health = jobs.submit(timed, port, "/health")
        sleep(hold_ms / 1000)
        releasing = perf_counter_ns()
    finally:
        db.rollback()
    results["write_response_ms"] = round((response - submitted) / 1e6, 3)
    results["lock_hold_ms"] = round((releasing - start) / 1e6, 3)
    for name, future in (("read", read), ("health", health)):
        event = future.result()
        results[name + "_ms"] = round((event["end"] - event["start"]) / 1e6, 3)
        results[name + "_start_ms"] = round((event["start"] - start) / 1e6, 3)
        results[name + "_before_release"] = event["end"] < releasing
    deadline = monotonic() + 3
    while not count(db, title) and monotonic() < deadline:
        sleep(.005)
    assert count(db, title) == 1
    return results


def report(events, workers):
    result = summary(events, workers)
    for key in ("write_response", "read_idle", "health_idle"):
        values = sorted(row[key + "_ms"] for row in events if row["workers"] == workers)
        for pct in (50, 95, 99):
            result[f"{key}_p{pct}_ms"] = values[math.ceil(len(values) * pct / 100) - 1]
    return result


def measure(app, rounds, samples, hold_ms):
    binary = app / "build" / app.name
    path = app / "test.sqlite3"
    env = {"BLOOD_WORKERS": "4", "BLOOD_THREADS": "4", "BLOOD_MAX_IN_FLIGHT": "16",
           "BLOOD_DB_PATH": str(path)}
    fresh.command(app, binary, "migrate", **env)
    results = []
    row = None
    with ThreadPoolExecutor(max_workers=2) as jobs:
        for step in range(rounds):
            for workers in ((1, 2) if step % 2 == 0 else (2, 1)):
                settings = dict(env, BLOOD_DB_WORKERS=str(workers))
                config = json.loads(fresh.command(app, binary, "config", **settings))
                assert (config["database_workers"], config["database_wait_ms"]) == (workers, 300)
                with listener(app, binary, **settings) as port, closing(sqlite3.connect(path)) as db:
                    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
                    if row is None:
                        status, headers, body = create_book(port, "Existing")
                        assert status == 201
                        target = headers["Location"]
                        row = json.loads(body)
                    for index in range(samples + 1):
                        title = f"Held {step} {workers} {index}"
                        try:
                            event = trial(db, port, jobs, title, target, row, hold_ms)
                        except AssertionError as error:
                            raise AssertionError(
                                f"round {step + 1}, {workers} database worker(s), trial {index}: {error}"
                            ) from error
                        if index:
                            results.append({"round": step + 1, "workers": workers, **event})
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM books").fetchone() == (1 + 2 * rounds * (samples + 1),)
    return {
        "framework_revision": json.loads((app / "eagle.json").read_text())["revision"],
        "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "blood": subprocess.check_output(["blood", "--version"], text=True).strip(),
        "platform": platform.platform(),
        "lock_client_sqlite": sqlite3.sqlite_version,
        "server_adapter": "Blood sql.sqlite",
        "rounds": rounds, "samples_per_round": samples, "hold_ms": hold_ms, "wait_ms": 300,
        "http_workers": 4, "max_in_flight": 16, "threads": 4,
        "summary": [report(results, n) for n in (1, 2)], "events": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path)
    parser.add_argument("--rev", help="use a specific published framework commit")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--hold-ms", type=int, default=100)
    args = parser.parse_args()
    fresh.EAGLE = args.eagle.resolve()
    if not 1 <= args.rounds <= 20 or not 1 <= args.samples <= 100 or not 10 <= args.hold_ms <= 150:
        parser.error("use 1 to 20 rounds, 1 to 100 samples and a 10 to 150 ms hold")
    with TemporaryDirectory() as scratch:
        app = create(Path(scratch), revision=args.rev)
        print(json.dumps(measure(app, args.rounds, args.samples, args.hold_ms), indent=2))
