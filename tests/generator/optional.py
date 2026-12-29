"""Drive generated nullable fields through HTTP, OpenAPI and actual database rows."""

from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import describe, eagle, listener
from resources import Inputs


def create(root, revision, pg):
    opts = ["--rev", revision] if revision else []
    if pg:
        opts.extend(["--split", "--database", "postgres", "--binary-id"])
    eagle(root, "new", "catalog", "--typed", *opts)
    app = root / "catalog"
    eagle(app, "gen.resource", "Shelf", "Book", "books", "title:unique",
          "edition:optional:integer:unique", "published:optional:boolean", "notes:optional",
          "cost:optional:decimal", "labels:optional:array:string", "details:optional:map",
          "internal:redact:optional:map", "--timestamps")
    eagle(app, "gen.json", "Shelf", "Review", "reviews", "book_id:optional:references:books",
          "rating:optional:enum:poor:good", "stars:optional:float:unique")
    eagle(app, "gen.resource", "Shelf", "Citation", "citations", "label:optional", "--no-migration")
    eagle(app, "gen.embedded", "Summary", "locale:optional", "published_at:optional:utc_datetime_usec", "private_key:redact:optional")
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    if "--test" in sys.argv:
        assert "failed=0" in eagle(app, "test", "--frozen")
    eagle(app, "build", "--frozen")
    return app


def contract(app, binary):
    spec = describe(app, "openapi", "--app", binary)["components"]["schemas"]
    assert spec["BookInput"]["required"] == ["title"]
    assert not spec["BookInput.Patch"].get("required")
    assert not spec["ReviewInput"].get("required")
    for field in ["edition", "published", "notes", "labels", "details", "cost"]:
        for model in ["Book", "BookInput", "BookInput.Patch"]:
            assert {"type": "null"} in spec[model]["properties"][field]["anyOf"]
        assert field in spec["Book"]["required"]
    assert "internal" not in spec["Book"]["properties"]
    assert "internal" in spec["BookInput"]["properties"]


def exercise(user, count):
    user.call("POST", "books", {}, status=422)
    # Omitted optional fields and blank text persist as SQL NULL.
    book, tag = user.call("POST", "books", {"title": "A", "notes": "  "}, status=201)
    path = f"books/{book['id']}"
    empty = ["edition", "published", "notes", "cost", "labels", "details"]
    assert all(book[name] is None for name in empty)
    assert "internal" not in book
    assert count("books WHERE notes IS NULL AND details IS NULL AND labels IS NULL AND internal IS NULL") == 1
    second, _ = user.call("POST", "books", {"title": "B", "edition": None}, status=201)
    assert second["edition"] is None
    fields = {"edition": 0, "published": False, "notes": "  useful  ", "cost": "+02.500",
              "labels": [], "details": {}, "internal": {"token": "omit me"}}
    populated, latest = user.call("PATCH", path, fields, tag=tag)
    assert populated["edition"] == 0 and populated["published"] is False
    assert populated["labels"] == [] and populated["details"] == {}
    assert populated["notes"] == "useful" and populated["cost"] == "2.5"
    assert count("books WHERE internal IS NOT NULL") == 1 and "internal" not in populated
    user.call("POST", "books", {"title": "C", "edition": 0}, status=422)
    for key, bad in [("cost", "invalid"), ("labels", [""]), ("details", [1])]:
        user.call("PATCH", path, {key: bad}, tag=latest, status=422)
    # PATCH retains unspecified values, including hidden data, and null clears.
    next_row, next_tag = user.call("PATCH", path, {"notes": None, "labels": None}, tag=latest)
    assert next_row["edition"] == 0 and next_row["details"] == {}
    assert next_row["notes"] is None and next_row["labels"] is None
    assert count("books WHERE internal IS NOT NULL AND labels IS NULL") == 1
    cleared, final_tag = user.call("PUT", path, {"title": "After"}, tag=next_tag)
    assert all(cleared[name] is None for name in empty)
    assert count("books WHERE internal IS NULL") == 2
    assert user.call("GET", path) == (cleared, final_tag)
    # All-optional records accept an empty JSON object. A reference is
    # checked when provided, and can be returned to the unassociated state.
    review, etag = user.call("POST", "reviews", {}, status=201)
    assert review["book_id"] is None and review["stars"] is None
    item = f"reviews/{review['id']}"
    linked, etag = user.call("PATCH", item, {"book_id": book["id"], "rating": "good", "stars": 3.5}, tag=etag)
    assert linked["book_id"] == book["id"] and linked["rating"] == "good"
    error, _ = user.call("POST", "reviews", {"stars": 3.5}, status=422)
    assert [(e["field"], e["code"]) for e in error["errors"]] == [("stars", "unique")]
    invalid = "11111111-0000-7111-8111-000000000000" if isinstance(book["id"], str) else 99999
    error, _ = user.call("POST", "reviews", {"book_id": invalid}, status=422)
    assert [(e["field"], e["code"]) for e in error["errors"]] == [("book_id", "reference")]
    user.call("PATCH", item, {"rating": "unknown"}, tag=etag, status=422)
    unlinked, _ = user.call("PATCH", item, {"book_id": None}, tag=etag)
    assert unlinked["book_id"] is None and unlinked["stars"] == 3.5
    assert count("reviews WHERE book_id IS NULL") == 1
    citation, _ = user.call("POST", "citations", {}, status=201)
    assert citation["label"] is None
    assert f"Record {citation['id']}".encode() in user.issue("GET", "/citations")[0]
    return path, cleared, final_tag


def browser(user, count):
    page, _ = user.issue("GET", "/books/new")
    assert re.search(rb'<input[^>]*name="book\[title\]"[^>]*>', page)
    for field in [b"notes", b"cost", b"edition", b"labels", b"details", b"internal", b"published"]:
        tag = re.search(rb'<(?:input|select)[^>]*name="book\[' + field + rb'\]"[^>]*>', page)
        assert tag and b"required" not in tag.group()
    user.token = Inputs(page).values["_csrf_token"]
    user.form("/books", {"book[title]": "Web only", "book[edition]": "",
                         "book[internal]": '{"internal-sample-marker":"private"}'}, 303)
    assert count("books WHERE internal IS NOT NULL") == 1
    entries = user.call("GET", "books")[0]["entries"]
    saved = next(item for item in entries if item["title"] == "Web only")
    edit, _ = user.issue("GET", f"/books/{saved['id']}/edit")
    fields = Inputs(edit).values
    assert fields["book[edition]"] == fields["book[labels]"] == fields["book[details]"] == ""
    assert b"internal-sample-marker" not in edit
    user.form(f"/books/{saved['id']}", {**fields, "book[internal]": "  "}, 303)
    assert count("books WHERE internal IS NOT NULL") == 1


def serve(app, db_env, execute, count, secret):
    binary = app / "build/catalog"
    contract(app, binary)
    env = dict(db_env, BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip())

    def migrate(expected):
        result = subprocess.run([binary, "migrate"], env={**os.environ, **env}, cwd=app,
                                text=True, capture_output=True, timeout=20)
        assert result.returncode == expected and secret not in result.stdout + result.stderr
        return result.stdout + result.stderr

    ddl = eagle(app, "tables", "Citation", "--sql")
    assert "label TEXT," in ddl
    execute(ddl.replace("label TEXT,", "label TEXT NOT NULL,"))
    assert "incompatible column citations.label" in migrate(1)
    execute("DROP TABLE citations")
    execute(ddl)
    if "BLOOD_DATABASE_URL" in env:
        execute("CREATE UNIQUE INDEX strict_nulls ON citations (label) NULLS NOT DISTINCT")
        assert "incompatible null uniqueness in citations.label" in migrate(1)
        execute("DROP INDEX strict_nulls")
    migrate(0)
    with listener(app, binary, **env) as port:
        path, row, tag = exercise(User(port), count)
        browser(User(port), count)
    with listener(app, binary, **env) as port:
        assert User(port).call("GET", path) == (row, tag)


def verify(app, pg):
    if pg:
        from postgres import postgres
        with postgres() as db:
            serve(app, {"BLOOD_DATABASE_URL": db.url}, db.sql,
                  lambda where: int(db.sql(f"SELECT COUNT(*) FROM {where}")), db.password)
    else:
        path = app / "local.sqlite3"

        def execute(statement):
            with closing(sqlite3.connect(path)) as db:
                db.executescript(statement)

        def count(where):
            with closing(sqlite3.connect(path)) as db:
                return db.execute(f"SELECT COUNT(*) FROM {where}").fetchone()[0]

        serve(app, {"BLOOD_DB_PATH": str(path)}, execute, count, "not-a-secret")


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    for pg in ([False, True] if "--both" in sys.argv else ["--postgres" in sys.argv]):
        with TemporaryDirectory() as scratch:
            verify(create(Path(scratch), revision, pg), pg)
            print("Verified optional fields, retained values, clearing and SQL NULL", "PostgreSQL" if pg else "SQLite")
