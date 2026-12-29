"""Exercise generated pulse edits, replay handling, redaction and ordinary pages."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlencode

from fields import User
from fresh import command, describe, eagle, listener
from resources import Inputs


ROOT = "/office/pulse/books"
SECRET = "keep-private-219"


def create(directory, scoped, revision, pages=False, push=False):
    layout = ["--split", "--binary-id", "--typed", "--db-workers", "2", "--db-wait-ms", "350"] if scoped else ["--workspace"]
    if revision:
        layout.extend(["--rev", revision])
    eagle(directory, "new", "press", *layout)
    project = directory / "press"
    if scoped:
        eagle(project, "gen.auth", "Accounts", "User", "users")
    policy = ["--scope"] if scoped else []
    draft = ["gen.pulse", "Library", "Book", "books", "title:unique", "notes:optional", "pin:redact",
             "--web", "Office", *policy]
    original = (project / "eagle.json").read_bytes()
    for args in (["--forms"], ["--forms", "--javascript", "--forms"],
                 ["--javascript", "--validate-on-change"],
                 ["--javascript", "--pages"], ["--pages", "--forms", "--javascript", "--pages"],
                 ["--validate-on-change", "--forms", "--javascript", "--validate-on-change"]):
        eagle(project, *draft, *args, code=2)
        assert (project / "eagle.json").read_bytes() == original
    draft.extend(["--validate-on-change", "--javascript", "--forms"])
    if pages:
        draft.append("--pages")
    if push:
        draft.append("--push")
    plan = describe(project, "plan", "--source", *draft)
    action, = [item["source"] for item in plan["files"] if item["path"].endswith("/books_pulse_forms.blood")]
    assert "book_pulse_write(" in action and "draft" in action
    assert "@key@" not in action and "@pulse_cursor@" not in action
    eagle(project, *draft)
    pulse, = [row for row in describe(project, "guide", "Book", "--json")["features"] if row["kind"] == "pulse"]
    assert pulse["validate_on_change"] == ["title", "notes"]
    if pages:
        assert pulse["page_routes"] == [ROOT + path for path in ("", "/new", "/{id}", "/{id}/edit")]
    else:
        assert "page_routes" not in pulse
    eagle(project, "gen.json", "Library", "Book", "books")
    assert describe(project, "doctor", "--json")["ok"]
    return project


class Stream:
    def __init__(self, user):
        self.user = user
        page, _ = user.issue("GET", ROOT)
        self.fields = Inputs(page).values
        assert self.fields["version"] == "0" and self.fields["after"]
        assert b'data-live-click="new"' in page
        assert SECRET.encode() not in page

    def validate(self, field, value, status=200, *, token=None, accept="application/json", extra=()):
        # Check one field without disclosing a record ID, revision, other
        # fields or any existing data. No request owns the editor.
        data = [("_csrf_token", token or self.fields["_csrf_token"]), ("event", "validate"),
                ("field", field), ("value", value), *extra]
        page, headers = self.user.issue(
            "POST", ROOT + "/events", body=urlencode(data), status=status,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": accept},
        )
        assert SECRET.encode() not in page
        if status == 200:
            assert headers["Cache-Control"] == "private, no-store"
            result = json.loads(page)
            assert isinstance(result, list) and all(isinstance(text, str) for text in result)
            return result

    def send(self, event, status=200, **attrs):
        request = {**self.fields, "event": event, **attrs}
        page, headers = self.user.issue(
            "POST", ROOT + "/events", body=urlencode(request), status=status,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        assert SECRET.encode() not in page
        if status == 504:
            assert headers["X-Command-Outcome"] == "unconfirmed"
        if status not in (200, 409):
            return None
        assert headers["Cache-Control"] == "private, no-store"
        patch = json.loads(page)
        if status == 409:
            assert patch["reset"] and patch["version"] == int(self.fields["version"])
        else:
            assert patch["base"] == int(self.fields["version"])
            assert patch["version"] == patch["base"] + (0 if event == "sync" else 1)
            self.fields["version"] = str(patch["version"])
        return {row["key"]: row["markup"] for row in patch["changes"]["write"]}


def inspect_pages(reader, key, scoped, port, mail):
    show = ROOT + "/" + key
    for path, marker in ((ROOT + "/new", b"new"), (show, b"show"), (show + "/edit", b"edit")):
        document, headers = reader.issue("GET", path)
        assert b'data-pulse-page="' + marker + b'"' in document
        assert headers["Cache-Control"] == "private, no-store"
        assert SECRET.encode() not in document
        assert b"One &lt;chapter&gt;" in document
    edit, _ = reader.issue("GET", show + "/edit?return_to=show")
    assert b"?return_to=show" in edit and b'data-live-click="show"' in edit
    reader.issue("GET", show + "/edit?return_to=show&return_to=show", status=400)
    reader.issue("GET", ROOT + "/bad/edit", status=400)
    reader.issue("GET", ROOT + "/0", status=400)
    stream = Stream(reader)
    stream.send("show", 400, value="bad")
    detail = stream.send("show", value=key)["editor"]
    assert "<dt>Title</dt>" in detail and "One &lt;chapter&gt;" in detail
    assert "<dt>Pin</dt>" not in detail
    assert stream.send("refresh", shown=key) == {}
    editor = stream.send("edit", value=key, return_to="show")["editor"]
    assert "?return_to=show" in editor
    invalid = stream.send("update", value=key, record_version=1, return_to="show",
                          **{"book[title]": "", "book[pin]": SECRET})["editor"]
    assert "errors" in invalid and "?return_to=show" in invalid
    assert 'data-live-click="new"' in stream.send("cancel")["editor"]
    if scoped:
        stranger = User(port)
        stranger.sign_in("viewer@example.test", mail)
        for path in (show, show + "/edit"):
            missing, _ = stranger.issue("GET", path, status=404)
            assert b"chapter" not in missing and SECRET.encode() not in missing
        foreign = Stream(stranger)
        assert "Record unavailable." in foreign.send("show", value=key)["editor"]
        assert "chapter" not in json.dumps(foreign.send("refresh", shown=key))


def exercise(project, server, scoped, pages=False):
    report = describe(project, "routes", "--check", "--app", server)
    assert report["verified"] == report["checked"] and not report["errors"]
    details = describe(project, "inspect", "POST", ROOT + "/events", "--app", server)
    assert details["handler"] == "books.events" and "book_pulse_write" in json.dumps(details)
    assert "book_pulse_validate" in json.dumps(details) and "BookPulseRoute.to_path" in json.dumps(details)
    origin = "https://books.example.test"
    inventory = describe(project, "routes", "--examples", origin, "--app", server)
    urls = {item["helper"].split(".")[1]: item for item in inventory if item["helper"].startswith("BookPulseRoute.")}
    expected = {"Index", "Page", "Events", "Client"}
    if pages:
        expected.update(["New", "Show", "Edit"])
        assert urls["New"]["path"] == ROOT + "/new"
        assert urls["Edit"]["url"] == urls["Show"]["url"] + "/edit"
    assert set(urls) == expected
    assert urls["Index"]["path"] == ROOT and urls["Page"]["path"].startswith(ROOT + "?after=")
    assert urls["Events"]["method"] == "POST" and urls["Events"]["path"] == ROOT + "/events"
    assert urls["Client"]["url"] == origin + ROOT + "/client.js"
    for item in urls.values():
        info = describe(project, "inspect", item["method"], item["path"], "--app", server)
        assert info["id"] == item["id"] and "BookPulseRoute.to_path" in json.dumps(info)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        mail = root / "mail"
        database = root / "books.sqlite3"
        with listener(project, server, BLOOD_MAIL_PATH=str(mail), BLOOD_DB_PATH=str(database),
                      BLOOD_WORKERS="4", BLOOD_THREADS="4") as port:
            reader = User(port)
            if scoped:
                reader.sign_in("reader@example.test", mail)
            left, right = Stream(reader), Stream(reader)
            assert left.fields["stream"] != right.fields["stream"]
            version = left.fields["version"]
            left.validate("title", "sample", 403, token="wrong")
            left.validate("title", "sample", 406, accept="text/html")
            left.validate("title", "sample", 400, extra=[("value", "second")])
            left.validate("title", "sample", 400, extra=[("field", "pin")])
            left.validate("title", "sample", 400, extra=[("book[pin]", SECRET)])
            left.validate("pin", SECRET, 400)
            left.validate("unknown", "sample", 400)
            assert left.validate("title", "    ")
            assert left.validate("title", "Valid") == []
            assert left.validate("notes", "") == []
            assert not reader.call("GET", "books")[0]["entries"]
            left.send("create", 403, _csrf_token="wrong")
            left.send("other", 400)
            left.send("edit", 400, value="0")
            left.send("delete", 400, value="bad")
            left.send("refresh", 400, after="bad")
            assert left.fields["version"] == version
            fresh = left.send("new")
            assert set(fresh) == {"editor"} and 'data-live-submit="create"' in fresh["editor"]
            invalid = left.send("create", **{"book[title]": "", "book[pin]": SECRET})
            assert "errors" in invalid["editor"] and "password" in invalid["editor"]
            draft = {"book[title]": "One <chapter>", "book[notes]": "", "book[pin]": SECRET}
            version = left.fields["version"]
            created = left.send("create", **draft)
            record, = [(key, value) for key, value in created.items() if key.startswith("record-")]
            assert "One &lt;chapter&gt;" in record[1]
            key = record[0].removeprefix("record-")
            assert 'data-live-click="edit"' in record[1] and f'data-live-click-value="{key}"' in record[1]
            if pages:
                inspect_pages(reader, key, scoped, port, mail)
            retry = {**draft, "book[title]": "Duplicate"}
            left.send("create", 409, version=version, **retry)
            assert left.send("sync") == {}
            assert len(reader.call("GET", "books")[0]["entries"]) == 1
            assert "Already in use." in right.send("create", **draft)["editor"]
            assert 'data-live-click="new"' in right.send("cancel")["editor"]
            assert set(right.send("refresh")) == {record[0]}
            for stream in (left, right):
                edit = stream.send("edit", value=key)["editor"]
                assert 'data-live-submit="update"' in edit and 'data-live-submit="delete"' in edit
                assert Inputs(edit.encode()).values["version"] == "1"
                assert stream.send("refresh") == {}
            updates = {"book[title]": "Second edition", "book[notes]": "Ready", "book[pin]": ""}
            left.send("update", 400, value=key, **updates)
            changed = left.send("update", value=key, record_version=1, **updates)
            assert "Second edition" in changed[record[0]] and "Version 2" in changed[record[0]]
            # Unique checks and foreign keys belong to the write. A
            # validation query cannot reveal another account's rows.
            assert left.validate("title", "Second edition") == []
            assert set(right.send("refresh")) == {record[0]}
            older = right.send("update", value=key, record_version=1, **retry)
            assert "This record changed" in older["editor"]
            with closing(sqlite3.connect(database)) as check:
                assert check.execute("SELECT version,title,notes,pin FROM books").fetchone() == (
                    2, "Second edition", "Ready", SECRET,
                )
            if scoped:
                visitor = User(port)
                visitor.sign_in("visitor@example.test", mail)
                other = Stream(visitor)
                other.send("refresh", 410, stream=left.fields["stream"])
                assert "Record unavailable." in other.send("edit", value=key)["editor"]
                for action in ("update", "delete"):
                    other.send("cancel")
                    missing = other.send(action, value=key, record_version=2, **draft)
                    assert "Record unavailable." in missing["editor"]
                assert not visitor.call("GET", "books")[0]["entries"]
                assert reader.call("GET", "books/" + key)[0]["version"] == 2
            left.send("edit", value=key)
            assert "This record changed" in left.send("delete", value=key, record_version=1)["editor"]
            left.send("delete", value=key, record_version=2)
            assert not reader.call("GET", "books")[0]["entries"]
            assert "Record unavailable." in right.send("edit", value=key)["editor"]
            if scoped:
                # The database has claimed the command and can still commit
                # after a caller timeout. Consume this stream revision once.
                with closing(sqlite3.connect(database)) as gate:
                    gate.execute("BEGIN IMMEDIATE")
                    try:
                        left.send("create", 504, **draft)
                        assert gate.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0
                        revision = left.fields["version"]
                        left.fields["version"] = str(int(revision) + 1)
                        conflict = left.send("create", 409, version=revision, **retry)
                        assert "Write not confirmed" in conflict["editor"]
                    finally:
                        gate.rollback()
                    deadline = monotonic() + 5
                    while gate.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0:
                        assert monotonic() < deadline
                        sleep(0.01)
                    assert gate.execute("SELECT title FROM books").fetchall() == [(draft["book[title]"],)]
                reader.form("/users/log-out", {}, 303)
                left.send("refresh", 401)
            else:
                # A separately written record can exceed the application
                # input limit. Force the post-commit rendering path to fail.
                with closing(sqlite3.connect(database)) as fixture, fixture:
                    fixture.execute("INSERT INTO books(title, pin) VALUES (?, ?)", ("x" * 131073, SECRET))
                revision = left.fields["version"]
                recovered = left.send("create", **draft)
                assert "Refresh to see current data" in recovered["editor"]
                stale = left.send("create", 409, version=revision, **retry)
                assert stale["editor"] == recovered["editor"]
                with closing(sqlite3.connect(database)) as fixture, fixture:
                    count = fixture.execute("DELETE FROM books WHERE length(title) > 131072").rowcount
                    assert count == 1
                    rows = fixture.execute("SELECT id,title FROM books").fetchall()
                    assert len(rows) == 1 and rows[0][1] == draft["book[title]"]
                left.send("delete", value=rows[0][0], record_version=1)
            if os.environ.get("EAGLE_BROWSER") == "1":
                subprocess.run(
                    ["node", str(Path(__file__).with_suffix(".mjs"))],
                    env=dict(os.environ, BLOOD_PORT=str(port), TEST_MAILBOX=str(mail) if scoped else "",
                             PULSE_PAGES="1" if pages else ""),
                    timeout=90, check=True,
                )


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    scoped = "--scope" in sys.argv
    with TemporaryDirectory() as tmp:
        pages = "--pages" in sys.argv
        project = create(Path(tmp), scoped, revision, pages, "--push" in sys.argv)
        print("Verified pulse form prerequisites and ownership metadata")
        if "--check" in sys.argv:
            eagle(project, "deps")
            command(project, "blood", "check", "--all-errors")
            server = project / "server"
            command(project, "blood", "build", "press.main", "--dev", "--all-errors", "-o", server)
            exercise(project, server, scoped, pages)
            eagle(project, "test")
            print("Generated pulse creates, conflicts, replay, redaction and deletion passed")
