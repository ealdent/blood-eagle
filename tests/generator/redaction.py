"""Generated readers, forms and pulse updates must never echo redacted values."""

from contextlib import closing
from html.parser import HTMLParser
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from fields import User, issues
from fresh import command, describe, eagle, listener
from resources import Inputs


class Controls(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.passwords = {}
        self.feed(page.decode())

    def handle_starttag(self, name, attrs):
        props = dict(attrs)
        if name == "input" and props.get("type") == "password":
            self.passwords[props["name"]] = props


def create(root, split=True):
    layout = ["--split", "--binary-id"] if split else []
    eagle(root, "new", "vault", "--typed", *layout)
    app = root / "vault"
    eagle(app, "gen.auth", "Accounts", "User", "users")
    eagle(app, "gen.resource", "Library", "Note", "notes", "content:redact", "title",
          "pin:integer:redact", "contact:unique:redact", "--scope", "--primary-key", "note_pk")
    eagle(app, "gen.pulse", "Library", "Note", "notes")
    eagle(app, "gen.pulse", "Public", "Memo", "memos", "code:redact")
    eagle(app, "gen.json", "Public", "Memo", "memos")
    eagle(app, "gen.embedded", "Contact", "label", "address:string:redact")
    before = (app / "eagle.json").read_bytes()
    eagle(app, "gen.schema", "Bad", "bad", "value:redact:redact", code=2)
    eagle(app, "gen.schema", "Bad", "bad", "state:enum:saved:redact", code=2)
    eagle(app, "gen.context", "Library", "Note", "notes", "content", "title", "pin:integer", "contact:unique", code=2)
    assert (app / "eagle.json").read_bytes() == before
    fields = describe(app, "tables", "Note")[0]["fields"]
    assert fields[0]["kind"] == "redact:str" and fields[-1]["kind"] == "redact:str:unique"
    return app


def exercise(app, binary):
    opts = ["--app", binary]
    report = describe(app, "routes", "--check", *opts)
    assert report["verified"] == report["checked"] and not report["errors"]
    doc = describe(app, "openapi", *opts)["components"]["schemas"]
    visible = {"id", "version", "title"}
    hidden = {"content", "pin", "contact"}
    assert set(doc["Note"]["properties"]) == visible
    assert set(doc["Memo"]["properties"]) == {"id", "version"}
    for model in ("NoteInput", "NoteInput.Patch"):
        assert set(doc[model]["properties"]) == hidden | {"title"}
        for field in hidden:
            assert "writes only" in doc[model]["properties"][field]["description"]

    original = {"title": "First entry", "content": "never-print-3217",
                "pin": 99361472, "contact": "private-address@example.test"}
    changed = "never-print-8461"

    def withheld(body):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        for value in (original["content"], changed, str(original["pin"]), original["contact"]):
            assert value.encode() not in body

    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        db, mail = root / "vault.sqlite3", root / "mail"
        with listener(app, binary, BLOOD_MAIL_PATH=str(mail), BLOOD_DB_PATH=str(db)) as port:
            client = User(port)
            client.sign_in("owner@example.test", mail)
            record, tag = client.call("POST", "notes", original, status=201)
            assert set(record) == visible and record["title"] == original["title"]
            path = f"notes/{record['id']}"
            assert client.call("GET", path) == (record, tag)
            listing, _ = client.call("GET", "notes")
            assert listing["entries"] == [record]
            withheld(listing)
            for target in ["/notes", "/" + path, "/pulse/notes", "/" + path + "/edit"]:
                page, _ = client.issue("GET", target)
                withheld(page)
                assert original["title"].encode() in page
            new, _ = client.issue("GET", "/notes/new")
            edit, _ = client.issue("GET", "/" + path + "/edit")
            for page, required in ((new, True), (edit, False)):
                controls = Controls(page).passwords
                assert set(controls) == {f"note[{name}]" for name in hidden}
                for attrs in controls.values():
                    assert "value" not in attrs and ("required" in attrs) == required
            fields = Inputs(new).values
            failed = client.form("/notes", {
                **fields, "note[title]": "", "note[content]": original["content"],
                "note[contact]": original["contact"], "note[pin]": str(original["pin"]),
            }, status=422)
            withheld(failed)
            conflict, _ = client.call("POST", "notes", original, status=422)
            assert issues(conflict) == {("contact", "unique")}
            withheld(conflict)
            invalid, _ = client.call("PATCH", path, {"content": None}, tag=tag, status=422)
            withheld(invalid)
            retained, next_tag = client.call("PATCH", path, {"title": "Second entry"}, tag=tag)
            assert retained == {**record, "title": "Second entry", "version": 2}
            replaced, final_tag = client.call("PATCH", path, {"content": changed}, tag=next_tag)
            assert replaced == {**retained, "version": 3}
            client.call("PUT", path, {"title": "No secrets"}, tag=final_tag, status=422)
            edit, _ = client.issue("GET", "/" + path + "/edit")
            withheld(edit)
            # Editing an ordinary field with all hidden controls blank keeps
            # their prior values. A stale version still fails.
            update = {**Inputs(edit).values, "note[title]": "Third entry"}
            client.form("/" + path, update, status=303)
            client.form("/" + path, update, status=409)
            public, _ = client.call("GET", path)
            assert public == {**record, "title": "Third entry", "version": 4}
            memo, _ = client.call("POST", "memos", {"code": changed}, status=201)
            assert set(memo) == {"id", "version"}
            for target in ["/memos", "/pulse/memos", f"/memos/{memo['id']}", f"/memos/{memo['id']}/edit"]:
                page, _ = client.issue("GET", target)
                withheld(page)
                if target.endswith("/memos"):
                    assert f"Record {memo['id']}".encode() in page
        # Redaction is output policy. Stored values remain plaintext.
        with closing(sqlite3.connect(db)) as conn:
            values = conn.execute("SELECT content, pin, contact FROM notes").fetchall()
            assert values == [(changed, original["pin"], original["contact"])]


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        app = create(Path(temp))
        eagle(app, "deps")
        command(app, "blood", "check", "--all-errors")
        binary = app / "server"
        command(app, "blood", "build", "vault.main", "--dev", "--all-errors", "-o", binary)
        exercise(app, binary)
        eagle(app, "test")
        print("Write-only fields, forms, OpenAPI, SQLite and pulse output passed")
