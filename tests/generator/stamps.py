"""Automatic record times on real writes, with separate optimistic versions."""

from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import command, describe, eagle, listener, request
from migrations import database


def create(root, pg=False):
    flags = ["--database", "postgres"] if pg else ["--split", "--binary-id"]
    eagle(root, "new", "music", "--typed", *flags)
    app = root / "music"
    for args in [
        ["gen.embedded", "Note", "title"],
        ["gen.schema", "Track", "tracks", "inserted_at"],
        ["gen.schema", "Track", "tracks", "title", "--primary-key", "updated_at"],
        ["gen.schema", "Track", "tracks", "title", "--timestamps"],
    ]:
        eagle(app, *args, "--timestamps", code=2)
    eagle(app, "gen.schema", "Album", "albums", "name", "--timestamps")
    eagle(app, "gen.resource", "Library", "Album", "albums")
    eagle(app, "gen.json", "Library", "Track", "tracks", "title", "album_id:references:albums",
          "tags:array:string", "memo:redact", "--timestamps", "--primary-key", "track_key")
    eagle(app, "gen.pulse", "Library", "Track", "tracks")
    eagle(app, "gen.context", "Library", "Label", "labels", "name")
    eagle(app, "gen.json", "Library", "Label", "labels", "--timestamps", code=2)
    entries = describe(app, "tables")
    assert all(item["timestamp_type"] == "utc_datetime" for item in entries[:2])
    assert "timestamp_type" not in entries[-1]
    return app


def parse(value):
    assert value.endswith("Z")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def exercise(app, binary, pg=False):
    schemas = describe(app, "openapi", "--app", binary)["components"]["schemas"]
    for name in ("Album", "Track"):
        for field in ("inserted_at", "updated_at"):
            assert schemas[name]["properties"][field]["format"] == "date-time"
            assert field not in schemas[name + "Input"]["properties"]
            assert field not in schemas[name + "Input.Patch"]["properties"]
    with database(app, pg) as (env, sql):
        with listener(app, binary, **env) as port:
            client = User(port)
            before = datetime.now(timezone.utc)
            album, _ = client.call("POST", "albums", {"name": "Roots", "inserted_at": "spoof"}, status=201)
            data = {"album_id": album["id"], "title": "Sample", "tags": ["folk"], "memo": "internal"}
            item, tag = client.call("POST", "tracks", data, status=201)
            assert "memo" not in item
            for row in (album, item):
                assert row["inserted_at"] == row["updated_at"]
                assert before <= parse(row["inserted_at"]) <= datetime.now(timezone.utc)
            path = f"tracks/{item['id']}"
            # Isolate a successful update from the platform clock's resolution.
            sql("UPDATE tracks SET updated_at='2001-01-01T00:00:00Z'")
            fresh, etag = client.call("PATCH", path, {"title": "Edited", "updated_at": "spoof"}, tag=tag)
            assert fresh["inserted_at"] == item["inserted_at"]
            assert parse(item["updated_at"]) <= parse(fresh["updated_at"]) <= datetime.now(timezone.utc)
            assert fresh["version"] == 2
            client.call("PATCH", path, {"title": "Lost"}, status=412, tag=tag)
            assert sql("SELECT updated_at FROM tracks") == fresh["updated_at"]
            assert sql("SELECT inserted_at FROM tracks") == fresh["inserted_at"]
            status, _, form = request(port, "GET", "/tracks/new")
            assert status == 200 and b"[inserted_at]" not in form and b"[updated_at]" not in form
        with listener(app, binary, **env) as port:
            assert User(port).call("GET", path) == (fresh, etag)


if __name__ == "__main__":
    for pg in (False, True) if "--postgres" in sys.argv else (False,):
        with TemporaryDirectory() as tmp:
            app = create(Path(tmp), pg)
            eagle(app, "deps")
            eagle(app, "check", "--frozen")
            eagle(app, "build", "--frozen")
            exercise(app, app / "build" / "music", pg)
            assert "failed=0" in eagle(app, "test", "--frozen")
            print("Verified server-owned UTC timestamps on", "PostgreSQL" if pg else "SQLite")
