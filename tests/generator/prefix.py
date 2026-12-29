"""Validate generated PostgreSQL schema selection on a private loopback cluster."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import command, describe, eagle, listener
from postgres import postgres, startup


def create(root, revision):
    args = ["--rev", revision] if revision else []
    for invalid in (["--db-prefix", "orders"],
                    ["--database", "postgres", "--library", "--db-prefix", "orders"],
                    ["--database", "postgres", "--db-prefix", "other,public"],
                    ["--database", "postgres", "--db-prefix", "pg_temp"],
                    ["--database", "postgres", "--db-prefix", "orders", "--db-prefix", "extra"]):
        eagle(root, "new", "bad", *args, *invalid, code=2)
        assert not (root / "bad").exists()
    eagle(root, "new", "archive", *args, "--database", "postgres", "--db-prefix", "shelf_data",
          "--split", "--db-workers", "2", "--binary-id", "--typed")
    app = root / "archive"
    eagle(app, "gen.json", "Library", "Author", "authors", "name", "--table", "people",
          "--primary-key", "author_key", "--no-migration")
    eagle(app, "gen.json", "Library", "Book", "books", "title", "author_id:references:authors")
    ledger = json.loads((app / "eagle.json").read_text())
    assert ledger["database_prefix"] == "shelf_data"
    rows = describe(app, "tables")
    assert [row["database_prefix"] for row in rows] == ["shelf_data", "shelf_data"]
    assert eagle(app, "tables", "Author", "--sql").startswith("CREATE TABLE shelf_data.people ")
    sql = eagle(app, "tables", "Book", "--sql")
    assert "REFERENCES shelf_data.people(author_key)" in sql and "ON shelf_data.books(author_id)" in sql
    registry = (app / "apps/archive/registry.blood").read_text()
    assert "search_path=shelf_data" in registry and registry.count("pg_catalog.current_schemas(false)") == 2
    assert "search_path=" not in (app / "pkg/archive_data/registry.blood").read_text()
    return app


def exercise(app, binary):
    with postgres() as db:
        db.sql("CREATE TABLE public.people (placeholder INTEGER)")
        db.sql("CREATE TABLE public.books (title TEXT)")
        db.sql("INSERT INTO public.books VALUES ('public data')")
        env = dict(BLOOD_DATABASE_URL=db.url, BLOOD_DB_WORKERS="2", BLOOD_WORKERS="4")

        def run(mode, status=1, settings=env):
            return startup(app, binary, settings, mode, status, db.password)

        info = json.loads(run("config", 0))
        assert info["database_prefix"] == "shelf_data" and info["database_workers"] == 2
        options = dict(env, BLOOD_DATABASE_URL=db.url + "&options=-c%20search_path%3Dpublic")
        for mode in ("migrate", "serve"):
            assert "without an options parameter" in run(mode, settings=options)
            assert "schema shelf_data is missing or unavailable" in run(mode)
        db.sql("CREATE SCHEMA shelf_data")
        assert "missing table people" in run("migrate")
        assert db.sql("SELECT to_regclass('public.schema_migrations') IS NULL") == "t"
        assert db.sql("SELECT to_regclass('shelf_data.schema_migrations') IS NULL") == "t"
        db.sql(eagle(app, "tables", "Author", "--sql"))
        assert "Applied 1 migrations" in run("migrate", 0)
        assert "Applied 0 migrations" in run("migrate", 0)
        assert db.sql("SELECT name FROM shelf_data.schema_migrations") == "create_books"
        with listener(app, binary, **env) as port:
            client = User(port)
            author, _ = client.call("POST", "authors", {"name": "Ada"}, status=201)
            book, tag = client.call("POST", "books", {"title": "Local", "author_id": author["id"]}, status=201)
            path = f"books/{book['id']}"
            with ThreadPoolExecutor(max_workers=4) as pool:
                for item in pool.map(lambda _: User(port).call("GET", path), range(16)):
                    assert item == (book, tag)
        assert db.sql("SELECT title FROM shelf_data.books") == "Local"
        assert db.sql("SELECT title FROM public.books") == "public data"
        assert db.sql("SELECT COUNT(*) FROM public.people") == "0"
        assert db.sql("SELECT to_regclass('public.schema_migrations') IS NULL") == "t"
        db.sql("ALTER SCHEMA shelf_data RENAME TO archived")
        assert "schema shelf_data is missing or unavailable" in run("serve")


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp), revision)
        print("Verified generated schema selection, table metadata and qualified DDL")
        if "--check" in sys.argv:
            eagle(project, "deps")
            command(project, "blood", "check", "--all-errors")
            binary = project / "server"
            command(project, "blood", "build", "archive.main", "--dev", "--all-errors", "-o", binary)
            exercise(project, binary)
            eagle(project, "test")
            print("Verified PostgreSQL schema isolation during migrations and concurrent HTTP reads")
