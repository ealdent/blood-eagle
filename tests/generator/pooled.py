"""Exercise real generated PostgreSQL worker limits using a database lock."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fresh import eagle, listener, request
from postgres import postgres, startup


def create(root, split, revision=None):
    for args in (["--library", "--db-workers", "1"],
                 ["--database", "postgres", "--db-workers"],
                 ["--database", "postgres", "--db-workers", "abc"],
                 ["--database", "postgres", "--db-workers", "0"],
                 ["--database", "postgres", "--db-workers", "17"],
                 ["--database", "postgres", "--db-workers", "2", "--db-workers", "1"],
                 ["--database", "postgres", "--library", "--db-workers", "2"]):
        eagle(root, "new", "bad", *args, code=2)
        assert not (root / "bad").exists()
    flags = ["--split", "--binary-id"] if split else []
    if revision:
        flags += ["--rev", revision]
    eagle(root, "new", "shelf", "--database", "postgres", "--db-workers", "2", *flags)
    app = root / "shelf"
    eagle(app, "gen.json", "Library", "Book", "books", "title:unique")
    assert json.loads((app / "eagle.json").read_text())["database_workers"] == 2
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    eagle(app, "build", "--frozen")
    return app


def await_count(db, query, expect):
    deadline = monotonic() + 5
    while True:
        n = int(db.sql("SELECT COUNT(*) FROM " + query))
        if n == expect:
            return
        assert monotonic() < deadline, (n, expect, query)
        sleep(.025)


@contextmanager
def lock(db):
    # A separate local psql session owns the gate. Connection credentials
    # are never placed on a command line. Exit also releases the gate.
    with subprocess.Popen(db.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as gate:
        gate.stdin.write("SELECT pg_advisory_lock(123);\n")
        gate.stdin.flush()
        try:
            await_count(db, "pg_locks WHERE locktype='advisory' AND objid=123 AND granted", 1)
            yield
        finally:
            gate.communicate("SELECT pg_advisory_unlock(123);\n", timeout=5)
            assert gate.returncode == 0


WAITING = "pg_locks WHERE locktype='advisory' AND objid=123 AND NOT granted"
CONNECTIONS = "pg_stat_activity WHERE application_name='shelf'"


def create_book(port, name):
    return request(port, "POST", "/api/books", json.dumps({"title": name}),
                   {"Content-Type": "application/json"}, timeout=18)


def serve(app, binary, db, env, workers):
    config = json.loads(startup(app, binary, env, "config", 0, db.password))
    assert config["database_workers"] == workers
    with listener(app, binary, **env) as port, ThreadPoolExecutor(max_workers=4) as clients:
        with lock(db):
            first = clients.submit(create_book, port, f"Blocked {workers}a")
            await_count(db, WAITING, 1)
            if workers == 2:
                # A read completes while the write is still waiting on PG.
                assert request(port, "GET", "/api/books")[0] == 200
                assert not first.done()
            second = clients.submit(create_book, port, f"Blocked {workers}b")
            await_count(db, WAITING, workers)
            third = clients.submit(create_book, port, f"Blocked {workers}c")
            # HTTP still has a free worker while the database is at the cap.
            assert request(port, "GET", "/health")[0] == 200
            await_count(db, CONNECTIONS, workers)
            assert all(not item.done() for item in (first, second, third))
        for item in (first, second, third):
            assert item.result()[0] == 201
        # Parallel writers still rely on database uniqueness.
        inserts = [clients.submit(create_book, port, f"Same {workers}") for _ in range(2)]
        assert sorted(item.result()[0] for item in inserts) == [201, 422]
    await_count(db, CONNECTIONS, 0)


def exercise(app):
    binary = app / "build" / app.name
    with postgres() as db:
        # Give the test gate more time on machines with heavily shared CPUs.
        url = db.url + "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000"
        env = {"BLOOD_DATABASE_URL": url, "BLOOD_WORKERS": "4", "BLOOD_THREADS": "4", "BLOOD_MAX_IN_FLIGHT": "16"}
        for invalid in ("0", "3", "many", ""):
            message = startup(app, binary, dict(env, BLOOD_DB_WORKERS=invalid), "config", 2, db.password)
            assert "BLOOD_DB_WORKERS" in message
        assert "Applied 1 migrations." in startup(app, binary, env, "migrate", 0, db.password)
        db.sql("""CREATE FUNCTION wait_title() RETURNS trigger AS $$
                  BEGIN
                    IF NEW.title LIKE 'Blocked%' THEN
                      PERFORM pg_advisory_xact_lock_shared(123);
                    END IF;
                    RETURN NEW;
                  END; $$ LANGUAGE plpgsql;
                  CREATE TRIGGER hold_before_insert BEFORE INSERT ON books
                    FOR EACH ROW EXECUTE FUNCTION wait_title()""")
        serve(app, binary, db, env, 2)
        serve(app, binary, db, dict(env, BLOOD_DB_WORKERS="1"), 1)
        assert db.sql("SELECT COUNT(*) FROM books") == "8"


if __name__ == "__main__":
    for split in (True, False) if "--both" in sys.argv else (True,):
        with TemporaryDirectory() as scratch:
            revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
            exercise(create(Path(scratch), split, revision))
            print("Verified bounded PostgreSQL owners", "split UUID" if split else "standalone integer")
