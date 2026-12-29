"""Round trip UUIDv7 resources through generated packages, HTTP and SQLite."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import UUID, RFC_4122

from fields import User, issues
from fresh import command, describe, eagle, listener, request
from resources import Inputs


def create(root, revision=None, split=True):
    pin = ["--rev", revision] if revision else []
    eagle(root, "new", "bad", "--binary-id", "--binary-id", code=2)
    assert not (root / "bad").exists()
    layout = ["--split"] if split else []
    eagle(root, "new", "shelves", *layout, "--binary-id", "--typed", *pin)
    app = root / "shelves"
    eagle(app, "gen.auth", "Accounts", "User", "users", "--persistent")
    eagle(app, "gen.json", "Library", "Author", "authors", "name:unique", "--scope")
    eagle(app, "gen.schema", "Book", "books", "title:unique", "year:integer",
          "author_id:references:authors", "--scope")
    eagle(app, "gen.resource", "Library", "Book", "books")
    eagle(app, "gen.pulse", "Library", "Book", "books")
    eagle(app, "gen.embedded", "Tag", "external:uuid")
    manifest = app / "eagle.json"
    before = manifest.read_bytes()
    assert json.loads(before)["id_type"] == "uuidv7"
    eagle(app, "gen.schema", "Other", "others", "name", "--binary-id", code=2)
    eagle(app, "gen.context", "Public", "Bad", "bad", "book_id:references:books", code=2)
    eagle(app, "gen.context", "Library", "Book", "books", "author_id:integer", code=2)
    assert manifest.read_bytes() == before
    data = app / "pkg" / "shelves_data" if split else app
    web = app / "apps" / "shelves" if split else app
    if split:
        deps = (data / "package.blood").read_text()
        assert 'name: "http"' not in deps
        assert "caps: [.Clock, .Random]" in deps
        assert "shelves_data.parse_resource_id(" in (web / "books_json.blood").read_text()
    assert "fn get(id: std.Uuid)" in (data / "library_books.blood").read_text()
    assert "Show(std.Uuid)" in (web / "books_json_links.blood").read_text()
    assert "Edit(std.Uuid)" in (web / "books_html_links.blood").read_text()
    assert "pulse.Registry<std.Uuid>" in (web / "books_pulse.blood").read_text()
    assert "id TEXT NOT NULL PRIMARY KEY" in (data / "book_schema.blood").read_text()
    assert "author_id TEXT NOT NULL" in (data / "book_schema.blood").read_text()
    assert "year INTEGER NOT NULL" in (data / "book_schema.blood").read_text()
    return app


def inspect(app, binary):
    options = ["--app", binary]
    inventory = describe(app, "routes", "--check", *options)
    assert inventory["checked"] == inventory["verified"] and not inventory["errors"]
    api = describe(app, "openapi", *options)
    schemas = api["components"]["schemas"]
    for model, key in [("Book", "id"), ("Author", "id"), ("BookInput", "author_id"),
                       ("BookInput.Patch", "author_id")]:
        field = schemas[model]["properties"][key]
        assert field["type"] == "string" and field["format"] == "uuid"
    assert schemas["Book"]["properties"]["year"]["type"] == "integer"
    assert schemas["Book"]["properties"]["version"]["type"] == "integer"
    assert schemas["BookPage"]["properties"]["next"]["anyOf"][0]["format"] == "uuid"
    for path, name in [("/api/books", "after"), ("/api/books/{id}", "id")]:
        parameters = api["paths"][path]["get"]["parameters"]
        field, = [item["schema"] for item in parameters if item["name"] == name]
        assert field == {"type": "string", "format": "uuid"}


def record_id(raw):
    value = UUID(raw)
    assert str(value) == raw and value.version == 7 and value.variant == RFC_4122
    return raw


def exercise(app, binary):
    inspect(app, binary)
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        mail = root / "mail"
        db = root / "shelves.sqlite3"
        env = dict(BLOOD_MAIL_PATH=str(mail), BLOOD_DB_PATH=str(db),
                   BLOOD_AUTH_PATH=str(root / "accounts"), BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip())
        with listener(app, binary, **env) as port:
            one, two = User(port), User(port)
            subject = one.sign_in("first@example.test", mail)
            assert two.sign_in("second@example.test", mail) != subject
            author, tag = one.call("POST", "authors", {"name": "Ada"}, status=201)
            aid = record_id(author["id"])
            assert one.call("GET", f"authors/{aid}") == (author, tag)
            author2, _ = two.call("POST", "authors", {"name": "Ada"}, status=201)
            assert aid != record_id(author2["id"])
            draft = {"title": "Calculations", "year": 1843, "author_id": aid}
            for invalid in ["7", "00000000-0000-0000-0000-000000000000",
                            "71a6ffd1-335b-4292-9138-caeeed33e6e0", "018f3c77-253c-7441-12e1-264171580006"]:
                one.call("GET", f"authors/{invalid}", status=400)
                one.issue("GET", f"/books/{invalid}", status=400)
                errors, _ = one.call("POST", "books", {**draft, "author_id": invalid}, status=422)
                assert ("author_id", "uuid") in issues(errors)
            errors, _ = two.call("POST", "books", draft, status=422)
            assert issues(errors) == {("author_id", "reference")}
            book, etag = one.call("POST", "books", {**draft, "author_id": aid.upper()}, status=201)
            bid = record_id(book["id"])
            path = f"books/{bid}"
            assert book == {**draft, "id": bid, "version": 1}
            two.call("GET", path, status=404)
            two.call("PATCH", path, {"title": "Other"}, tag=etag, status=404)
            two.call("DELETE", path, tag=etag, status=404)
            one.call("DELETE", f"authors/{aid}", tag=tag, status=409)
            duplicate, _ = one.call("POST", "books", draft, status=422)
            assert issues(duplicate) == {("title", "unique")}
            changed, new_tag = one.call("PATCH", path, {"title": "Notes"}, tag=etag)
            assert changed == {**book, "title": "Notes", "version": 2}
            one.call("PUT", path, draft, tag=etag, status=412)
            replaced, last_tag = one.call("PUT", path, draft, tag=new_tag)
            assert replaced == {**book, "version": 3}
            assert f'href="/{path}/edit"'.encode() in one.issue("GET", "/" + path)[0]
            edit = Inputs(one.issue("GET", "/" + path + "/edit")[0]).values
            assert edit["book[author_id]"] == aid and edit["book[year]"] == "1843"
            one.form("/" + path, {**edit, "book[title]": "Edited"}, status=303)
            updated, final_tag = one.call("GET", path)
            assert updated == {**book, "title": "Edited", "version": 4} and final_tag != last_tag
            assert one.call("GET", f"books?after={bid}")[0] == {"entries": [], "next": None}
            one.call("GET", "books?after=bad", status=400)
            one.issue("GET", "/books?after=bad", status=400)
            one.issue("GET", "/pulse/books?after=bad", status=400)

            # Cross a real keyset page boundary and verify the last visible
            # key is shared by JSON, HTML and pulse navigation.
            created = [bid]
            for i in range(39):
                saved, _ = one.call("POST", "books", {**draft, "title": f"Title {i}"}, status=201)
                created.append(record_id(saved["id"]))
            # One database owner receives writes from multiple HTTP workers.
            # Dispatch and response order can differ from insertion order.
            cookie = "; ".join(f"{key}={entry.value}" for key, entry in one.cookies.items())
            headers = {"Cookie": cookie, "Origin": one.origin, "X-CSRF-Token": one.token,
                       "Accept": "application/json", "Content-Type": "application/json"}

            def create_book(n):
                payload = json.dumps({**draft, "title": f"More {n}"})
                code, _, body = request(port, "POST", "/api/books", payload, headers)
                assert code == 201
                return record_id(json.loads(body)["id"])

            with ThreadPoolExecutor(max_workers=4) as pool:
                created.extend(sorted(pool.map(create_book, range(12))))
            assert created == sorted(set(created))
            first = one.call("GET", "books")[0]
            cursor = first["next"]
            assert cursor == created[49]
            assert [row["id"] for row in first["entries"]] == created[:50]
            end = one.call("GET", f"books?after={cursor}")[0]
            assert end["next"] is None and [row["id"] for row in end["entries"]] == created[50:]
            assert two.call("GET", "books")[0]["entries"] == []
            for base in ("/books", "/pulse/books"):
                assert f"{base}?after={cursor}".encode() in one.issue("GET", base)[0]
            page = one.issue("GET", f"/pulse/books?after={cursor}")[0]
            fields = Inputs(page).values
            assert fields["after"] == cursor and created[-1].encode() in page
            one.form("/pulse/books/events", fields, status=303)

        with listener(app, binary, **env) as port:
            reopened = User(port)
            reopened.cookies, reopened.token = one.cookies, one.token
            assert json.loads(reopened.issue("GET", "/users/scope")[0])["subject"] == subject
            assert reopened.call("GET", path) == (updated, final_tag)
            reopened.call("DELETE", path, tag=final_tag, status=204)
            reopened.call("GET", path, status=404)
        with sqlite3.connect(db) as conn:
            rows = conn.execute("SELECT id, author_id FROM books ORDER BY id").fetchall()
            assert rows == [(key, aid) for key in created[1:]]
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
            try:
                conn.execute("UPDATE books SET id='7' WHERE id=?", (created[-1],))
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError("SQLite accepted a non-UUID key")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        app = create(Path(temp))
        eagle(app, "deps")
        command(app, "blood", "check", "--all-errors")
        binary = app / "server"
        command(app, "blood", "build", "shelves.main", "--dev", "--all-errors", "-o", binary)
        exercise(app, binary)
        eagle(app, "test")
        print("UUIDv7 keys, scoped references, pagination and restart passed")
