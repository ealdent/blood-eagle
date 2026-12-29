"""Exercise generated versioned HTML regions through a normal HTTP client."""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from fresh import command, eagle, listener, request
from resources import Inputs


def create(root):
    eagle(root, "new", "office", "--workspace")
    project = root / "office"
    eagle(project, "gen.pulse", "Library", "Book", "books", "title", "--javascript")
    eagle(project, "gen.json", "Library", "Book", "books")
    eagle(project, "deps")
    return project


def negotiated_pages(port):
    for path, offered in (("/books", "html"), ("/api/books", "json"), ("/pulse/books", "html")):
        target = path + "?tag=a&tag=b&%5Fformat=" + offered + "&%61fter=0"
        status, headers, _ = request(port, "GET", target, headers={"Accept": "image/png"})
        assert status == 200 and offered in headers["Content-Type"], (target, status)
        assert request(port, "GET", target + "&after=1")[0] == 400
        assert request(port, "GET", target + "&_format=" + offered)[0] == 400
        assert request(port, "GET", target + "&other=%ff")[0] == 400
        assert request(port, "GET", path + "?_format=csv&after=bad")[0] == 406


def exercise(project, binary):
    with listener(project, binary, BLOOD_DB_PATH="pulse.sqlite3") as port:
        negotiated_pages(port)
        status, headers, page = request(port, "GET", "/pulse/books")
        assert status == 200 and b'data-live-key="empty"' in page
        assert b'/pulse/books/client.js' in page
        fields = Inputs(page).values
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        assert fields["version"] == "0" and len(fields["stream"]) == 24
        target = "/pulse/books/events"

        def event(payload, accept="application/json"):
            sent = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded", "Accept": accept}
            return request(port, "POST", target, urlencode(payload), sent)

        status, headers, script = request(port, "GET", "/pulse/books/client.js")
        assert status == 200 and "javascript" in headers["Content-Type"] and b"patch.changes" in script
        assert event({})[0] == 403
        created = request(port, "POST", "/api/books", '{"title":"Pulse <book>"}', {"Content-Type": "application/json"})
        assert created[0] == 201
        status, _, reply = event(fields)
        patch = json.loads(reply)
        assert status == 200 and (patch["base"], patch["version"], patch["reset"]) == (0, 1, False)
        assert patch["changes"]["remove"] == ["empty"]
        region, = patch["changes"]["write"]
        assert region["key"].startswith("record-") and "Pulse &lt;book&gt;" in region["markup"]
        status, _, stale = event(fields)
        assert status == 409 and json.loads(stale)["reset"]
        status, _, synced = event({**fields, "event": "sync", "version": "1"})
        assert status == 200 and not json.loads(synced)["changes"]["write"]
        status, _, same = event({**fields, "version": "1"})
        assert status == 200 and not json.loads(same)["changes"]["write"]
        assert event({**fields, "event": "close"})[0] == 204
        assert event(fields)[0] == 410
        assert event(fields, "text/html")[0] == 303
        if os.environ.get("EAGLE_BROWSER") == "1":
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".mjs"))],
                env=dict(os.environ, BLOOD_PORT=str(port)), timeout=60, check=True,
            )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp))
        binary = project / "server"
        command(project, "blood", "build", "office.main", "--dev", "-o", binary)
        exercise(project, binary)
        eagle(project, "test")
        print("Pulse mount, revision, stale client, synchronization and cleanup passed")
