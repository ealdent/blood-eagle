"""Native vectors, browser form fields, JSON contracts and SQLite storage."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from fields import User, issues
from fresh import command, describe, eagle, listener, request
from resources import Inputs


def create(root, split=True):
    layout = ["--split", "--binary-id"] if split else []
    eagle(root, "new", "playlist", "--typed", *layout)
    app = root / "playlist"
    eagle(app, "gen.resource", "Gallery", "Album", "albums", "tags:array:string:unique",
          "positions:array:integer", "ratings:array:float", "flags:array:boolean",
          "notes:redact:array:str", "--primary-key", "album_key", "--table", "current_albums")
    eagle(app, "gen.pulse", "Gallery", "Album", "albums")
    eagle(app, "gen.json", "Gallery", "Track", "tracks", "album_id:references:albums", "spans:array:int")
    eagle(app, "gen.embedded", "Preferences", "labels:array:text")
    before = (app / "eagle.json").read_bytes()
    for spec in ("tags:array", "tags:array:string:array", "tags:array:array:bool", "tags:array:references:albums"):
        eagle(app, "gen.schema", "Bad", "bad", spec, code=2)
    eagle(app, "gen.schema", "AlbumSqlRow", "conflict", "name", code=2)
    assert (app / "eagle.json").read_bytes() == before
    fields = describe(app, "tables", "Album")[0]["fields"]
    assert [f["kind"] for f in fields] == [
        "array:str:unique", "array:i64", "array:f64", "array:bool", "redact:array:str",
    ]
    return app


def exercise(app, binary):
    opts = ["--app", binary]
    checked = describe(app, "routes", "--check", *opts)
    assert checked["verified"] == checked["checked"] and not checked["errors"]
    schemas = describe(app, "openapi", *opts)["components"]["schemas"]
    expected = {"tags": "string", "positions": "integer", "ratings": "number", "flags": "boolean", "notes": "string"}
    for obj in ("Album", "AlbumInput", "AlbumInput.Patch"):
        fields = schemas[obj]["properties"]
        for name, kind in expected.items():
            if obj == "Album" and name == "notes":
                assert name not in fields
                continue
            assert fields[name]["type"] == "array" and fields[name]["items"]["type"] == kind
            assert "64" in fields[name]["description"]
            if kind == "string":
                assert fields[name]["items"]["maxLength"] == 255
    payload = {"tags": [" <draft> ", 'A "track"', "案", "two\nlines"], "positions": [0, -5, 2**53 + 1],
               "ratings": [2.5, 1.25], "flags": [False, True], "notes": ["do-not-show"]}
    exposed = {k: v for k, v in payload.items() if k != "notes"}
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "media.sqlite3"
        with listener(app, binary, BLOOD_DB_PATH=str(db)) as port:
            client = User(port)
            created, etag = client.call("POST", "albums", payload, status=201)
            assert created == {**exposed, "id": created["id"], "version": 1}
            path = f"albums/{created['id']}"
            assert client.call("GET", path) == (created, etag)
            assert client.call("GET", "albums")[0]["entries"] == [created]
            conflict, _ = client.call("POST", "albums", payload, status=422)
            assert issues(conflict) == {("tags", "unique")}
            for invalid in ([""], ["x" * 256], ["x"] * 65):
                result, _ = client.call("PATCH", path, {"tags": invalid}, tag=etag, status=422)
                assert ("tags", "array") in issues(result)
            for invalid in ("[]", [42], ["hello", None], [["nested"]], {}):
                client.call("PATCH", path, {"tags": invalid}, tag=etag, status=400)
            client.call("PATCH", path, {"tags": None}, tag=etag, status=422)
            updated, tag = client.call("PATCH", path, {"positions": []}, tag=etag)
            assert updated == {**created, "positions": [], "version": 2}
            client.call("PATCH", path, {"positions": [1]}, tag=etag, status=412)
            page, _ = client.issue("GET", "/" + path + "/edit")
            assert b"JSON array of strings" in page and b"do-not-show" not in page
            fields = Inputs(page).values
            client.token = fields["_csrf_token"]
            assert json.loads(fields["album[tags]"]) == payload["tags"]
            assert json.loads(fields["album[positions]"]) == []
            assert not fields["album[notes]"]
            client.form("/" + path, {**fields, "album[flags]": "[true,"}, 422)
            client.form("/" + path, {**fields, "album[flags]": "[ true, false ]"}, 303)
            client.form("/" + path, fields, 409)
            latest, next_tag = client.call("GET", path)
            assert next_tag != tag and latest == {**updated, "flags": [True, False], "version": 3}
            pulse, _ = client.issue("GET", "/pulse/albums")
            assert b"<draft>" not in pulse and b"do-not-show" not in pulse and b"draft" in pulse
            track = {"album_id": created["id"], "spans": [1, 2, 3]}
            item, _ = client.call("POST", "tracks", track, status=201)
            assert item == {**track, "id": item["id"], "version": 1}
        with closing(sqlite3.connect(db)) as conn:
            tags, flags, notes = conn.execute("SELECT tags, flags, notes FROM current_albums").fetchone()
            assert json.loads(tags) == payload["tags"] and flags == "[true,false]"
            assert json.loads(notes) == payload["notes"]
        with listener(app, binary, BLOOD_DB_PATH=str(db)) as port:
            assert User(port).call("GET", path) == (latest, next_tag)
        # Simulate an external writer storing an out-of-policy vector.
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("UPDATE current_albums SET tags=?", (json.dumps(["x"] * 65),))
            conn.commit()
        with listener(app, binary, BLOOD_DB_PATH=str(db)) as port:
            code, _, body = request(port, "GET", "/api/" + path)
            assert code == 503 and b"do-not-show" not in body


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        app = create(Path(temp))
        eagle(app, "deps")
        command(app, "blood", "check", "--all-errors")
        binary = app / "server"
        command(app, "blood", "build", "playlist.main", "--dev", "--all-errors", "-o", binary)
        exercise(app, binary)
        eagle(app, "test")
        print("Typed arrays, HTML, pulse labels, parent fixtures, JSON and storage checks passed")
