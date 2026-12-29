"""Run generated forward-only migrations against existing real application data."""

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle, listener, request


@contextmanager
def database(app, pg):
    if pg:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))
        from cluster import postgres
        with postgres() as db:
            yield {"BLOOD_DATABASE_URL": db.url}, db.sql
    else:
        path = app / "scratch.sqlite3"

        def execute(query):
            with closing(sqlite3.connect(path)) as conn, conn:
                row = conn.execute(query).fetchone()
                return "" if row is None else str(row[0])

        yield {"BLOOD_DB_PATH": str(path)}, execute


def create(root, pg):
    eagle(root, "new", "stacks", *(["--database", "postgres"] if pg else ["--split"]))
    app = root / "stacks"
    eagle(app, "gen.json", "Library", "Book", "books", "title")
    inventory = describe(app, "migrations")
    assert [(item["version"], item["name"]) for item in inventory] == [(1, "create_books")]
    assert (app / inventory[0]["source"]).is_file()
    eagle(app, "deps")
    return app


def generate(app, pg):
    note = """-- Invalid as Blood, literal SQL. ${a.b} @app@ "# "## and "###
"""
    portable = """ALTER TABLE books ADD COLUMN visible INTEGER NOT NULL DEFAULT 1;
CREATE INDEX idx_titles ON books (title);
"""
    sql = note + (portable.replace("INTEGER", "BIGINT") if pg else portable)
    (app / "index.sql").write_text(sql)
    (app / "local.sql").write_text(portable)
    (app / "blank.sql").write_text(" \r\n")
    (app / "link.sql").symlink_to("index.sql")
    (app / "bad.sql").write_bytes(b"\xff")
    (app / "zero.sql").write_bytes(b"SELECT\x00 1")
    (app / "large.sql").write_bytes(b"a" * 262145)
    bad = ["gen.migration", "title_index", "--sql"]
    for path, code in (("blank.sql", 2), ("link.sql", 1), ("bad.sql", 2), ("zero.sql", 2), ("large.sql", 1)):
        eagle(app, *bad, path, code=code)
    eagle(app, "gen.migration", "../file", "--sql", "index.sql", code=2)
    eagle(app, *bad, "index.sql", "--sql", "index.sql", code=2)
    args = [*bad, "index.sql"]
    if pg:
        args += ["--sqlite", "local.sql"]
    else:
        eagle(app, *args, "--sqlite", "local.sql", code=2)
    before = describe(app, "migrations")
    schema = app / before[0]["source"]
    original = schema.read_bytes()
    eagle(app, *args, "--dry-run")
    report = describe(app, "plan", "--source", *args)
    assert not report["needs_lock"]
    assert len(report["files"]) == 3 and describe(app, "migrations") == before
    eagle(app, *args)
    eagle(app, *args, code=2)
    entries = describe(app, "migrations")
    assert entries[:1] == before and entries[1]["version"] == 4
    assert entries[1]["name"] == "custom_title_index"
    assert schema.read_bytes() == original
    script = app / entries[1]["source"]
    assert sql in script.read_text()
    assert all(item["source"].encode() == (app / item["path"]).read_bytes() for item in report["files"])
    assert "ALTER TABLE" not in (app / "eagle.json").read_text()
    for name in ("index", "local", "blank", "link", "bad", "zero", "large"):
        (app / (name + ".sql")).unlink()
    return sha256(sql.encode()).hexdigest()


def exercise(app, pg):
    binary = app / "build" / app.name
    with database(app, pg) as (env, sql):
        def migrate(expected=0):
            result = subprocess.run([binary, "migrate"], cwd=app, env={**os.environ, **env},
                                    capture_output=True, text=True, timeout=20)
            assert result.returncode == expected
            return (result.stdout + result.stderr).strip()

        eagle(app, "build", "--frozen")
        assert migrate() == "Applied 1 migrations."
        with listener(app, binary, **env) as port:
            status, headers, body = request(port, "POST", "/api/books", '{"title":"Original"}',
                                            {"Content-Type": "application/json"})
            assert status == 201 and json.loads(body)["title"] == "Original"
            path = headers["Location"]
        original = sql("SELECT checksum FROM schema_migrations WHERE version=1")
        checksum = generate(app, pg)
        eagle(app, "build", "--frozen")
        sql("CREATE INDEX idx_titles ON books(title)")
        assert "cannot open or migrate database" in migrate(1)
        columns = ("information_schema.columns WHERE table_schema='public' AND table_name='books' "
                   "AND column_name='visible'" if pg else "pragma_table_info('books') WHERE name='visible'")
        assert sql(f"SELECT COUNT(*) FROM {columns}") == "0"
        assert sql("SELECT COUNT(*) FROM schema_migrations") == "1"
        sql("DROP INDEX idx_titles")
        assert migrate() == "Applied 1 migrations."
        assert migrate() == "Applied 0 migrations."
        assert sql("SELECT checksum FROM schema_migrations WHERE version=1") == original
        assert sql("SELECT checksum FROM schema_migrations WHERE version=4") == checksum
        assert sql("SELECT visible FROM books WHERE title='Original'") == "1"
        with listener(app, binary, **env) as port:
            status, _, body = request(port, "GET", path)
            assert status == 200 and json.loads(body)["title"] == "Original"
        sql("UPDATE schema_migrations SET checksum='invalid' WHERE version=4")
        assert "migration 4 has changed" in migrate(1)
    assert "failed=0" in eagle(app, "test", "--frozen")


if __name__ == "__main__":
    for pg in (False, True) if "--postgres" in sys.argv else (False,):
        with TemporaryDirectory() as scratch:
            exercise(create(Path(scratch), pg), pg)
            print("Applied, rolled back, retried and checked migrations on", "PostgreSQL" if pg else "SQLite")
