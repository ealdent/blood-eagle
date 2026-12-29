"""Exercise prefixed API, HTML, and pulse resources on a real listener."""

from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from fresh import command, describe, eagle, listener, request
from resources import Inputs


WEB = "/studio/reading_room"
HTML = WEB + "/books"
LIVE = WEB + "/pulse/books"
API = "/api/v2" + HTML


def create(root, rev=None):
    pin = ["--rev", rev] if rev else []
    for args in [
        ["--api-prefix", "//site"],
        ["--api-prefix", "/v1/"],
        ["--api-prefix", "/v1", "--api-prefix", "/v2"],
        ["--api-prefix", "/v2", "--library"],
    ]:
        eagle(root, "new", "bad", *args, code=2)
        assert not (root / "bad").exists()
    eagle(root, "new", "office", "--workspace", "--typed", "--api-prefix", "/api/v2", *pin)
    app = root / "office"
    eagle(app, "gen.json", "Library", "Book", "books", "title", "--web", "Studio.ReadingRoom")
    manifest = app / "eagle.json"
    api = app / "apps/office/books_json.blood"
    before = manifest.read_bytes(), api.read_bytes()
    for args in [
        ["gen.resource", "Library", "Book", "books", "--api-prefix", "/other"],
        ["gen.resource", "Library", "Book", "books", "--web", "Elsewhere"],
        ["gen.html", "Library", "Book", "books", "--web", "/api/v2/studio/reading_room"],
        ["gen.context", "Library", "Note", "notes", "title", "--web", "Studio"],
        ["gen.pulse", "Library", "Book", "books", "--web", "Bad."],
        ["gen.pulse", "Library", "Book", "books", "--web", "/{key}"],
        ["gen.pulse", "Library", "Book", "books", "--web", "Editor", "--web", "Staff"],
    ]:
        eagle(app, *args, code=2)
        assert (manifest.read_bytes(), api.read_bytes()) == before
    eagle(app, "gen.resource", "Library", "Book", "books")
    assert api.read_bytes() == before[1]
    eagle(app, "gen.pulse", "Library", "Book", "books", "--web", "Other", code=2)
    eagle(app, "gen.pulse", "Library", "Book", "books", "--javascript")
    eagle(app, "gen.json", "Reports", "Archive", "archives", "title",
          "--api-prefix", "/v1", "--web", "/public-data")
    eagle(app, "gen.json", "Reports", "Article", "articles", "title", "--api-prefix", "/")
    state = json.loads(manifest.read_bytes())
    assert state["api_prefix"] == "/api/v2"
    paths = [f["web_prefix"] for f in state["features"] if f["model"] == "Book" and "web_prefix" in f]
    assert paths == [WEB, WEB, WEB]
    eagle(app, "deps")
    return app


def exercise(app, binary):
    opts = ["--app", binary]
    report = describe(app, "routes", "--check", *opts)
    assert report["checked"] == report["verified"] == 32 and not report["errors"] and not report["warnings"]
    row = describe(app, "inspect", "PATCH", API + "/27", *opts)
    assert row["handler"] == "books.update" and row["source"] == "apps/office/books_json.blood"
    assert any(trace["symbol"] == "BookJsonRoute.to_path" for trace in row["sources"])
    doc = describe(app, "openapi", *opts)
    for target in [API, "/v1/public-data/archives", "/articles"]:
        assert "201" in doc["paths"][target]["post"]["responses"]
    assert "patch" in doc["paths"][API + "/{id}"]
    assert "/api/books" not in doc["paths"] and "BookInput" in doc["components"]["schemas"]
    with listener(app, binary) as port:
        for missing in ["/api/books", "/books", "/pulse/books", "/api/v2/books", "/api/v2/archives"]:
            assert request(port, "GET", missing)[0] == 404
        for target in [API, "/v1/public-data/archives", "/articles"]:
            status, headers, body = request(port, "POST", target, '{"title":"Proof"}',
                                            {"Content-Type": "application/json"})
            assert status == 201 and headers["Location"] == f"{target}/{json.loads(body)['id']}"
        jar = SimpleCookie()

        def visit(path, fields=None, accept="text/html"):
            headers = {"Accept": accept, "Cookie": "; ".join(f"{k}={v.value}" for k, v in jar.items())}
            if fields is None:
                result = request(port, "GET", path, headers=headers)
            else:
                headers["Origin"] = f"http://127.0.0.1:{port}"
                headers["Content-Type"] = "application/x-www-form-urlencoded"
                result = request(port, "POST", path, urlencode(fields), headers)
            for cookie in result[1].get_all("Set-Cookie", []):
                jar.load(cookie)
            return result

        status, _, page = visit(HTML + "/new")
        assert status == 200 and f'action="{HTML}"'.encode() in page
        status, headers, _ = visit(HTML, {**Inputs(page).values, "book[title]": "Submitted"})
        target = headers["Location"]
        assert status == 303 and target == HTML + "/2"
        assert f'href="{target}/edit"'.encode() in visit(target)[2]
        assert f'action="{target}"'.encode() in visit(target + "/edit")[2]
        status, _, page = visit(LIVE)
        assert status == 200 and f'src="{LIVE}/client.js"'.encode() in page
        assert f'action="{LIVE}/events"'.encode() in page and f'href="{HTML}/new"'.encode() in page
        assert f'href="{target}"'.encode() in page
        fields = Inputs(page).values
        assert request(port, "GET", LIVE + "/client.js")[0] == 200
        patch = visit(LIVE + "/events", fields, "application/json")
        assert patch[0] == 200 and not json.loads(patch[2])["changes"]["write"]
        status, headers, _ = visit(LIVE + "/events", fields)
        assert status == 303 and headers["Location"] == LIVE + "?after=0"
        if os.environ.get("EAGLE_BROWSER") == "1":
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".mjs"))],
                env=dict(os.environ, BLOOD_PORT=str(port)), timeout=60, check=True,
            )


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        project = create(Path(temp))
        binary = project / "server"
        command(project, "blood", "build", "office.main", "--dev", "--all-errors", "-o", binary)
        exercise(project, binary)
        eagle(project, "test")
        print("Versioned API, links, HTML and pulse namespaces passed")
