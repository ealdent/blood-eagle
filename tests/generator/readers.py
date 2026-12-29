"""Observe a generated SQLite read during an externally held write lock."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from fresh import command, eagle, listener, request


def create(root, revision=None):
    extra = ["--rev", revision] if revision else []
    eagle(root, "new", "shelf", "--database", "sqlite", "--db-workers", "2", "--db-wait-ms", "300", *extra)
    app = root / "shelf"
    eagle(app, "gen.json", "Library", "Book", "books", "title:unique")
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    eagle(app, "build", "--frozen")
    return app


def serve(app, binary, path, workers):
    settings = {"BLOOD_DB_PATH": str(path), "BLOOD_DB_WORKERS": str(workers),
                "BLOOD_THREADS": "4", "BLOOD_WORKERS": "4", "BLOOD_MAX_IN_FLIGHT": "16"}
    config = json.loads(command(app, binary, "config", **settings))
    assert (config["database_workers"], config["database_wait_ms"]) == (workers, 300)
    title = f"Locked {workers}"
    with listener(app, binary, **settings) as port:
        with closing(sqlite3.connect(path)) as gate:
            assert gate.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
            gate.execute("BEGIN IMMEDIATE")
            try:
                status, headers, _ = request(port, "POST", "/api/books", json.dumps({"title": title}),
                                              {"Content-Type": "application/json"})
                assert status == 504 and headers["X-Command-Outcome"] == "unconfirmed"
                # The first owner has claimed the command. Its write still
                # waits for this lock. A second owner can use the WAL reader.
                status, headers, body = request(port, "GET", "/api/books")
                if workers == 1:
                    assert status == 503 and headers["X-Command-Outcome"] == "not-started"
                else:
                    assert status == 200 and title not in body.decode()
                assert request(port, "GET", "/health")[0] == 200
                assert gate.execute("SELECT COUNT(*) FROM books WHERE title=?", (title,)).fetchone() == (0,)
            finally:
                gate.rollback()
    # Termination drains the database queue and joins claimed work.
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM books WHERE title=?", (title,)).fetchone() == (1,)


if __name__ == "__main__":
    if sys.platform not in ("linux", "darwin"):
        raise SystemExit("This test requires the Linux or macOS WAL reader backend")
    with TemporaryDirectory() as scratch:
        revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
        app = create(Path(scratch), revision)
        binary = app / "build" / "shelf"
        path = app / "test.sqlite3"
        command(app, binary, "migrate", BLOOD_DB_PATH=str(path))
        serve(app, binary, path, workers=1)
        serve(app, binary, path, workers=2)
        print("Verified SQLite reads during a held write and shutdown of claimed commands")
