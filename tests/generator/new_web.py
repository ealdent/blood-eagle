"""Add a web application to an existing data workspace without moving the data."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import describe, eagle, listener
from reuse import sources


def rejects(app, *args):
    before = sources(app)
    eagle(app, "plan", "new.web", *args, code=2)
    eagle(app, "new.web", *args, code=2)
    assert sources(app) == before


def migration(app, label, script):
    source = app.parent / (label + ".sql")
    source.write_text(script)
    eagle(app, "gen.migration", label, "--sql", source)


def create(root, revision, scoped):
    root.mkdir()
    opts = ["--rev", revision] if revision else []
    eagle(root, "new", "archive", "--workspace", "--library", "--binary-id", "--db-wait-ms", "2000", *opts)
    app = root / "archive"
    extra = ["--scope"] if scoped else []
    eagle(app, "gen.context", "Library", "Book", "books", "title:unique", "--timestamps", *extra)
    migration(app, "by_title", "CREATE INDEX by_title ON books(title)")
    records = app / "pkg/archive"
    schema = records / "book_schema.blood"
    schema.write_text(schema.read_text() + "// Application-owned comment\n")
    readme = app / "README.md"
    readme.write_text("Application guide\n")
    before = sources(records)
    ledger = json.loads((app / "eagle.json").read_text())
    existing = describe(app, "migrations")
    arguments = ["catalog", "--typed", "--db-workers", "2"]
    if scoped:
        rejects(app, *arguments)
        arguments.extend(["--auth", "Accounts", "User", "users", "--persistent"])
    else:
        arguments.extend(["--api-prefix", "/v1"])
    rejects(app, "archive")
    rejects(app, "catalog", "--database", "postgres")
    rejects(app, "catalog", "--persistent")
    registry = records / "registry.blood"
    initial = registry.read_bytes()
    registry.write_bytes(initial + b"// Local wiring\n")
    rejects(app, *arguments)
    registry.write_bytes(initial)
    collision = app / "apps/catalog/registry.blood"
    collision.parent.mkdir(parents=True)
    collision.write_text("// reserved")
    rejects(app, *arguments)
    collision.unlink()
    initial_tree = sources(app)
    report = describe(app, "plan", "new.web", *arguments)
    assert report["needs_lock"] and report["root"] == "."
    edits = report["files"]
    assert {f["path"] for f in edits if f["action"] == "update"} == {"eagle.json", "workspace.blood"}
    assert all(not f["path"].startswith("pkg/") for f in edits)
    eagle(app, "new.web", *arguments, "--dry-run")
    assert sources(app) == initial_tree
    eagle(app, "new.web", *arguments)
    assert sources(records) == before
    assert readme.read_text() == "Application guide\n"
    guide = (app / "apps/catalog/README.md").read_text()
    assert "pkg/archive" in guide and "./build/catalog serve" in guide
    assert "catalog_data" not in guide
    assert "eagle gen.resource Library Book books --no-context" in guide
    if scoped:
        assert "var/catalog/accounts" in guide and "/users/log-in" in guide
    assert describe(app, "doctor", "--json")["ok"]
    assert describe(app, "migrations") == existing
    now = json.loads((app / "eagle.json").read_text())
    assert now["name"] == "catalog" and now["context_app"] == "archive"
    assert now["features"][:len(ledger["features"])] == ledger["features"]
    for key in ("id_type", "database_wait_ms", "revision"):
        assert now[key] == ledger[key]
    rejects(app, "again")
    assert describe(app, "check", "--data", "--dry-run")[2] == "pkg/archive"
    assert describe(app, "test", "--web", "--dry-run")[2] == "apps/catalog"
    eagle(app, "gen.json", "Library", "Book", "books", "--no-context", "--conditional")
    assert sources(records) == before
    handler = (app / "apps/catalog/books_json.blood").read_text()
    assert "archive.Book" in handler and "catalog_data." not in handler
    if not scoped:
        assert 'prefix: "/v1"' in handler
    eagle(app, "gen.json", "Library", "Review", "reviews", "book_id:optional:references:books", "body", *extra)
    migration(app, "by_record", "CREATE INDEX by_record ON reviews(book_id)")
    assert "namespace archive" in (records / "eagle_migration_by_record.blood").read_text()
    assert "Application-owned comment" in schema.read_text()
    assert describe(app, "doctor", "--json")["ok"]
    return app


def verify(app):
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    eagle(app, "build", "--frozen")
    binary = app / "build/catalog"
    result = describe(app, "routes", "--check", "--app", binary)
    assert result["verified"] == result["checked"] and not result["errors"]
    mail = app / "outbox"
    settings = dict(BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(),
                    BLOOD_DB_PATH=str(app / "test.sqlite"), BLOOD_MAIL_PATH=str(mail),
                    BLOOD_AUTH_PATH=str(app / "accounts"))
    with listener(app, binary, **settings) as port:
        one, two = User(port), User(port)
        one.sign_in("one@example.test", mail)
        two.sign_in("two@example.test", mail)
        book, _ = one.call("POST", "books", {"title": "A"}, status=201)
        ref = book["id"]
        review = {"book_id": ref, "body": "Comment"}
        one.call("POST", "reviews", review, status=201)
        two.call("POST", "reviews", review, status=422)
        unlinked, version = two.call("POST", "reviews", {"body": "Unassigned"}, status=201)
        assert unlinked["book_id"] is None
        path = "reviews/" + unlinked["id"]
        two.call("PATCH", path, {"book_id": ref}, tag=version, status=422)
        assert two.call("GET", path) == (unlinked, version)
        assert len(one.call("GET", "reviews")[0]["entries"]) == 1
        two.call("GET", "books/" + ref, status=404)
        assert two.call("GET", "books")[0]["entries"] == []


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as scratch:
        create(Path(scratch) / "plain", revision, False)
        promoted = create(Path(scratch) / "restricted", revision, True)
        if "--check" in sys.argv:
            verify(promoted)
        print("Verified unchanged data packages, migration order and independent web declarations")
