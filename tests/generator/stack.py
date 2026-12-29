"""Build and run one generated application with all optional layers installed."""

from concurrent.futures import ThreadPoolExecutor, wait
import gzip
import zlib
from http.client import HTTPConnection
import json
from pathlib import Path
from select import select
from tempfile import TemporaryDirectory
import sqlite3
from threading import Event
from urllib.parse import urlencode

import extras
from fresh import command, describe, eagle, listener, request
import pulse
from resources import Inputs


def create(root):
    eagle(root, "new", "portal", "--workspace")
    project = root / "portal"
    eagle(project, "gen.assets")
    eagle(project, "gen.auth", "Accounts", "User", "users")
    eagle(project, "gen.presence", "Room")
    eagle(project, "gen.channel", "Feed")
    eagle(project, "gen.pulse", "Library", "Book", "books", "title", "--javascript")
    eagle(project, "gen.resource", "Library", "Book", "books")
    eagle(project, "gen.release")
    fixture = Path(__file__).with_name("revocation.blood.in")
    (project / "apps/portal/revocation_tests.blood").write_bytes(fixture.read_bytes())
    eagle(project, "deps")
    return project


def package(project):
    # Ensure an earlier release and a local settings file stay out of the new bundle.
    output = project / "build/release"
    output.mkdir(parents=True)
    (output / "prior.txt").write_text("keep separate")
    eagle(project, "release", code=2)
    assert (output / "prior.txt").read_text() == "keep separate"
    (output / "eagle.json").write_bytes((project / "eagle.json").read_bytes())
    public = project / "priv/static"
    (public / ".settings").write_text("local")
    (public / "prior.txt").write_text("stale")
    eagle(project, "digest")
    (public / "prior.txt").unlink()
    eagle(project, "release", "--zstd", "--deflate")
    backup, = (project / "build").glob("release-*.previous")
    assert (backup / "prior.txt").read_text() == "keep separate"
    assert not (output / "prior.txt").exists()
    assert not (output / "priv/static/.settings").exists()
    assert not list((output / "priv/static").glob("prior*"))
    return output


def blocked_write(project, port):
    """Keep SQLite busy while another bounded worker answers ordinary requests."""
    started = Event()

    def post():
        conn = HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            conn.request("POST", "/api/books", '{"title":"Busy"}', {"Content-Type": "application/json"})
            started.set()
            return conn.getresponse().status
        finally:
            conn.close()

    def mount():
        status, headers, page = request(port, "GET", "/pulse/books")
        assert status == 200
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        fields = Inputs(page).values

        def post_event(event):
            body = urlencode({**fields, "event": event})
            sent = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json"}
            return request(port, "POST", "/pulse/books/events", body, sent)[0]

        return post_event

    one, two = mount(), mount()
    with ThreadPoolExecutor(max_workers=2) as executor, sqlite3.connect(project / "stack.sqlite3") as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            pending = executor.submit(post)
            assert started.wait(timeout=2)
            assert not wait([pending], timeout=.05).done
            # This refresh waits behind the blocked write on the same SQL owner.
            refresh = executor.submit(one, "refresh")
            assert not wait([refresh], timeout=.05).done
            assert one("sync") == 503
            assert two("sync") == 200
            status, token, _ = extras.poll(port, "name=observer&token=null")
            assert status == 410 and token
            join = ["1", "1", "room:books", "phx_join", {}]
            assert extras.poll(port, "token=" + token, join)[0] == 200
            for target in ("/health", "/assets/app.css", "/users/log-in", "/assets"):
                assert request(port, "GET", target)[0] == 200
            assert not pending.done()
        finally:
            db.rollback()
        assert pending.result(timeout=5) == 201
        assert refresh.result(timeout=5) == 200


def saturated(project, binary):
    """Hold the only admission slot while the same listener handles a channel."""
    path = "saturation.sqlite3"
    with listener(project, binary, BLOOD_WORKERS="1", BLOOD_MAX_IN_FLIGHT="1",
                  BLOOD_DB_PATH=path) as port, sqlite3.connect(project / path) as db:
        writer = HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            # Warm the connection and confirm this route normally enters the worker.
            writer.request("GET", "/api/books")
            initial = writer.getresponse()
            assert initial.status == 200 and initial.read()
            db.execute("BEGIN IMMEDIATE")
            try:
                writer.request("POST", "/api/books", '{"title":"Waiting"}', {"Content-Type": "application/json"})
                assert not select([writer.sock], [], [], .1)[0]
                status, headers, _ = request(port, "GET", "/api/books")
                assert status == 503 and headers["Retry-After"] == "1", (status, headers)
                assert request(port, "GET", "/health")[2] == b"ok"
                assert request(port, "GET", "/missing")[0] == 404
                status, token, _ = extras.poll(port, "name=busy&token=null")
                assert status == 410 and token
                query = "token=" + token
                assert extras.poll(port, query, [None, "2", "phoenix", "heartbeat", {}])[0] == 200
                status, _, messages = extras.poll(port, query)
                assert status == 200 and len(messages) == 1
                assert messages[0][1:4] == ["2", "phoenix", "phx_reply"]
                assert messages[0][4]["status"] == "ok"
                assert request(port, "GET", "/assets/app.css")[0] == 503
            finally:
                db.rollback()
            done = writer.getresponse()
            assert done.status == 201 and done.read()
            status, _, items = request(port, "GET", "/api/books")
            assert status == 200 and b"Waiting" in items
        finally:
            writer.close()
    print("One occupied HTTP worker preserved inline health, routing errors and socket heartbeats")


def assets(project, binary):
    app = ["--app", binary]
    route = describe(project, "inspect", "GET", "/assets/app.css", *app)
    assert not route["inline_handler"] and route["handler"] == "assets.file"
    public = project / "priv/static"
    manifest = json.loads((public / "cache_manifest.json").read_text())
    css = manifest["latest"]["app.css"]
    image = manifest["latest"]["mark.svg"]
    assert len(manifest["digests"]) == 2
    with listener(project, binary, via_cli=True, BLOOD_WORKERS="4",
                  BLOOD_MAX_IN_FLIGHT="16", BLOOD_DB_PATH="stack.sqlite3") as port:
        status, headers, page = request(port, "GET", "/assets")
        target = "/assets/" + css + "?vsn=d"
        assert status == 200 and target.encode() in page
        assert request(port, "GET", "/assets/cache_manifest.json")[0] == 404
        status, headers, body = request(port, "GET", target, headers={"Accept-Encoding": "gzip"})
        assert status == 200 and "immutable" in headers["Cache-Control"]
        assert headers["Content-Encoding"] == "gzip"
        assert gzip.decompress(body) == (public / css).read_bytes()
        assert image.encode() in gzip.decompress(body)
        status, headers, body = request(port, "GET", target, headers={"Accept-Encoding": "gzip;q=0.2,deflate"})
        assert status == 200 and headers["Content-Encoding"] == "deflate"
        assert zlib.decompress(body) == (public / css).read_bytes()
        status, headers, body = request(port, "GET", target, headers={"Accept-Encoding": "gzip,zstd"})
        assert status == 200 and headers["Content-Encoding"] == "zstd"
        assert body == (public / (css + ".eagle-zstd")).read_bytes()
        assert request(port, "GET", "/assets/" + css + ".eagle-zstd")[0] == 404
        status, headers, body = request(port, "GET", "/assets/" + image, headers={"Range": "bytes=0-5"})
        assert status == 206 and body == (public / image).read_bytes()[:6]
        assert request(port, "GET", "/health")[2] == b"ok"
        assert request(port, "GET", "/books")[0] == 200
        assert request(port, "GET", "/users/log-in")[0] == 200
        blocked_write(project, port)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp))
        command(project, "blood", "check", "--all-errors")
        eagle(project, "test")
        output = package(project)
        binary = output / "portal"
        saturated(output, binary)
        assets(output, binary)
        extras.exercise(output, binary)
        pulse.exercise(output, binary)
        print("Fresh combined release passed account, channel, presence, resource, pulse and static checks")
