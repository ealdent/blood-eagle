"""Verify that focused package commands and repeated builds select current code."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from fresh import describe, eagle, listener, request


def create(root):
    flags = ["--rev", sys.argv[sys.argv.index("--rev") + 1]] if "--rev" in sys.argv else []
    eagle(root, "new", "digestible", "--split", *flags)
    app = root / "digestible"
    eagle(app, "gen.resource", "Catalog", "Book", "books", "title:unique")
    return app


def locations(app, binary):
    args = ["inspect", "GET", "/api/books/4?ignored=secret", "--app", binary]
    plain = describe(app, *args)
    route_id = str(plain["id"])
    reverse = ["path", route_id, "--app", binary, "--param", "id=4",
               "--query", "q=two words", "--query", "q=a+b", "--fragment", "read now"]
    target = "/api/books/4?q=two%20words&q=a%2Bb#read%20now"
    assert eagle(app, *reverse).strip() == target
    checked = describe(app, *reverse, "--json")
    assert checked["path"] == target and checked["id"] == plain["id"]
    assert checked["handler"] == plain["handler"]
    assert describe(app, "inspect", "GET", target, "--app", binary) == plain
    eagle(app, "path", route_id, "--app", binary, code=2)
    eagle(app, "path", route_id, "--app", binary, "--param", "id=../unsafe", code=2)
    detail = describe(app, *args, "--locations")
    assert detail["route"] == plain and detail["test_args"] == ["blood", "test", "-k", "books"]
    assert [entry["stage"] for entry in detail["locations"]] == ["dispatch", "validation", "storage", "links"]
    for entry in detail["locations"]:
        assert entry["status"] == "located", entry
        source = (app / entry["file"]).read_text().splitlines()
        assert entry["symbol"] in source[entry["line"] - 1]
    first = detail["locations"][0]
    handler = app / first["file"]
    text = handler.read_text()
    try:
        handler.write_text("// private application note\n" + text)
        updated = describe(app, *args, "--locations")
        assert updated["locations"][0]["line"] == first["line"] + 1
        table = eagle(app, "routes", "--info", "/api/books/4", "--locations", "--table", "--app", binary)
        assert f"{first['file']}:{first['line'] + 1}" in table
        assert "private application note" not in table
        handler.write_text(text.replace("fn book_json(", "fn other("))
        stale = describe(app, *args, "--locations")
        assert stale["locations"][0]["status"] == "missing_symbol"
    finally:
        handler.write_text(text)
    page = describe(app, "inspect", "GET", "/", "--app", binary, "--locations")
    assert page["locations"][0]["file"] == "apps/digestible/app.blood"
    missing = describe(app, "inspect", "GET", "/missing", "--app", binary, "--locations")
    assert missing["route"]["status"] == 404 and missing["test_args"] == [] and missing["locations"] == []


def exercise(app):
    assert describe(app, "build", "--dry-run") == [
        "blood", "build", "digestible.main", "--dev", "-o", "./build/digestible",
    ]
    assert describe(app, "check", "--data", "--dry-run") == [
        "blood", "check", "pkg/digestible_data", "--all-errors",
    ]
    assert describe(app, "test", "--web", "--filter", "book title", "--dry-run") == [
        "blood", "test", "apps/digestible", "-k", "book title",
    ]
    assert not (app / "build").exists()
    for args in (["check", "--data", "--web"], ["test", "--filter", "--data"], ["build", "--web"]):
        eagle(app, *args, code=2)
    eagle(app, "deps")
    web = app / "apps" / "digestible" / "app.blood"
    original = web.read_text()
    web.write_text(original.replace("http.Response.ok", "http.Response.not_a_function"))
    try:
        eagle(app, "check", "--data", "--frozen")
        eagle(app, "check", "--web", "--frozen", code=1)
        assert "failed=0" in eagle(app, "test", "--data", "--filter", "Book validates", "--frozen")
    finally:
        web.write_text(original)
    eagle(app, "check", "--web", "--frozen")
    binary = app / "build" / "digestible"
    for label in ("Welcome", "Updated"):
        web.write_text(original.replace("Welcome to", label + " to"))
        start = monotonic()
        eagle(app, "build", "--frozen")
        print(f"{label} build {monotonic() - start:.3f}s")
        assert os.access(binary, os.X_OK)
        with listener(app, binary) as port:
            code, _, body = request(port, "GET", "/")
            assert code == 200 and body == f"{label} to digestible!\n".encode()
    locations(app, binary)
    routes = describe(app, "routes", "--check", "--app", binary)
    assert routes["verified"] == routes["checked"] and not routes["errors"]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(create(Path(tmp)))
        print("Checked package isolation, focused tests and repeated development builds")
