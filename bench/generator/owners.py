"""Compare generated data-owner counts while a PostgreSQL write holds a lock."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "generator"))
import fresh
from fresh import listener, request
from pooled import CONNECTIONS, WAITING, await_count, create, create_book, lock
from postgres import postgres, startup


def timed(port, path, expect=None):
    start = perf_counter_ns()
    status, headers, body = request(port, "GET", path, timeout=10)
    end = perf_counter_ns()
    assert status == 200, (path, status, headers.get("X-Command-Outcome"), round((end - start) / 1e6, 3))
    if expect is None:
        assert body == b"ok"
    else:
        assert json.loads(body) == expect
    return {"start": start, "end": end}


def trial(db, port, jobs, title, path, row, hold_ms):
    with lock(db):
        write = jobs.submit(create_book, port, title)
        await_count(db, WAITING, 1)
        # Both clients use fresh loopback HTTP connections. No peeking into
        # the server or altering a generated handler to control scheduling.
        start = perf_counter_ns()
        read = jobs.submit(timed, port, path, row)
        health = jobs.submit(timed, port, "/health")
        db.sql(f"SELECT pg_sleep({hold_ms / 1000:.3f})")
        releasing = perf_counter_ns()
        assert not write.done()
    assert write.result()[0] == 201
    results = {"lock_hold_ms": round((releasing - start) / 1e6, 3)}
    for name, future in (("read", read), ("health", health)):
        event = future.result()
        results[name + "_ms"] = round((event["end"] - event["start"]) / 1e6, 3)
        results[name + "_start_ms"] = round((event["start"] - start) / 1e6, 3)
        results[name + "_before_release"] = event["end"] < releasing
    return results


def summary(events, workers):
    selected = [row for row in events if row["workers"] == workers]
    result = {"workers": workers, "samples": len(selected)}
    for key in ("health", "read", "lock_hold"):
        values = sorted(row[key + "_ms"] for row in selected)
        for pct in (50, 95, 99):
            result[f"{key}_p{pct}_ms"] = values[math.ceil(len(values) * pct / 100) - 1]
        if key != "lock_hold":
            result[key + "_before_release"] = sum(row[key + "_before_release"] for row in selected)
    return result


def measure(app, rounds, samples, hold_ms):
    binary = app / "build" / app.name
    results = []
    with postgres() as db, ThreadPoolExecutor(max_workers=3) as jobs:
        version = db.sql("SHOW server_version")
        url = db.url + "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000"
        env = {"BLOOD_DATABASE_URL": url, "BLOOD_WORKERS": "4",
               "BLOOD_THREADS": "4", "BLOOD_MAX_IN_FLIGHT": "16"}
        assert "Applied 1 migrations." in startup(app, binary, env, "migrate", 0, db.password)
        db.sql("""CREATE FUNCTION delayed_book() RETURNS trigger AS $$
                  BEGIN
                    IF NEW.title <> 'Existing' THEN
                      PERFORM pg_advisory_xact_lock_shared(123);
                    END IF;
                    RETURN NEW;
                  END; $$ LANGUAGE plpgsql;
                  CREATE TRIGGER gated BEFORE INSERT ON books
                    FOR EACH ROW EXECUTE FUNCTION delayed_book()""")
        row = None
        for step in range(rounds):
            for workers in ((1, 2) if step % 2 == 0 else (2, 1)):
                settings = dict(env, BLOOD_DB_WORKERS=str(workers))
                config = startup(app, binary, settings, "config", 0, db.password)
                assert json.loads(config)["database_workers"] == workers
                with listener(app, binary, **settings) as port:
                    if row is None:
                        status, headers, body = create_book(port, "Existing")
                        assert status == 201
                        row = json.loads(body)
                        path = headers["Location"]
                    for index in range(samples + 1):
                        title = f"Queued {step} {workers} {index}"
                        event = trial(db, port, jobs, title, path, row, hold_ms)
                        await_count(db, CONNECTIONS, workers)
                        if index:
                            results.append({"round": step + 1, "workers": workers, **event})
                await_count(db, CONNECTIONS, 0)
        assert int(db.sql("SELECT COUNT(*) FROM books")) == 1 + 2 * rounds * (samples + 1)
    revision = json.loads((app / "eagle.json").read_text())["revision"]
    return {
        "framework_revision": revision,
        "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "blood": subprocess.check_output(["blood", "--version"], text=True).strip(),
        "platform": platform.platform(),
        "postgres": version,
        "rounds": rounds, "samples_per_round": samples, "hold_ms": hold_ms,
        "http_workers": 4, "max_in_flight": 16, "threads": 4,
        "summary": [summary(results, n) for n in (1, 2)], "events": results,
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
    if not 1 <= args.rounds <= 20 or not 1 <= args.samples <= 100 or not 10 <= args.hold_ms <= 2000:
        parser.error("use 1 to 20 rounds, 1 to 100 samples and 10 to 2000 ms per hold")
    with TemporaryDirectory() as scratch:
        app = create(Path(scratch), split=True, revision=args.rev)
        print(json.dumps(measure(app, args.rounds, args.samples, args.hold_ms), indent=2))
