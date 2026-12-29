"""Run the library contract and real row-lock contention on a temporary PostgreSQL server."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
import json
import select
import socket
import subprocess
import sys
from time import monotonic, sleep

sys.dont_write_bytecode = True
from cluster import postgres
from listener import BINARY, Client, HOST, database_env, exercise, running


def invalid_settings(db):
    env = database_env(db)
    for change in ({"BLOOD_LIBRARY_PATH": str(db.root / "unexpected.db")},
                   {"BLOOD_LIBRARY_POSTGRES": "invalid-" + db.password}):
        probe = subprocess.run([BINARY, "migrate"], timeout=10, text=True, capture_output=True,
                               env={**env, **change})
        assert probe.returncode == 2 and "BLOOD_LIBRARY_POSTGRES" in probe.stderr
        assert db.password not in probe.stderr + probe.stdout
        assert not (db.root / "unexpected.db").exists()
    for change in ({"BLOOD_LIBRARY_PER_BOOK": "8"}, {"BLOOD_LIBRARY_PER_BOOK": "-1"},
                   {"BLOOD_LIBRARY_PER_BOOK": "2", "BLOOD_LIBRARY_WRITERS": "1"},
                   {"BLOOD_LIBRARY_PER_BOOK": "2", "BLOOD_LIBRARY_WRITERS": "2", "BLOOD_LIBRARY_SPLIT": "false"}):
        probe = subprocess.run([BINARY, "migrate"], timeout=10, text=True, capture_output=True,
                               env={**env, **change})
        assert probe.returncode == 2 and "BLOOD_LIBRARY_PER_BOOK" in probe.stderr
        assert db.password not in probe.stderr + probe.stdout
    assert db.sql("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'") == "0"


def write(port, path, tag, year):
    raw, response = Client(port).request("PATCH", path, [200, 412], {"year": year}, {"If-Match": tag})
    return response.status, json.loads(raw)


@contextmanager
def hold(db, row_id):
    with subprocess.Popen(db.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as owner:
        try:
            owner.stdin.write(f"BEGIN; SELECT id FROM books WHERE id={row_id} FOR UPDATE;\n")
            owner.stdin.flush()
            assert select.select([owner.stdout], [], [], 5)[0]
            assert owner.stdout.readline().strip() == str(row_id)
            yield
        finally:
            owner.communicate("ROLLBACK;\n", timeout=5)


def wait_for_locks(db, pending, *, count=None):
    expected = len(pending) if count is None else count
    until = monotonic() + 3
    while db.sql("SELECT count(*) FROM pg_stat_activity WHERE "
                 "application_name='blood-eagle-library' AND wait_event_type='Lock'") != str(expected):
        assert not any(job.done() for job in pending) and monotonic() < until, "write did not reach the row lock"
        sleep(.01)


def create_book(client, title):
    raw, response = client.request("POST", "/api/books", [201],
                                   {"title": title, "author": "Wind", "year": 2000})
    return json.loads(raw), response.getheader("Location"), response.getheader("ETag")


def shared_receipts(db):
    path = "/api/books"
    value = dict(title="Shared receipt", author="Fir", year=2026)
    key = {"Idempotency-Key": "both-listeners"}

    def submit(port, data, header):
        body, response = Client(port).request("POST", path, [201, 409], data, header)
        return response.status, json.loads(body), response.getheader("Idempotency-Replayed")

    with running(db, writers=2) as left, running(db, writers=2) as right, ThreadPoolExecutor(max_workers=8) as pool:
        ports = [left.port, right.port] * 4
        jobs = [pool.submit(submit, port, value, key) for port in ports]
        replies = [job.result() for job in jobs]
        first = replies[0][1]
        assert all(code == 201 and saved == first for code, saved, _ in replies)
        assert sum(mark == "true" for _, _, mark in replies) == 7
        assert db.sql("SELECT COUNT(*) FROM books WHERE title='Shared receipt'") == "1"
        other = {"Idempotency-Key": "two-books-one-key"}
        jobs = [pool.submit(submit, port, {**value, "year": 1980 + i}, other)
                for i, port in enumerate((left.port, right.port))]
        assert sorted(job.result()[0] for job in jobs) == [201, 409]
        assert db.sql("SELECT COUNT(*) FROM books WHERE title='Shared receipt'") == "2"


def timed_create(db):
    # Leave the database write alive beyond the HTTP deadline, then retry
    # against a fresh process. The ordinary app defaults stop row waits sooner.
    from types import SimpleNamespace
    config = SimpleNamespace(password=db.password, url=db.url + "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000")
    path = "/api/books"
    value = dict(title="Delayed create", author="Pine", year=2005)
    other = {**value, "title": "Withdrawn create"}
    key = {"Idempotency-Key": "delayed"}
    later = {"Idempotency-Key": "withdrawn"}
    with running(config, writers=1, readers=1) as client, ThreadPoolExecutor(max_workers=2) as pool:
        with subprocess.Popen(db.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as owner:
            try:
                owner.stdin.write("BEGIN; LOCK TABLE books IN SHARE MODE; SELECT 1;\n")
                owner.stdin.flush()
                assert select.select([owner.stdout], [], [], 5)[0] and owner.stdout.readline().strip() == "1"
                first = pool.submit(Client(client.port).request, "POST", path, [504], value, key)
                wait_for_locks(db, [first])
                second = pool.submit(Client(client.port).request, "POST", path, [503], other, later)
                client.request("GET", path, [200])
                assert first.result(timeout=5)[1].getheader("X-Command-Outcome") == "unconfirmed"
                assert second.result(timeout=5)[1].getheader("X-Command-Outcome") == "not-started"
                assert db.sql("SELECT COUNT(*) FROM books WHERE author='Pine'") == "0"
                assert db.sql("SELECT COUNT(*) FROM eagle_receipts WHERE token IN ('delayed','withdrawn')") == "0"
            finally:
                owner.communicate("ROLLBACK;\n", timeout=5)
        # A following write to this single owner confirms the backlog drained.
        create_book(client, "Barrier")
        assert db.sql("SELECT COUNT(*) FROM books WHERE author='Pine'") == "1"
        assert db.sql("SELECT COUNT(*) FROM eagle_receipts WHERE token='withdrawn'") == "0"

    with running(db) as client:
        _, reply = client.request("POST", path, [201], value, key)
        assert reply.getheader("Idempotency-Replayed") == "true"
        assert db.sql("SELECT COUNT(*) FROM books WHERE author='Pine'") == "1"
        _, fresh = client.request("POST", path, [201], other, later)
        assert fresh.getheader("Idempotency-Replayed") is None
        assert db.sql("SELECT COUNT(*) FROM books WHERE author='Pine'") == "2"


def concurrent_writers(db):
    with running(db, readers=2, writers=2) as client, ThreadPoolExecutor(max_workers=2) as pool:
        held, path, tag = create_book(client, "Held")
        other, target, version = create_book(client, "Available")
        with hold(db, held["id"]):
            pending = pool.submit(write, client.port, path, tag, 2001)
            wait_for_locks(db, [pending])
            status, result = write(client.port, target, version, 2002)
            assert status == 200 and result == {**other, "year": 2002, "version": 2}
            raw, _ = client.request("GET", path, [200])
            assert json.loads(raw) == held and not pending.done()
            count = db.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='blood-eagle-library'")
            assert 2 <= int(count) <= 4
        assert pending.result(timeout=3) == (200, {**held, "version": 2, "year": 2001})
        # The same application now runs both overlapping transactions.
        opposite_edits(db, client, client, pool)
    assert db.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='blood-eagle-library'") == "0"
    with running(db, readers=0, writers=2) as client:
        raw, _ = client.request("GET", target, [200])
        assert json.loads(raw) == result


def contested(port, path, tag):
    """A queued stale update returns 412. Admission failure is a separate 503."""
    _, reply = Client(port).request("PATCH", path, [412, 503], {"year": 1998}, {"If-Match": tag})
    if reply.status == 503:
        assert reply.getheader("Retry-After") == "1"
    return reply.status


def keyed_writes(db, *, drain):
    with running(db, readers=2, writers=2, split=True, per_book=2) as client, ThreadPoolExecutor(max_workers=8) as pool:
        book, path, tag = create_book(client, "In demand")
        free, target, version = create_book(client, "Still available")
        other_spelling = f'/api/books/00{book["id"]}'
        with hold(db, book["id"]):
            first = pool.submit(write, client.port, path, tag, 2001)
            wait_for_locks(db, [first])
            edits = [pool.submit(contested, client.port, other_spelling, tag) for _ in range(7)]
            # With the first writer blocked, exactly one request may wait.
            finished = as_completed(edits, timeout=5)
            for _ in range(6):
                assert next(finished).result() == 503
            assert sum(job.done() for job in edits) == 6
            for verb, uri in (("DELETE", path), ("POST", path.removeprefix("/api"))):
                _, reply = client.request(verb, uri, [503], headers={"If-Match": tag})
                assert reply.getheader("Retry-After") == "1"
            # GET bypasses the per-book limit, including for the contested ID.
            current, _ = client.request("GET", path, [200])
            assert json.loads(current) == book
            assert write(client.port, target, version, 2002) == (200, {**free, "year": 2002, "version": 2})
            wait_for_locks(db, [first])
            if drain:
                client.begin_drain()
                until = monotonic() + 2
                while True:
                    try:
                        with socket.create_connection((HOST, client.port), timeout=.2):
                            pass
                    except ConnectionRefusedError:
                        break
                    except (ConnectionResetError, TimeoutError):
                        # An in-flight connect may be reset as the accept queue
                        # closes. Only a fresh refusal proves admission stopped.
                        pass
                    assert monotonic() < until, "no connection refusal during drain"
                    sleep(.01)
                assert client.process.poll() is None, "listener exited with a blocked write"
                assert not first.done() and sum(job.done() for job in edits) == 6
        assert first.result(timeout=4) == (200, {**book, "year": 2001, "version": 2})
        assert sorted(job.result(timeout=4) for job in edits) == [412] + [503] * 6
        if not drain:
            current, reply = client.request("GET", other_spelling, [200])
            assert json.loads(current)["version"] == 2
            assert write(client.port, path, reply.getheader("ETag"), 2003) == (
                200, {**book, "year": 2003, "version": 3})
    assert db.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='blood-eagle-library'") == "0"


def opposite_edits(db, first, second, pool):
    rows = []
    for title in ("East", "West"):
        rows.append(create_book(first, title)[0])

    def edit(port, order, year):
        data = {"books": [{**row, "year": year} for row in order]}
        body, res = Client(port).request("POST", "/api/books/batch/edit", [200, 409], data)
        if res.status == 200:
            assert json.loads(body) == {"updated": 2}
        return res.status, year

    # Both writers should take the lower id first. Force overlap by holding
    # the higher id while one submits in reverse order, then submit in order.
    with hold(db, rows[1]["id"]):
        pending = [pool.submit(edit, first.port, rows[::-1], 2001)]
        wait_for_locks(db, pending)
        pending.append(pool.submit(edit, second.port, rows, 2002))
        wait_for_locks(db, pending)
    replies = sorted(job.result(timeout=5) for job in pending)
    assert [code for code, year in replies] == [200, 409]
    for row in rows:
        raw, _ = second.request("GET", f"/api/books/{row['id']}", [200])
        assert json.loads(raw) == {**row, "version": 2, "year": replies[0][1]}


def locked_writer(db):
    with running(db, readers=2) as client, ThreadPoolExecutor(max_workers=2) as pool:
        initial, created = client.request("POST", "/api/books", [201],
                                          {"title": "Quiet", "author": "River", "year": 2000})
        path = created.getheader("Location")
        tag = created.getheader("ETag")
        row_id = int(json.loads(initial)["id"])
        with hold(db, row_id):
            pending = pool.submit(write, client.port, path, tag, 2001)
            wait_for_locks(db, [pending])
            raw, _ = client.request("GET", path, [200])
            assert json.loads(raw) == json.loads(initial) and not pending.done()
            assert db.sql("SELECT count(*) FROM pg_stat_activity WHERE "
                          "application_name='blood-eagle-library'") in ("2", "3")
        status, updated = pending.result(timeout=3)
        assert status == 200 and updated["version"] == 2 and updated["year"] == 2001
        # Two separate serving processes have separate repository owners.
        with running(db, readers=0) as other:
            _, response = other.request("GET", path, [200])
            tag = response.getheader("ETag")
            race = [pool.submit(write, port, path, tag, year)
                    for port, year in ((client.port, 2002), (other.port, 2003))]
            replies = [f.result(timeout=4) for f in race]
            assert sorted(code for code, _ in replies) == [200, 412]
            winner = next(row for code, row in replies if code == 200)
            assert winner["version"] == 3
            assert db.sql(f"SELECT year, version FROM books WHERE id={row_id}") == f"{winner['year']}|3"
            opposite_edits(db, client, other, pool)
    assert db.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='blood-eagle-library'") == "0"


if __name__ == "__main__":
    with postgres() as db:
        invalid_settings(db)
        exercise(db)
        shared_receipts(db)
        timed_create(db)
        locked_writer(db)
        concurrent_writers(db)
        keyed_writes(db, drain=False)
        keyed_writes(db, drain=True)
    print("Passed PostgreSQL forms, JSON, migrations, retry keys, reply deadlines, restart, read isolation, independent writes, per-book admission, drain and cross-process edit checks.")
