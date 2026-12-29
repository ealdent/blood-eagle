"""Generate selected JSON endpoints and verify public paths, writes and typed contracts."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import command, describe, eagle, listener, request

KEY = "018f3c77-253c-7441-92e1-264171580006"


def create(root):
    flags = ["--rev", sys.argv[sys.argv.index("--rev") + 1]] if "--rev" in sys.argv else []
    if "--postgres" in sys.argv:
        flags.extend(["--database", "postgres"])
    eagle(root, "new", "catalog", "--typed", "--split", "--binary-id", *flags)
    app = root / "catalog"
    request_args = ["Shelf", "Book", "books", "title", "internal:redact:optional"]
    before = (app / "eagle.json").read_bytes()
    for args in [
        ["--only", ""], ["--only", "index,show,show"], ["--only", "patch"], ["--only", "new"],
        ["--except", "show,create,index,delete,update"], ["--only", "show", "--except", "delete"],
        ["--except"], ["--only", "show,unknown"], ["--only", "create", "--conditional"],
    ]:
        eagle(app, "gen.json", *request_args, *args, code=2)
    for verb in ["gen.pulse", "gen.context"]:
        eagle(app, verb, *request_args, "--only", "index", code=2)
    eagle(app, "gen.resource", *request_args, "--only", "delete", code=2)
    eagle(app, "gen.resource", *request_args, "--only", "create", "--conditional", code=2)
    shared = describe(app, "plan", "--source", "gen.resource", *request_args, "--only", "index,show", "--conditional")
    declarations = json.loads(next(f["source"] for f in shared["files"] if f["path"] == "eagle.json"))
    pair = [f for f in declarations["features"] if f["kind"] in ("html", "json")]
    assert len(pair) == 2 and all(f["actions"] == ["index", "show"] for f in pair)
    assert (app / "eagle.json").read_bytes() == before
    # Exercise early, middle and terminal holes in the standard route IDs.
    eagle(app, "gen.json", *request_args, "--only", "show,index", "--conditional")
    eagle(app, "gen.json", "Shelf", "Draft", "drafts", "title", "--only", "create")
    eagle(app, "gen.json", "Shelf", "Note", "notes", "title", "--except", "show,delete")
    eagle(app, "gen.json", "Shelf", "Page", "pages", "title", "--except", "index,create", "--conditional")
    eagle(app, "gen.json", "Shelf", "Card", "cards", "title", "--only", "delete", "--conditional")
    ledger = json.loads((app / "eagle.json").read_text())
    assert [item["actions"] for item in ledger["features"] if item["kind"] == "json"] == [
        ["index", "show"], ["create"], ["index", "create", "update"], ["show", "update", "delete"], ["delete"],
    ]
    assert describe(app, "doctor", "--json")["ok"]
    src = app / "apps/catalog"
    router = (src / "books_json.blood").read_text()
    for write in ("ShelfBookStore.create(", "ShelfBookStore.update(", "ShelfBookStore.delete("):
        assert write not in router
    assert ".Some([.Index, .Show])" in router
    assert "controller.json_body" not in router and "BookInput" not in router
    assert "validate_book" not in router and 'stage: "validation"' not in router
    assert "internal" not in router
    assert ".Create =>" not in (src / "books_json_links.blood").read_text()
    # Re-running with more actions cannot silently open a route.
    eagle(app, "gen.json", "Shelf", "Book", "books", "--only", "create", code=2)
    eagle(app, "gen.resource", "Shelf", "Book", "books", "--only", "show", code=2)
    assert not (src / "books_html.blood").exists()
    assert (src / "books_json.blood").read_text() == router
    if "--postgres" in sys.argv:
        # Exercise scope and route filtering together without changing any
        # of the earlier numeric IDs.
        eagle(app, "gen.auth", "Accounts", "User", "users")
        eagle(app, "gen.json", "Shelf", "Memo", "memos", "title", "--scope", "--only", "index,create,show")
    return app


def contract(app, binary):
    report = describe(app, "routes", "--check", "--app", binary)
    assert report["verified"] == report["checked"] and not report["errors"]
    origin = "https://shelf.example.test:8443"
    samples = describe(app, "routes", "--examples", origin + "/", "--app", binary)
    assert all(row["url"] == origin + row["path"] for row in samples)
    choices = {row["helper"]: row for row in samples}
    assert len(choices) == len(samples)
    assert choices["BookJsonRoute.Show"] == {
        "helper": "BookJsonRoute.Show", "id": 135, "method": "GET",
        "path": "/api/books/" + KEY, "url": origin + "/api/books/" + KEY,
    }
    assert choices["BookJsonRoute.Page"]["path"] == "/api/books?after=" + KEY
    assert "BookJsonRoute.Create" not in choices and "PageJsonRoute.Index" not in choices
    assert choices["DraftJsonRoute.Create"]["method"] == "POST"
    table = eagle(app, "routes", "--examples", origin, "--table", "--app", binary)
    assert "CardJsonRoute.Delete" in table and origin + "/api/cards/" + KEY in table
    eagle(app, "routes", "--examples", origin + "/bad", "--app", binary, code=2)
    spec = describe(app, "openapi", "--app", binary)
    paths = spec["paths"]
    selected = {
        "/api/books": {"get"}, "/api/books/{id}": {"get"}, "/api/drafts": {"post"},
        "/api/notes": {"get", "post"}, "/api/notes/{id}": {"patch", "put"},
        "/api/pages/{id}": {"get", "put", "patch", "delete"}, "/api/cards/{id}": {"delete"},
    }
    if "--postgres" in sys.argv:
        selected.update({"/api/memos": {"get", "post"}, "/api/memos/{id}": {"get"}})
    for path, methods in selected.items():
        assert set(paths[path]) == methods, (path, set(paths[path]))
    for path in ["/api/drafts/{id}", "/api/pages", "/api/cards"]:
        assert path not in paths
    schemas = spec["components"]["schemas"]
    assert "Book" in schemas and "BookPage" in schemas
    assert "internal" not in schemas["Book"]["properties"]
    assert "DraftInput" in schemas and "NoteInput.Patch" in schemas
    for absent in ["BookInput", "BookInput.Patch", "DraftInput.Patch", "PagePage", "Card", "CardInput"]:
        assert absent not in schemas
    assert eagle(app, "path", "135", "--param", "id=" + KEY, "--app", binary).strip() == "/api/books/" + KEY
    eagle(app, "path", "134", "--app", binary, code=2)


def exercise(port):
    client = User(port)
    published, _ = client.call("GET", "books/" + KEY)
    assert published == {"id": KEY, "title": "Existing", "version": 1}
    assert client.call("GET", "books")[0]["entries"] == [published]
    assert request(port, "GET", "/api/books", "{}")[0] == 413
    for method, path in [
        ("POST", "/api/books"), ("PATCH", "/api/books/" + KEY), ("DELETE", "/api/books/" + KEY),
        ("GET", "/api/drafts"), ("GET", "/api/drafts/" + KEY), ("POST", "/api/pages"),
        ("GET", "/api/cards/" + KEY), ("GET", "/api/notes/" + KEY),
    ]:
        assert request(port, method, path)[0] in (404, 405), (method, path)
    # A creation-only endpoint returns the representation without pointing
    # a client to a disabled show operation.
    status, headers, payload = request(port, "POST", "/api/drafts", '{"title":"Draft"}',
                                       {"Content-Type": "application/json"})
    assert status == 201 and not headers.get("Location") and json.loads(payload)["title"] == "Draft"
    note, tag = client.call("POST", "notes", {"title": "First"}, status=201)
    item = "notes/" + note["id"]
    changed, tag = client.call("PATCH", item, {"title": "Changed"}, tag=tag)
    updated, tag = client.call("PUT", item, {"title": "Updated"}, tag=tag)
    assert changed["version"] == 2 and updated["version"] == 3
    assert client.call("GET", "notes")[0]["entries"] == [updated]
    assert request(port, "DELETE", "/api/" + item, headers={"If-Match": tag})[0] == 405
    page = "pages/" + KEY
    _, tag = client.call("GET", page)
    _, tag = client.call("PATCH", page, {"title": "Last"}, tag=tag)
    client.call("DELETE", page, tag=tag, status=204)
    client.call("GET", page, status=404)
    client.call("DELETE", "cards/" + KEY, status=428)
    client.call("DELETE", "cards/" + KEY, tag=f'"card-{KEY}-1"', status=204)


def scoped(port, mail):
    owner, other = User(port), User(port)
    owner.sign_in("owner@example.test", mail)
    other.sign_in("guest@example.test", mail)
    row, tag = owner.call("POST", "memos", {"title": "Private"}, status=201)
    path = "memos/" + row["id"]
    assert owner.call("GET", path) == (row, tag)
    other.call("GET", path, status=404)
    assert other.call("GET", "memos")[0]["entries"] == []
    assert request(port, "DELETE", "/api/" + path)[0] in (404, 405)
    assert owner.call("GET", path) == (row, tag)


def verify(app):
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    if "--test" in sys.argv:
        assert "failed=0" in eagle(app, "test", "--frozen")
    eagle(app, "build", "--frozen")
    binary = app / "build/catalog"
    contract(app, binary)
    if "--postgres" in sys.argv:
        from postgres import postgres

        with postgres() as db:
            mail = app / "outbox"
            env = {"BLOOD_DATABASE_URL": db.url, "BLOOD_MAIL_PATH": str(mail),
                   "BLOOD_SESSION_KEY": eagle(app, "gen.secret").strip()}
            command(app, binary, "migrate", **env)
            for table in ("books", "pages", "cards"):
                db.sql(f"INSERT INTO {table} (id, title) VALUES ('{KEY}', 'Existing')")
            with listener(app, binary, **env) as port:
                exercise(port)
                scoped(port, mail)
            assert db.sql("SELECT title FROM books") == "Existing"
            assert db.sql("SELECT count(*) FROM cards") == "0"
        return
    db = app / "test.sqlite3"
    env = {"BLOOD_DB_PATH": str(db)}
    command(app, binary, "migrate", **env)
    with closing(sqlite3.connect(db)) as connection:
        for table in ("books", "pages", "cards"):
            connection.execute(f"INSERT INTO {table} (id, title) VALUES (?, 'Existing')", (KEY,))
        connection.commit()
    with listener(app, binary, **env) as port:
        exercise(port)
    with closing(sqlite3.connect(db)) as connection:
        assert connection.execute("SELECT title FROM books").fetchall() == [("Existing",)]
        assert not connection.execute("SELECT 1 FROM cards").fetchall()


if __name__ == "__main__":
    with TemporaryDirectory() as scratch:
        app = create(Path(scratch))
        print("Verified selected actions in generated source and declarations")
        if "--check" in sys.argv:
            verify(app)
            print("Verified compiled routes, typed links, OpenAPI and allowed HTTP operations")
