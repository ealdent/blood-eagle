"""Generated repository deadlines must not silently cancel a claimed write."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fields import User
from fresh import eagle, listener, request
from pooled import CONNECTIONS, WAITING, await_count, create_book, lock
from postgres import postgres, startup


def create(root, revision=None):
    for args in ([], ["0"], ["60001"], ["-1"], ["many"], ["3", "--db-wait-ms", "2"]):
        eagle(root, "new", "bad", "--db-wait-ms", *args, code=2)
        assert not (root / "bad").exists()
    extra = ["--rev", revision] if revision else []
    eagle(root, "new", "shelf", "--database", "postgres", "--split", "--typed",
          "--db-workers", "2", "--db-wait-ms", "700", *extra)
    app = root / "shelf"
    eagle(app, "gen.resource", "Library", "Book", "books", "title:unique")
    eagle(app, "gen.pulse", "Library", "Book", "books")
    eagle(app, "gen.json", "Library", "Invoice", "invoices", "book_id:references:books",
          "amount:decimal", "details:map", "tokens:map:redact", "tags:array:string",
          "photo:binary", "sent_at:utc_datetime_usec", "--timestamps")
    assert json.loads((app / "eagle.json").read_text())["database_wait_ms"] == 700
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    eagle(app, "build", "--frozen")
    return app


def exercise(app):
    binary = app / "build" / app.name
    with postgres() as db:
        url = db.url + "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000"
        env = {"BLOOD_DATABASE_URL": url, "BLOOD_WORKERS": "4", "BLOOD_THREADS": "4",
               "BLOOD_SESSION_KEY": eagle(app, "gen.secret").strip()}
        config = json.loads(startup(app, binary, env, "config", 0, db.password))
        assert config["database_wait_ms"] == 700
        assert config["database_workers"] == 2
        assert "Applied 2 migrations." in startup(app, binary, env, "migrate", 0, db.password)
        db.sql("""CREATE FUNCTION wait_claimed() RETURNS trigger AS $$
                  BEGIN
                    IF NEW.title = 'Claimed' THEN
                      PERFORM pg_advisory_xact_lock_shared(123);
                    END IF;
                    RETURN NEW;
                  END; $$ LANGUAGE plpgsql;
                  CREATE TRIGGER hold_first BEFORE INSERT ON books
                    FOR EACH ROW EXECUTE FUNCTION wait_claimed()""")
        with listener(app, binary, **dict(env, BLOOD_DB_WORKERS="1")) as port:
            with lock(db):
                # The SQL has begun. The worker keeps the connection after this timeout.
                status, headers, _ = create_book(port, "Claimed")
                assert status == 504 and headers["X-Command-Outcome"] == "unconfirmed"
                await_count(db, WAITING, 1)
                assert db.sql("SELECT COUNT(*) FROM books") == "0"
                # A second write times out before the worker can start it.
                status, headers, _ = create_book(port, "Withdrawn")
                assert status == 503 and headers["X-Command-Outcome"] == "not-started"
                assert request(port, "GET", "/health")[0] == 200
                await_count(db, CONNECTIONS, 1)
            await_count(db, "books WHERE title='Claimed'", 1)
            status, _, body = create_book(port, "After")
            assert status == 201
            book_id = json.loads(body)["id"]
            assert db.sql("SELECT title FROM books ORDER BY id") == "Claimed\nAfter"
        await_count(db, CONNECTIONS, 0)
        with listener(app, binary, **env) as port:
            assert request(port, "GET", "/api/books")[0] == 200
            assert db.sql("SELECT COUNT(*) FROM books WHERE title='Withdrawn'") == "0"
            # Exercise the shared provider after restart with a richer
            # command and a reference to the first owner's committed data.
            user = User(port)
            details = {"count": 2**53 + 1, "meta": [True, {"kind": None}]}
            data = {"book_id": book_id, "amount": "+002.04000", "details": details,
                    "tokens": {"sensitive": "hidden"}, "tags": ["A", "B"], "photo": "AQI=",
                    "sent_at": "2024-02-29T17:00:00.123+02:00"}
            item, tag = user.call("POST", "invoices", data, status=201)
            assert "tokens" not in item and item["details"] == details
            assert item["amount"] == "2.04" and item["photo"] == "AQI="
            assert item["sent_at"] == "2024-02-29T15:00:00.123000Z"
            assert item["inserted_at"] == item["updated_at"]
            path = f"invoices/{item['id']}"
            changed, latest = user.call("PATCH", path, {"amount": "7.5"}, tag=tag)
            assert changed["details"] == details and changed["tags"] == data["tags"]
            assert changed["amount"] == "7.5" and changed["version"] == 2
            assert user.call("GET", path) == (changed, latest)


if __name__ == "__main__":
    with TemporaryDirectory() as scratch:
        revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
        exercise(create(Path(scratch), revision))
    print("Verified claimed versus withdrawn database commands across HTTP and restart")
