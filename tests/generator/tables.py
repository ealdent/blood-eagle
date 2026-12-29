"""Exercise projects that attach to an existing SQLite database."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from binary import record_id
from fields import User, issues
from fresh import command, describe, eagle, listener


def create(root, uuid=False):
    layout = ["--split", "--binary-id"] if uuid else []
    eagle(root, "new", "archive", "--typed", *layout)
    app = root / "archive"
    eagle(app, "gen.auth", "Accounts", "User", "users", "--persistent")
    author = ["gen.schema", "Author", "authors", "name:unique",
              "--table", "catalog_people", "--primary-key", "person_pk", "--no-migration", "--scope"]
    before = (app / "eagle.json").read_bytes()
    eagle(app, *author, "--dry-run")
    assert (app / "eagle.json").read_bytes() == before
    eagle(app, *author)
    # Every new presentation must inherit both the scope and SQL settings.
    eagle(app, "gen.json", "Library", "Author", "authors")
    parent = "catalog_people" if uuid else "authors"
    eagle(app, "gen.resource", "Library", "Book", "books", "title:unique",
          f"author_id:references:{parent}", "--table", "catalog_volumes", "--scope", "--no-migration",
          "--primary-key", "volume_pk")
    if uuid:
        # A framework-managed child must leave both external tables and
        # their indexes alone. Use both names for a reference target.
        eagle(app, "gen.json", "Library", "Review", "reviews",
              "author_id:references:authors", "book_id:references:catalog_volumes",
              "content", "--table", "catalog_reviews", "--primary-key", "review_pk", "--scope")
    eagle(app, "gen.json", "Public", "Shelf", "shelves", "label:unique",
          "--table", "open_shelves", "--no-migration")
    manifest = app / "eagle.json"
    installed = manifest.read_bytes()
    plan = json.loads(installed)["features"]
    schemas = [item for item in plan if item["kind"] == "schema"]
    assert schemas[0]["storage"] == {"table": "catalog_people", "external": True, "primary_key": "person_pk"}
    assert schemas[1]["storage"] == {"table": "catalog_volumes", "external": True, "primary_key": "volume_pk"}
    assert not any("storage" in item for item in plan if item["kind"] != "schema")
    inventory = describe(app, "tables")
    assert [row["model"] for row in inventory] == [entry["model"] for entry in schemas]
    person, book = inventory[:2]
    assert person["migration"] is None and person["table"] == "catalog_people" and person["scoped"]
    assert person["primary_key"] == "person_pk" and book["primary_key"] == "volume_pk"
    assert book["references"] == [{"field": "author_id", "table": "catalog_people", "column": "person_pk"}]
    assert book["id_type"] == ("uuidv7" if uuid else "integer")
    assert (app / book["schema_file"]).is_file()
    assert describe(app, "tables", "Book") == [book]
    if uuid:
        assert inventory[2]["migration"] == plan.index(schemas[2]) + 1
    for args in [
        ["tables", "--sql"], ["tables", "Missing"], ["tables", "Book", "--bad"],
        ["gen.html", "Library", "Author", "authors", "--table", "other"],
        ["gen.html", "Library", "Author", "authors", "--primary-key", "another_id"],
        ["gen.schema", "Duplicate", "dupes", "name", "--primary-key", "name"],
        ["gen.schema", "Duplicate", "dupes", "name", "--primary-key", "owner_subject"],
        ["gen.schema", "Duplicate", "dupes", "name", "--primary-key", "k", "--primary-key", "k"],
        ["gen.schema", "Duplicate", "dupes", "name", "--primary-key", "bad;"],
        ["gen.schema", "Duplicate", "dupes", "name", "--table", "catalog_people"],
        ["gen.schema", "Duplicate", "catalog_people", "name"],
        ["gen.schema", "Duplicate", "dupes", "name", "--table", "books"],
        ["gen.schema", "Duplicate", "dupes", "name", "--table", "schema_migrations"],
        ["gen.schema", "Duplicate", "dupes", "name", "--table", "bad;"],
        ["gen.schema", "Duplicate", "dupes", "name", "--table", "one", "--table", "two"],
        ["gen.schema", "Duplicate", "dupes", "name", "--no-migration", "--no-migration"],
        ["gen.embedded", "Transient", "name", "--no-migration"],
        ["gen.release", "--table", "invalid"],
        ["gen.context", "Public", "Chapter", "chapters", "book_id:references:catalog_volumes"],
    ]:
        eagle(app, *args, code=2)
    assert manifest.read_bytes() == installed
    files = [p for p in app.rglob("*.blood") if not p.name.endswith("_tests.blood")]
    for path in files:
        code = path.read_text()
        assert "CREATE TABLE catalog_people" not in code
        assert "CREATE TABLE catalog_volumes" not in code
        assert " ON catalog_people(" not in code
        assert " ON catalog_volumes(" not in code
        if not uuid:
            assert "sql.migrate(" not in code
    return app


def declarations(uuid):
    kind = "TEXT" if uuid else "INTEGER"
    primary = "TEXT NOT NULL PRIMARY KEY" if uuid else "INTEGER PRIMARY KEY AUTOINCREMENT"
    return f"""
        CREATE TABLE catalog_people (
            person_pk {primary}, owner_subject TEXT NOT NULL, name TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1, legacy_note TEXT,
            UNIQUE (owner_subject, person_pk), UNIQUE (owner_subject, name)
        );
        CREATE TABLE catalog_volumes (
            volume_pk {primary}, owner_subject TEXT NOT NULL, title TEXT NOT NULL,
            author_id {kind} NOT NULL, version INTEGER NOT NULL DEFAULT 1,
            UNIQUE (owner_subject, volume_pk), UNIQUE (owner_subject, title),
            FOREIGN KEY (owner_subject, author_id) REFERENCES catalog_people(owner_subject, person_pk)
        );
        CREATE TABLE open_shelves (
            id {primary}, label TEXT NOT NULL UNIQUE, version INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE legacy_data (value TEXT NOT NULL);
        INSERT INTO legacy_data VALUES ('untouched');
    """


def catalog(database, *, external_only=False):
    with closing(sqlite3.connect(database)) as conn:
        return [row for row in conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
        ) if not external_only or row[2] in ("catalog_people", "catalog_volumes", "open_shelves", "legacy_data")]


def rejected(app, binary, root, uuid):
    valid = declarations(uuid)
    malformed = [
        ("", "missing table catalog_people"),
        (valid.replace("label TEXT NOT NULL UNIQUE", "label TEXT NOT NULL UNIQUE, owner_subject TEXT"),
         "missing ownership scope for open_shelves"),
        (valid.replace("label TEXT NOT NULL UNIQUE", "label TEXT NOT NULL UNIQUE, category TEXT NOT NULL"),
         "unexpected required column in open_shelves"),
        (valid.replace("person_pk", "id"), "unexpected required column in catalog_people"),
        (valid.replace("version INTEGER NOT NULL DEFAULT 1", "version INTEGER NOT NULL DEFAULT 2"),
         "incompatible column catalog_people.version"),
        (valid.replace("UNIQUE (owner_subject, person_pk)", "UNIQUE (owner_subject, person_pk, version)"),
         "missing unique key for catalog_people.person_pk"),
        (valid.replace("UNIQUE (owner_subject, title)", "UNIQUE (title)"),
         "unique key must begin with owner_subject"),
        (valid.replace("UNIQUE (owner_subject, name)", "UNIQUE (owner_subject, name, person_pk)"),
         "missing unique key for catalog_people.name"),
        (valid.replace("owner_subject, author_id", "author_id").replace(
            "REFERENCES catalog_people(owner_subject, person_pk)", "REFERENCES catalog_people(person_pk)"),
         "wrong foreign keys in catalog_volumes"),
        (valid.replace("REFERENCES catalog_people(owner_subject, person_pk)",
                       "REFERENCES catalog_people(owner_subject, person_pk) ON DELETE CASCADE"),
         "unexpected cascading foreign key in catalog_volumes"),
        (valid.replace("author_id TEXT" if uuid else "author_id INTEGER",
                       "author_id INTEGER" if uuid else "author_id TEXT"),
         "incompatible column catalog_volumes.author_id"),
    ]
    for index, (ddl, reason) in enumerate(malformed):
        database = root / f"invalid-{index}.sqlite3"
        with closing(sqlite3.connect(database)) as conn:
            conn.executescript(ddl)
        before = catalog(database)
        result = subprocess.run(
            [binary, "migrate"], cwd=app, text=True, capture_output=True, timeout=15,
            env=dict(os.environ, BLOOD_DB_PATH=str(database)),
        )
        assert result.returncode == 1 and reason in result.stderr, (index, result.stderr)
        assert catalog(database) == before
        if not index:
            # A missing application table must also prevent the listener
            # from starting on a traffic-serving invocation.
            result = subprocess.run(
                [binary, "serve"], cwd=app, text=True, capture_output=True, timeout=15,
                env=dict(os.environ, BLOOD_DB_PATH=str(database), BLOOD_AUTH_PATH=str(root / "empty")),
            )
            assert result.returncode == 1 and reason in result.stderr
            assert catalog(database) == before


def exercise(app, binary, uuid):
    opts = ["--app", binary]
    report = describe(app, "routes", "--check", *opts)
    assert report["verified"] == report["checked"] and not report["errors"]
    spec = describe(app, "openapi", *opts)
    assert "/api/books/{id}" in spec["paths"] and "catalog_volumes" not in repr(spec)
    assert "person_pk" not in repr(spec) and "volume_pk" not in repr(spec)
    field = spec["components"]["schemas"]["BookInput"]["properties"]["author_id"]
    if uuid:
        assert field["type"] == "string" and field["format"] == "uuid"
    else:
        assert field["type"] == "integer" and field["minimum"] == 1
    assert not (app / "archive.sqlite3").exists()

    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        rejected(app, binary, root, uuid)
        provisioned = root / "using-samples.sqlite3"
        samples = [eagle(app, "tables", model, "--sql") for model in ("Author", "Book", "Shelf")]
        with closing(sqlite3.connect(provisioned)) as conn:
            for ddl in samples:
                conn.executescript(ddl)
        snapshot = catalog(provisioned, external_only=True)
        eagle(app, "migrate", *opts, BLOOD_DB_PATH=str(provisioned))
        assert catalog(provisioned, external_only=True) == snapshot
        mail = root / "mail"
        db = root / "archive.sqlite3"
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript(declarations(uuid))
        before = catalog(db, external_only=uuid)
        env = dict(BLOOD_MAIL_PATH=str(mail), BLOOD_DB_PATH=str(db),
                   BLOOD_AUTH_PATH=str(root / "accounts"), BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip())
        count = 1 if uuid else 0
        assert eagle(app, "migrate", *opts, **env).strip() == f"Applied {count} migrations."
        assert eagle(app, "migrate", *opts, **env).strip() == "Applied 0 migrations."
        assert catalog(db, external_only=uuid) == before
        with listener(app, binary, **env) as port:
            public = User(port)
            shelf, shelf_tag = public.call("POST", "shelves", {"label": "Fiction"}, status=201)
            assert public.call("GET", f"shelves/{shelf['id']}") == (shelf, shelf_tag)
            public.call("DELETE", f"shelves/{shelf['id']}", tag=shelf_tag, status=204)
            one, two = User(port), User(port)
            subject = one.sign_in("one@example.test", mail)
            assert two.sign_in("two@example.test", mail) != subject
            author, tag = one.call("POST", "authors", {"name": "Ada"}, status=201)
            other, other_tag = two.call("POST", "authors", {"name": "Ada"}, status=201)
            aid = author["id"]
            if uuid:
                record_id(aid)
            else:
                assert type(aid) is int and aid > 0
            draft = {"title": "Notes", "author_id": aid}
            errors, _ = two.call("POST", "books", draft, status=422)
            assert issues(errors) == {("author_id", "reference")}
            book, etag = one.call("POST", "books", draft, status=201)
            assert book["author_id"] == aid
            path = f"books/{book['id']}"
            assert one.call("GET", path) == (book, etag)
            assert f'href="/{path}/edit"'.encode() in one.issue("GET", "/" + path)[0]
            assert two.call("GET", "books")[0]["entries"] == []
            two.call("GET", path, status=404)
            duplicate, _ = one.call("POST", "books", draft, status=422)
            assert issues(duplicate) == {("title", "unique")}
            bad, _ = one.call("PATCH", path, {"author_id": other["id"]}, tag=etag, status=422)
            assert issues(bad) == {("author_id", "reference")}
            two.call("DELETE", f"authors/{other['id']}", tag=other_tag, status=204)
            two.call("GET", f"authors/{other['id']}", status=404)
            changed, latest = one.call("PATCH", path, {"title": "Revised"}, tag=etag)
            assert changed == {**book, "title": "Revised", "version": 2}
            one.call("DELETE", f"authors/{aid}", tag=tag, status=409)
            if uuid:
                review = {"book_id": book["id"], "author_id": aid, "content": "Nice"}
                bad, _ = two.call("POST", "reviews", review, status=422)
                assert issues(bad) == {("author_id", "reference")}
                saved, _ = one.call("POST", "reviews", review, status=201)
                record_id(saved["id"])
                assert saved["book_id"] == book["id"]
                review_path = f"reviews/{saved['id']}"
                assert one.call("GET", review_path)[0] == saved
                assert one.call("GET", f"reviews?after={saved['id']}")[0]["entries"] == []
                one.call("DELETE", path, tag=latest, status=409)
        with listener(app, binary, **env) as port:
            reopened = User(port)
            reopened.cookies, reopened.token = one.cookies, one.token
            assert reopened.call("GET", path) == (changed, latest)
        with closing(sqlite3.connect(db)) as conn:
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
            assert conn.execute("SELECT * FROM legacy_data").fetchall() == [("untouched",)]
            assert conn.execute("SELECT volume_pk, author_id, owner_subject, version FROM catalog_volumes").fetchall() == [
                (book["id"], aid, subject, 2)
            ]
            if uuid:
                assert conn.execute("SELECT name FROM schema_migrations").fetchall() == [("create_catalog_reviews",)]
            else:
                assert not conn.execute("SELECT 1 FROM sqlite_schema WHERE name='schema_migrations'").fetchall()
        assert catalog(db, external_only=uuid) == before


if __name__ == "__main__":
    for use_uuid in (False, True):
        with TemporaryDirectory() as temp:
            app = create(Path(temp), use_uuid)
            eagle(app, "deps")
            command(app, "blood", "check", "--all-errors")
            binary = app / "server"
            command(app, "blood", "build", "archive.main", "--dev", "--all-errors", "-o", binary)
            exercise(app, binary, use_uuid)
            eagle(app, "test")
            strategy = "UUIDv7 mixed" if use_uuid else "integer external"
            print(f"{strategy} schema checks, scoped CRUD and restart passed")
