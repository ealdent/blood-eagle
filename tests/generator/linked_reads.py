"""Verify generated disconnect-aware reads and writes against separate stores."""

from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fields import User
from fresh import HOST, command, describe, eagle, request
from pooled import CONNECTIONS, await_count, create_book
from postgres import postgres, startup

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chat"))
from listener import Client, assert_reply, join, poll


WAIT_MS = 3500
WAITING = CONNECTIONS + " AND wait_event_type='Lock'"


def options(root, revision):
    flags = ["--rev", revision] if revision else []
    for args in ([], ["--db-wait-ms", "0"], ["--db-wait-ms", "500", "--linked-reads"]):
        eagle(root, "new", "bad", "--linked-reads", *args, code=2)
        assert not (root / "bad").exists()
    assert "--linked-reads" in eagle(root, "help", "new")
    eagle(root, "new", "plain", "--db-wait-ms", "500", *flags)
    plain = root / "plain"
    eagle(plain, "gen.json", "Library", "Book", "books", "title")
    assert "linked_reads" not in json.loads((plain / "eagle.json").read_text())
    assert "endpoint.Client" not in (plain / "app.blood").read_text()
    assert "repo.call_while" not in (plain / "registry.blood").read_text()
    eagle(root, "new", "archive", "--workspace", "--library", "--linked-reads", "--db-wait-ms", "400", *flags)
    data = root / "archive"
    eagle(data, "gen.context", "Library", "Book", "books", "title")
    package = data / "pkg/archive"
    context = package / "library_books.blood"
    original = context.read_bytes()
    assert b"Option<std.tasks.CancelSource>" in original
    assert b"endpoint." not in original and b"http." not in original
    assert "repo.call_while" in (package / "registry.blood").read_text()
    eagle(data, "new.web", "catalog")
    eagle(data, "gen.json", "Library", "Book", "books")
    assert context.read_bytes() == original
    assert "archive.BookRepository(sender, watch)" in (data / "apps/catalog/registry.blood").read_text()


def create(root, revision=None, pg=False, linked=True, channels=False, max_worker_delay=None, route_workers=False):
    root.mkdir(exist_ok=True)
    flags = ["--rev", revision] if revision else []
    if pg:
        flags += ["--database", "postgres", "--split", "--binary-id", "--db-workers", "2"]
    if route_workers:
        flags.extend(["--route-workers", "1"])
    if max_worker_delay is not None:
        flags += ["--max-worker-delay-ms", str(max_worker_delay)]
    if linked:
        flags.append("--linked-reads")
    eagle(root, "new", "shelf", "--typed", "--db-wait-ms", str(WAIT_MS), *flags)
    app = root / "shelf"
    source = app / "apps/shelf" if pg else app
    data = app / "pkg/shelf_data" if pg else app
    manifest = app / "eagle.json"
    assert json.loads(manifest.read_text()).get("linked_reads", False) is linked
    assert "endpoint.Links.new()" not in (source / "registry.blood").read_text()
    if channels and not pg:
        # Start with sockets and no database. Add the first linked
        # resource later. Both orders must install the same adapter.
        eagle(app, "gen.presence", "Room")
        assert "channelhttp" in (source / "package.blood").read_text()
    eagle(app, "gen.logger")
    if pg:
        eagle(app, "gen.auth", "Accounts", "User", "users")
        eagle(app, "gen.json", "Team", "Draft", "drafts", "title", "--scope")
        eagle(app, "gen.json", "Library", "Author", "authors", "name")
        eagle(app, "gen.context", "Library", "Book", "books", "title:unique",
              "author_id:optional:references:authors", "--preload", "author_id")
        eagle(app, "gen.pulse", "Library", "Book", "books", "--labels", "author_id:name",
              "--forms", "--javascript")
        eagle(app, "gen.json", "Library", "Book", "books")
        eagle(app, "gen.release", "--docker")
        if channels:
            eagle(app, "gen.presence", "Room", "--scope", "--worker")
    else:
        eagle(app, "gen.json", "Library", "Book", "books", "title:unique")
    assert json.loads(manifest.read_text()).get("linked_reads", False) is linked
    assert describe(app, "doctor", "--json")["ok"]
    registry = (source / "registry.blood").read_text()
    expected = "endpoint.run_linked(" if pg else "endpoint.serve_linked_on_signals("
    if route_workers and not pg:
        expected = "keyed.serve_linked_on_signals("
    if channels:
        expected = "channelhttp.serve_linked_pools_on(" if route_workers else "channelhttp.serve_linked_site_on("
        assert "channelhttp" in (source / "package.blood").read_text()
    for text in ("let clients = endpoint.Links.new()", "defer clients.release()", "clients.watch(id)", "source.close()",
                 expected):
        assert (text in registry) is linked, text
    owner = (data / "registry.blood").read_text()
    assert ("repo.call_while<" in owner) is linked and "repo.call_for<" in owner
    if pg:
        assert "endpoint." not in owner and "http." not in owner
    return app


def build(app, linked=True):
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    binary = app / "server"
    command(app, "blood", "build", "shelf.main", "--dev", "--all-errors", "-o", binary)
    for method, path, watch in [("GET", "/api/books", True), ("POST", "/api/books", False)]:
        info = describe(app, "inspect", method, path, "--app", binary)
        assert ("read_slice" in json.dumps(info)) == (watch and linked)
    return binary


@contextmanager
def running(app, binary, *, workers=1, **env):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    settings = dict(os.environ, BLOOD_PORT=str(port), BLOOD_BIND=HOST, BLOOD_THREADS="4",
                    BLOOD_WORKERS=str(workers), BLOOD_MAX_IN_FLIGHT="8", **env)
    # Capture only the structured application events, never a connection URL.
    stream = app / "requests.log"
    with stream.open("wb") as sink, subprocess.Popen(
        [binary, "serve"], cwd=app, env=settings, stderr=sink, stdout=subprocess.DEVNULL,
    ) as proc:
        def events():
            result = []
            for line in stream.read_bytes().splitlines(keepends=True):
                if not line.endswith(b"\n"):
                    continue
                item = json.loads(line)
                fields = item.get("fields", {})
                if fields.get("method"):
                    result.append(dict(fields, event=item["msg"]))
            return result

        try:
            until = monotonic() + 15
            while proc.poll() is None and monotonic() < until:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(.01)
            else:
                raise AssertionError("generated listener failed to start")
            yield port, events
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                assert proc.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def completion(events, offset, timeout=1.5):
    until = monotonic() + timeout
    while monotonic() < until:
        rows = events()
        if len(rows) > offset:
            return rows[offset]
        sleep(.01)
    raise AssertionError(f"missing completion after {offset} events")


@contextmanager
def block_table(db):
    # The server SQL may finish after the HTTP worker is already free.
    with subprocess.Popen(db.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as owner:
        try:
            owner.stdin.write("BEGIN; LOCK TABLE books IN ACCESS EXCLUSIVE MODE; SELECT 'locked';\n")
            owner.stdin.flush()
            assert select.select([owner.stdout], [], [], 5)[0]
            assert owner.stdout.readline().strip() == "locked"
            yield
        finally:
            owner.communicate("ROLLBACK;\n", timeout=5)
            assert owner.returncode == 0


def basic(port):
    status, _, body = create_book(port, "On loan")
    assert status == 201
    book = json.loads(body)
    target = "/api/books/" + str(book["id"])
    assert json.loads(request(port, "GET", target)[2]) == book
    assert json.loads(request(port, "GET", "/api/books")[2])["entries"] == [book]
    assert request(port, "GET", "/")[0] == 200
    return target


def public_transports(port):
    with Client(port, "reader") as ws:
        assert set(join(ws)) == {"reader"}
        assert request(port, "GET", "/api/books")[0] == 200
        ws.send([None, "2", "phoenix", "heartbeat", {}])
        assert_reply(ws.receive(), "2")
        status, token, _ = poll(port, "name=shelf&token=null")
        assert status == 410
        query = "token=" + token
        assert poll(port, query, [None, "3", "phoenix", "heartbeat", {}])[0] == 200
        assert_reply(poll(port, query)[2][0], "3")


def private_transports(port, events, db, user, subject):
    # The browser and HTTP request share a server. They own independent
    # admissions. The socket's identity comes from the generated session.
    topic = "room:" + subject
    cookie = "; ".join(f"{name}={item.value}" for name, item in user.cookies.items())
    with Client(port, None, status=403):
        pass
    with Client(port, None, extra_headers=[("Cookie", cookie)]) as ws:
        assert set(join(ws, topic=topic)) == {subject}
        with block_table(db):
            with closing(HTTPConnection(HOST, port, timeout=5)) as reader:
                reader.request("GET", "/api/books")
                await_count(db, WAITING, 1)
                ws.send(["1", "2", topic, "message", {"body": "locked"}])
                assert_reply(ws.receive(), "2")
                assert ws.receive()[4] == {"body": "locked", "author": subject}
                assert request(port, "GET", "/health", timeout=1.5)[0] == 200
            # The single HTTP worker can now handle a new request. The
            # database owner still holds the lock wait until this scope ends.
            assert request(port, "GET", "/", timeout=1.5)[0] == 200
            assert db.sql("SELECT COUNT(*) FROM " + WAITING) == "1"
            ws.send([None, "3", "phoenix", "heartbeat", {}])
            assert_reply(ws.receive(), "3")
        assert request(port, "GET", "/api/books")[0] == 200
    until = monotonic() + 2
    while sum(event["status"] == 499 for event in events()) < 6:
        assert monotonic() < until
        sleep(.01)
    print("Scoped socket workers handled an event while SQL held the only HTTP worker")


def sqlite_reads(app, binary, channels=False):
    config = json.loads(command(app, binary, "config"))
    assert config["linked_reads"] and config["database_wait_ms"] == WAIT_MS
    with TemporaryDirectory() as root:
        with running(app, binary, BLOOD_DB_PATH=str(Path(root) / "test.sqlite")) as (port, events):
            basic(port)
            assert completion(events, 3)["worker_timed"]
            # A completed request retires its own identity without cancelling its successor.
            with closing(HTTPConnection(HOST, port, timeout=5)) as reader:
                reader.connect()
                sock = reader.sock
                for i in range(16):
                    method = "GET" if i % 2 else "HEAD"
                    reader.request(method, "/api/books")
                    response = reader.getresponse()
                    data = response.read()
                    assert response.status == 200 and (method == "HEAD") == (not data)
                    assert reader.sock is sock
            completion(events, 19)
            if channels:
                public_transports(port)
        assert [r["status"] for r in events()] == [201] + [200] * (20 if channels else 19)


def abandoned(port, events, db, path, method="GET"):
    with block_table(db):
        before = len(events())
        with closing(HTTPConnection(HOST, port, timeout=5)) as reader:
            if method == "HEAD":
                # Reuse an idle connection and verify retirement of the preceding identity.
                reader.request("GET", "/")
                warm = reader.getresponse()
                assert warm.status == 200 and warm.read()
                sock = reader.sock
                assert sock is not None and completion(events, before)["status"] == 200
                before += 1
            reader.request(method, path)
            if method == "HEAD":
                assert reader.sock is sock
            # Confirm admission and a real SQL wait before dropping this client.
            await_count(db, WAITING, 1)
            start = monotonic()
        lost = completion(events, before)
        elapsed = monotonic() - start
        assert lost["status"] == 499 and lost["stage"] == "storage.abandoned", lost
        assert lost["output_bytes"] == 0 and lost["worker_timed"]
        assert elapsed * 1000 < WAIT_MS
        # This route goes through the only HTTP worker, unlike /health.
        assert request(port, "GET", "/", timeout=1.5)[0] == 200
        assert completion(events, before + 1)["worker_timed"]
        assert db.sql("SELECT COUNT(*) FROM " + WAITING) == "1"
    assert request(port, "GET", path)[0] == 200
    completion(events, before + 2)
    return round(elapsed * 1000, 2)


def claimed(port, events, db):
    before = len(events())
    with block_table(db):
        with closing(HTTPConnection(HOST, port, timeout=5)) as writer:
            writer.request("POST", "/api/books", json.dumps({"title": "Still here"}),
                           {"Content-Type": "application/json"})
            await_count(db, WAITING, 1)
        # With the only worker still held by a write, inline health stays available.
        assert request(port, "GET", "/health", timeout=1.5)[0] == 200
        health = completion(events, before)
        assert health["route"] == "/health" and not health["worker_timed"]
    event = completion(events, before + 1)
    assert event["status"] == 201 and event["method"] == "POST", event
    assert db.sql("SELECT count(*) FROM books WHERE title='Still here'") == "1"


def queue_age(app, binary, db, env):
    # The web worker has already claimed one real SQL statement. A second
    # write stays buffered until the worker can check its age. A health
    # request on its own connection must still be served in the meantime.
    key = "BLOOD_MAX_WORKER_DELAY_MS"
    for invalid in ("60001", "missing"):
        startup(app, binary, {**env, key: invalid}, "config", 2, db.password)
    settings = {**env, key: "250"}
    report = json.loads(startup(app, binary, settings, "config.explain", 0, db.password))
    selected = [item for item in report["inputs"] if item["key"] == key]
    assert selected == [dict(key=key, source="environment", value=250, redacted=False)]
    with running(app, binary, **settings) as (port, events):
        with closing(HTTPConnection(HOST, port, timeout=6)) as first, \
             closing(HTTPConnection(HOST, port, timeout=6)) as stale:
            with block_table(db):
                first.request("POST", "/api/books", json.dumps({"title": "Started"}),
                              {"Content-Type": "application/json"})
                await_count(db, WAITING, 1)
                stale.request("POST", "/api/books", json.dumps({"title": "Expired"}),
                              {"Content-Type": "application/json"})
                assert request(port, "GET", "/health", timeout=1.5)[0] == 200
                sleep(.55)
                assert not select.select([stale.sock], [], [], 0)[0]
                if "BLOOD_ROUTE_MAX_IN_FLIGHT" in env:
                    status, headers, _ = request(port, "POST", "/api/books", json.dumps({"title": "Refused"}),
                                                 {"Content-Type": "application/json"}, timeout=1.5)
                    assert status == 503 and headers["Retry-After"] == "1"
                    assert not select.select([stale.sock], [], [], 0)[0]
            with first.getresponse() as result:
                assert result.status == 201
                result.read()
            with stale.getresponse() as result:
                assert result.status == 503
                assert result.getheader("Retry-After") == "1"
                assert result.getheader("Cache-Control") == "no-store"
                assert not result.getheader("X-Command-Outcome")
                result.read()
        assert db.sql("SELECT count(*) FROM books WHERE title='Started'") == "1"
        assert db.sql("SELECT count(*) FROM books WHERE title IN ('Expired', 'Refused')") == "0"
        assert create_book(port, "Recovered")[0] == 201
    # The listener drains the log on shutdown. A queued write can expire
    # without a request ID, while both dispatched writes must complete.
    posts = [row for row in events() if row["method"] == "POST"]
    assert [(row["event"], row["status"]) for row in posts] == [
        ("endpoint.stop", 201), ("endpoint.expired", 503), ("endpoint.stop", 201),
    ], posts
    started, expired, recovered = posts
    assert started["request_id"] != recovered["request_id"]
    assert expired == {
        "event": "endpoint.expired", "method": "POST", "route": "/api/books", "status": 503,
        "worker_delay_ms": expired["worker_delay_ms"], "limit_ms": 250, "retry_after_secs": 1,
    }
    assert expired["worker_delay_ms"] >= expired["limit_ms"]
    await_count(db, CONNECTIONS, 0)
    print("HTTP worker kept its active write, refused a stale write and admitted a new one")


def postgres_reads(app, binary, channels=False):
    with postgres() as db:
        options = "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000"
        mail = app / "mail"
        env = dict(BLOOD_DATABASE_URL=db.url + options, BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(),
                   BLOOD_MAIL_PATH=str(mail))
        config = json.loads(startup(app, binary, env, "config", 0, db.password))
        assert config["database_workers"] == 2 and config["max_worker_delay_ms"] == 0
        assert config["linked_reads"] and config["database_wait_ms"] == WAIT_MS
        if "route_workers" in config:
            assert config["route_workers"] == config["route_max_in_flight"] == 1
            env["BLOOD_ROUTE_MAX_IN_FLIGHT"] = "2"
        with running(app, binary, **env) as (port, events):
            target = basic(port)
            assert completion(events, 3)["worker_timed"]
            # Cover Find, List and the typed WithParents snapshot.
            elapsed = [abandoned(port, events, db, path) for path in [target, "/api/books", "/books"]]
            elapsed.append(abandoned(port, events, db, "/pulse/books"))
            elapsed.append(abandoned(port, events, db, "/api/books", method="HEAD"))
            claimed(port, events, db)
            # Staying connected must preserve the whole absolute budget.
            with block_table(db):
                start = monotonic()
                status, headers, _ = request(port, "GET", "/api/books", timeout=9)
                assert status == 504 and headers["X-Command-Outcome"] == "unconfirmed"
                assert WAIT_MS * .90 < (monotonic() - start) * 1000 < WAIT_MS * 2
            assert request(port, "GET", "/api/drafts")[0] == 401
            owner = User(port)
            subject = owner.sign_in("owner@example.test", mail)
            own, _ = owner.call("POST", "drafts", {"title": "Private"}, status=201)
            assert owner.call("GET", "drafts")[0]["entries"] == [own]
            other = User(port)
            other.sign_in("another@example.test", mail)
            assert other.call("GET", "drafts")[0]["entries"] == []
            if channels:
                private_transports(port, events, db, owner, subject)
        assert db.password not in (app / "requests.log").read_text()
        await_count(db, CONNECTIONS, 0)
        assert sum(row["status"] == 499 for row in events()) == (6 if channels else 5)
        print("Disconnected worker release in ms for show, index, parents, pulse mount and HEAD", elapsed)
        queue_age(app, binary, db, env)


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        options(root, revision)
        pg = "--postgres" in sys.argv
        channels = "--channels" in sys.argv
        app = create(root, revision, pg, channels=channels, max_worker_delay=0 if pg else None,
                     route_workers="--route-workers" in sys.argv)
        print("Verified explicit read policy, transport checks and library promotion")
        if "--check" in sys.argv:
            binary = build(app)
            (postgres_reads if pg else sqlite_reads)(app, binary, channels)
            eagle(app, "test")
            print("Verified generated reads and writes on", "PostgreSQL" if pg else "SQLite")
