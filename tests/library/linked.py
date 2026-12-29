"""Show a client leaving while a library database operation is still blocked."""

from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace

sys.dont_write_bytecode = True
from cluster import postgres
from listener import HOST, forms, running
from postgres import create_book, hold, wait_for_locks


@contextmanager
def hold_table(db):
    with subprocess.Popen(db.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as owner:
        try:
            owner.stdin.write("BEGIN; LOCK TABLE books IN ACCESS EXCLUSIVE MODE; SELECT 'locked';\n")
            owner.stdin.flush()
            assert select.select([owner.stdout], [], [], 5)[0]
            assert owner.stdout.readline().strip() == "locked"
            yield
        finally:
            owner.communicate("ROLLBACK;\n", timeout=5)


def completion(client, offset, timeout):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        events = client.events()
        if len(events) > offset:
            return events[offset]
        assert client.process.poll() is None
        sleep(.005)
    raise AssertionError(f"missing completion after {offset} prior events")


def locked(db):
    # Outlast the application's 2.5 second read deadline. Confirm a real
    # PostgreSQL wait before dropping the corresponding HTTP client.
    options = "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000"
    config = SimpleNamespace(url=db.url + options, password=db.password)
    with running(config, linked=True, writers=2, readers=1, split=True, per_book=2) as client:
        book, path, tag = create_book(client, "Borrowed time")
        with hold_table(db):
            with closing(HTTPConnection(HOST, client.port, timeout=5)) as reader:
                reader.request("GET", path)
                wait_for_locks(db, [], count=1)
                start = monotonic()
            event = completion(client, 1, 1.5)
            elapsed = monotonic() - start
            assert event["status"] == 499 and event["stage"] == "storage.abandoned", event
            assert event["elapsed_ns"] < 2_500_000_000
            assert event["response_bytes"] == 0
            assert db.sql("SELECT count(*) FROM pg_stat_activity WHERE "
                          "application_name='blood-eagle-library' AND wait_event_type='Lock'") == "1"
            client.request("GET", "/", [302])
        raw, _ = client.request("GET", path, [200])
        assert json.loads(raw) == book
        # A write past the owner claim must continue to a definite result.
        before = len(client.events())
        with hold(db, book["id"]):
            with closing(HTTPConnection(HOST, client.port, timeout=5)) as writer:
                writer.request("PATCH", path, json.dumps({"year": 2007}),
                               {"Content-Type": "application/json", "If-Match": tag})
                wait_for_locks(db, [], count=1)
            client.request("GET", "/", [302])
        event = completion(client, before + 1, 5)
        assert event["status"] == 200 and event["method"] == "PATCH", event
        raw, _ = client.request("GET", path, [200])
        assert json.loads(raw) == {**book, "year": 2007, "version": 2}
        print(f"HTTP read stopped after {elapsed * 1000:.2f} ms while SQL still waited. "
              "A disconnected row update finished once.")
    assert db.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='blood-eagle-library'") == "0"


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        for split in (True, False):
            db = Path(root) / f"library-{split}.sqlite3"
            with running(db, linked=True, split=split, readers=int(split)) as client:
                forms(client)
                assert all(event["status"] != 499 for event in client.events())
        print("Linked browser forms passed under both SQLite queue layouts.")
    if "--postgres" in sys.argv:
        with postgres() as db:
            locked(db)
