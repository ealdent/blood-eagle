"""Check the installed SQL migration ledger without applying pending changes."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle
from migrations import database


def generate(root, pg, revision):
    flags = ["--database", "postgres", "--db-prefix", "archive_data"] if pg else ["--split"]
    if revision:
        flags.extend(["--rev", revision])
    eagle(root, "new", "catalog", *flags)
    app = root / "catalog"
    eagle(app, "gen.migration_status", code=2)
    eagle(app, "gen.schema", "Book", "books", "title")
    original = describe(app, "migrations")
    assert len(original) == 1
    schema = app / original[0]["source"]
    source = schema.read_bytes()
    eagle(app, "migrations", "--check", code=2)
    install = ["gen.migration_status"]
    eagle(app, *install, "--dry-run")
    proposed = describe(app, "plan", *install)
    assert not proposed["needs_lock"]
    assert len(proposed["files"]) == (2 if pg else 3)
    registry = app / "registry.blood" if pg else app / "pkg/catalog_data/registry.blood"
    existing = registry.read_bytes()
    try:
        registry.write_bytes(existing + b"// local change\n")
        ledger = (app / "eagle.json").read_bytes()
        eagle(app, *install, code=2)
        assert (app / "eagle.json").read_bytes() == ledger
    finally:
        registry.write_bytes(existing)
    eagle(app, *install)
    eagle(app, *install, code=2)
    assert describe(app, "migrations") == original
    assert schema.read_bytes() == source
    eagle(app, "gen.json", "Library", "Book", "books")
    (app / "titles.sql").write_text("CREATE INDEX title_index ON books(title);\n")
    eagle(app, "gen.migration", "titles", "--sql", "titles.sql")
    listed = describe(app, "migrations")
    assert [row["name"] for row in listed] == ["create_books", "custom_titles"]
    assert listed[1]["version"] > 2
    assert b"eagle_step_titles_sql()," in registry.read_bytes()
    return app


def exercise(app, binary, pg):
    declarations = describe(app, "migrations")
    versions = [row["version"] for row in declarations]
    labels = [row["name"] for row in declarations]
    with database(app, pg) as (env, sql):
        options = ["--app", binary]
        if pg:
            sql("CREATE SCHEMA archive_data")
            sql("CREATE TABLE public.schema_migrations (marker TEXT)")
            prefix = "archive_data."
            exists = "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='archive_data'"
        else:
            path = Path(env["BLOOD_DB_PATH"])
            assert not path.exists()
            eagle(app, "migrations", "--status", *options, code=1, **env)
            assert not path.exists()
            prefix = ""
            sql("PRAGMA journal_mode=WAL")
            exists = "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        table = prefix + "schema_migrations"

        def report(states, *, extra=False):
            observed = describe(app, "migrations", "--status", *options, **env)
            assert [row["version"] for row in observed] == versions + ([999] if extra else [])
            assert [row["status"] for row in observed] == states
            assert [row["name"] for row in observed] == labels + ([""] if extra else [])
            assert all(set(row) == {"version", "name", "status"} for row in observed)
            fail = int(any(state != "applied" for state in states))
            check = describe(app, "migrations", "--check", *options, code=fail, **env)
            assert check == observed
            assert describe(app, "migrations") == declarations

        assert sql(exists) == "0"
        report(["pending", "pending"])
        assert sql(exists) == "0"
        assert "Applied 2 migrations" in eagle(app, "migrate", *options, **env)
        report(["applied", "applied"])
        assert sql(f"SELECT COUNT(*) FROM {table}") == "2"
        sql(f"UPDATE {table} SET name='private_value' WHERE version=1")
        report(["renamed", "applied"])
        sql(f"UPDATE {table} SET checksum='private_value' WHERE version=1")
        report(["changed", "applied"])
        sql(f"INSERT INTO {table} VALUES (999, 'private_value', 'private_checksum')")
        report(["changed", "applied", "unknown"], extra=True)
        sql(f"DELETE FROM {table} WHERE version=1")
        report(["out_of_order", "applied", "unknown"], extra=True)
        assert sql(f"SELECT COUNT(*) FROM {table} WHERE checksum='private_checksum'") == "1"
        # Do not silently ignore versions beyond the supported inventory.
        sql(f"""INSERT INTO {table} (version, name, checksum)
                WITH RECURSIVE seq(n) AS (SELECT 10000 UNION ALL SELECT n + 1 FROM seq WHERE n < 14094)
                SELECT n, 'private_value', 'private_checksum' FROM seq""")
        assert sql(f"SELECT COUNT(*) FROM {table}") == "4097"
        for flag in ["--status", "--check"]:
            result = eagle(app, "migrations", flag, *options, code=1, **env)
            assert "private_value" not in result and "private_checksum" not in result


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    pg = "--postgres" in sys.argv
    with TemporaryDirectory() as tmp:
        app = generate(Path(tmp), pg, revision)
        print("Verified migration status generator preflight, opt-in and later additions")
        if "--check" in sys.argv:
            eagle(app, "deps")
            command(app, "blood", "check", "--all-errors")
            binary = app / "server"
            command(app, "blood", "build", "catalog.main", "--dev", "--all-errors", "-o", binary)
            exercise(app, binary, pg)
            eagle(app, "test")
            print("Checked pending, applied, changed, renamed, out-of-order and unknown migrations")
