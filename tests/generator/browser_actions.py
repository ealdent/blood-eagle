"""Generate browser actions with configurable forms, overrides and pulse fallback."""

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from fields import User
from fresh import command, describe, eagle, listener, request
from resources import Inputs

KEY = "018f3c77-253c-7441-92e1-264171580006"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def create(root):
    options = ["--rev", sys.argv[sys.argv.index("--rev") + 1]] if "--rev" in sys.argv else []
    if "--postgres" in sys.argv:
        options += ["--database", "postgres"]
    eagle(root, "new", "catalog", "--split", "--typed", "--binary-id", *options)
    app = root / "catalog"
    initial = (app / "eagle.json").read_bytes()
    for selected in ("delete", "update,delete", "new", "edit", "show,update,new"):
        eagle(app, "gen.html", "Shelf", "Book", "books", "title", "--only", selected, code=2)
    assert (app / "eagle.json").read_bytes() == initial
    eagle(app, "gen.auth", "Accounts", "User", "users")
    eagle(app, "gen.html", "Shelf", "Book", "books", "title", "pin:redact:optional",
          "--scope", "--only", "index,show")
    eagle(app, "gen.json", "Shelf", "Book", "books", "--no-context", "--only", "create")
    eagle(app, "gen.pulse", "Shelf", "Book", "books", "--no-context")
    eagle(app, "gen.html", "Shelf", "Draft", "drafts", "title", "--only", "create")
    eagle(app, "gen.pulse", "Shelf", "Draft", "drafts", code=2)
    eagle(app, "gen.html", "Shelf", "Entry", "entries", "title", "--except", "delete")
    eagle(app, "gen.html", "Shelf", "Card", "cards", "title", "--only", "index,delete")
    eagle(app, "gen.pulse", "Shelf", "Card", "cards", "--no-context")
    eagle(app, "gen.html", "Shelf", "Note", "notes", "title", "code:redact:optional", "--only", "update")
    assert describe(app, "doctor", "--json")["ok"]
    web = app / "apps/catalog"
    assert "book_edit(" not in (web / "books_pages.blood").read_text()
    assert ".create(" not in (web / "books_html.blood").read_text()
    assert ".delete(" not in (web / "entries_html.blood").read_text()
    assert ".update(" not in (web / "cards_html.blood").read_text()
    assert ".Mutate(" not in (web / "drafts_html_links.blood").read_text()
    return app


def post(user, path, fields, status):
    return user.issue("POST", path, body=urlencode(fields), headers=FORM, status=status)[1]


def read_only(port, mail):
    user, other = User(port), User(port)
    user.sign_in("owner@example.test", mail)
    other.sign_in("second@example.test", mail)
    row, _ = user.call("POST", "books", {"title": "First & only", "pin": "private-data"}, status=201)
    assert "pin" not in row
    detail = "/books/" + row["id"]
    for target in ("/books", detail, "/pulse/books"):
        html = user.issue("GET", target)[0]
        assert b"First &amp; only" in html and b"private-data" not in html
        assert b"/books/new" not in html and b"/edit" not in html
        if target != "/pulse/books":
            assert b"<form" not in html
        if target != detail:
            assert detail.encode() in html
            assert b"First" not in other.issue("GET", target)[0]
    other.issue("GET", detail, status=404)
    assert request(port, "POST", detail)[0] in (404, 405)
    assert request(port, "POST", "/books")[0] in (404, 405)


def writes(port):
    user = User(port)
    draft = Inputs(user.issue("GET", "/drafts/new")[0]).values
    draft["draft[title]"] = "Submitted"
    assert post(user, "/drafts", draft, 303)["Location"] == "/drafts/new"
    assert request(port, "GET", "/drafts")[0] in (404, 405)

    # The override route for PATCH is installed. It cannot dispatch DELETE,
    # even with the correct forgery token and current version.
    page = "/entries/" + KEY
    detail = user.issue("GET", page)[0]
    assert b"/edit" in detail and b"Delete entry" not in detail
    edit = Inputs(user.issue("GET", page + "/edit")[0]).values
    denied = post(user, page, {**edit, "_method": "delete"}, 405)
    assert "PATCH" in denied["Allow"] and "DELETE" not in denied["Allow"]
    edit["entry[title]"] = "Updated entry"
    assert post(user, page, edit, 303)["Location"] == page
    assert b"Updated entry" in user.issue("GET", page)[0]

    # With no index or detail route, successful edits return to the form.
    note = "/notes/" + KEY
    fields = Inputs(user.issue("GET", note + "/edit")[0]).values
    assert fields["note[code]"] == ""
    fields["note[title]"] = "Updated note"
    assert post(user, note, fields, 303)["Location"] == note + "/edit"
    assert request(port, "GET", note)[0] in (404, 405)

    # This collection exposes POST override solely for deletion.
    card = "/cards/" + KEY
    pulse = user.issue("GET", "/pulse/cards")[0]
    assert b"Existing" in pulse and card.encode() not in pulse and b"/cards/new" not in pulse
    page = user.issue("GET", "/cards")[0]
    assert b"Delete card" in page and b"/edit" not in page and b"/cards/new" not in page
    remove = Inputs(page).values
    denied = post(user, card, {**remove, "_method": "patch", "card[title]": "Changed"}, 405)
    assert "DELETE" in denied["Allow"] and "PATCH" not in denied["Allow"]
    post(user, card, {**remove, "_csrf_token": ""}, 403)
    assert post(user, card, remove, 303)["Location"] == "/cards"
    assert b"No cards yet." in user.issue("GET", "/cards")[0]


@contextmanager
def database(app):
    if "--postgres" in sys.argv:
        from postgres import postgres
        with postgres() as db:
            yield {"BLOOD_DATABASE_URL": db.url}, db.sql
    else:
        path = app / "test.sqlite3"
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            def sql(text):
                row = db.execute(text).fetchone()
                return str(row[0]) if row else ""
            yield {"BLOOD_DB_PATH": str(path)}, sql


def verify(app):
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    if "--test" in sys.argv:
        assert "failed=0" in eagle(app, "test", "--frozen")
    eagle(app, "build", "--frozen")
    binary = app / "build/catalog"
    result = describe(app, "routes", "--check", "--app", binary)
    assert result["verified"] == result["checked"] and not result["errors"]
    with database(app) as (settings, sql):
        mail = app / "outbox"
        settings.update(BLOOD_MAIL_PATH=str(mail), BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip())
        command(app, binary, "migrate", **settings)
        for table in ("entries", "cards"):
            sql(f"INSERT INTO {table} (id, title) VALUES ('{KEY}', 'Existing')")
        sql(f"INSERT INTO notes (id, title, code) VALUES ('{KEY}', 'Original', 'private-value')")
        with listener(app, binary, **settings) as port:
            read_only(port, mail)
            writes(port)
        assert sql("SELECT title FROM drafts") == "Submitted"
        assert sql("SELECT title FROM entries") == "Updated entry"
        assert sql("SELECT count(*) FROM cards") == "0"
        assert sql("SELECT title FROM notes") == "Updated note"
        assert sql("SELECT code FROM notes") == "private-value"


if __name__ == "__main__":
    with TemporaryDirectory() as scratch:
        app = create(Path(scratch))
        print("Verified generated page, link and action selection")
        if "--check" in sys.argv:
            verify(app)
            print("Verified scoped browser reads, pulse navigation and protected selected writes")
