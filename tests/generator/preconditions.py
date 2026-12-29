"""Test generated conditional JSON handlers and competing writes on a real listener."""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier

from fresh import HOST, describe, eagle, listener, request


def repeated(port, method, path, name, *values, body=None):
    conn = HTTPConnection(HOST, port, timeout=10)
    try:
        conn.putrequest(method, path)
        for value in values:
            conn.putheader(name, value)
        if body:
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def build(folder, revision):
    flags = ["--rev", revision] if revision else []
    eagle(folder, "new", "library", "--typed", "--binary-id", "--split", *flags)
    app = folder / "library"
    for command in ["gen.pulse", "gen.html", "gen.context"]:
        eagle(app, command, "Shelf", "Book", "books", "title", "--conditional", code=2)
    eagle(app, "gen.resource", "Shelf", "Book", "books", "title", "internal:redact:optional", "--conditional")
    eagle(app, "gen.json", "Shelf", "Note", "notes", "body")
    output = app / "apps/library"
    assert "controller.preconditions" in (output / "books_json.blood").read_text()
    assert "controller.preconditions" not in (output / "books_html.blood").read_text()
    assert "controller.preconditions" not in (output / "notes_json.blood").read_text()
    # An existing JSON handler is owned by its author.
    eagle(app, "gen.resource", "Shelf", "Note", "notes", "--conditional", code=2)
    assert not (output / "notes_html.blood").exists()
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    eagle(app, "build", "--frozen")
    binary = app / "build/library"
    paths = describe(app, "openapi", "--app", binary)["paths"]
    for verb in ("get", "put", "patch", "delete"):
        headers = {item["name"]: item["required"] for item in paths["/api/books/{id}"][verb]["parameters"]
                   if item["in"] == "header"}
        assert headers == {"If-Match": verb != "get", "If-None-Match": False}, headers
    return app, binary


def exercise(port):
    media = {"Content-Type": "application/json"}
    status, headers, body = request(port, "POST", "/api/books", '{"title":"Before","internal":"hidden test marker"}', media)
    assert status == 201 and json.loads(body)["version"] == 1
    assert "internal" not in json.loads(body)
    path = headers["Location"]
    visible = request(port, "GET", path)
    assert visible[0] == 200 and json.loads(visible[2]) == json.loads(body)
    tag = headers["ETag"]
    weak = "W/" + tag
    for condition in ("*", tag, weak, f'"other,edition", {weak}'):
        for method in ("GET", "HEAD"):
            status, response, content = request(port, method, path, headers={"If-None-Match": condition})
            assert status == 304 and not content and response["ETag"] == tag
            assert "Accept" in response["Vary"]
    assert repeated(port, "GET", path, "If-None-Match", '"other"', weak)[0] == 304
    assert repeated(port, "GET", path, "If-None-Match", tag, "*")[0] == 400
    assert request(port, "GET", path, headers={"If-Match": weak, "If-None-Match": "*"})[0] == 412
    assert request(port, "GET", path, headers={"If-Match": "*"})[0] == 200
    for method in ["PATCH", "PUT", "DELETE"]:
        for condition, expected in (({}, 428), ({"If-Match": "*"}, 428), ({"If-Match": weak}, 412),
                                    ({"If-Match": tag + ", bad"}, 400), ({"If-Match": tag, "If-None-Match": weak}, 412)):
            assert request(port, method, path, '{"title":"Rejected"}', {**media, **condition})[0] == expected
    status, changed, body = repeated(port, "PATCH", path, "If-Match", '"other"', tag,
                                     body=b'{"title":"Accepted"}')
    assert status == 200 and json.loads(body)["version"] == 2
    assert changed["ETag"] != tag
    # A database version comparison also protects the gap after HTTP
    # validation. Exactly one simultaneous write using the same tag wins.
    gate = Barrier(4)

    def race(index):
        gate.wait(timeout=10)
        condition = f'"earlier", {changed["ETag"]}'
        return request(port, "PATCH", path, json.dumps({"title": f"Write {index}"}),
                       {**media, "If-Match": condition})[0]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(race, range(4))) == [200, 412, 412, 412]
    status, final, body = request(port, "GET", path)
    assert status == 200 and json.loads(body)["version"] == 3
    assert request(port, "DELETE", path, headers={"If-Match": final["ETag"]})[0] == 204
    assert request(port, "GET", path, headers={"If-None-Match": "*"})[0] == 404


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as scratch:
        application, server = build(Path(scratch), revision)
        with listener(application, server, BLOOD_SESSION_KEY=eagle(application, "gen.secret").strip(),
                      BLOOD_WORKERS="4", BLOOD_MAX_IN_FLIGHT="16") as address:
            exercise(address)
        print("Verified generated conditional requests, typed route contracts and competing updates")
