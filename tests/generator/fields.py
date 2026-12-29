"""Use generated native storage, API and forms with account-aware constraints."""

from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit

from fresh import command, eagle, listener, request
from resources import Inputs


def create(root, rev=None, *, split=False):
    extra = ["--rev", rev] if rev else []
    if split:
        extra += ["--split", "--typed"]
    eagle(root, "new", "reading", *extra)
    app = root / "reading"
    eagle(app, "gen.auth", "Accounts", "User", "users")
    eagle(app, "gen.socket", "--scope")
    eagle(app, "gen.resource", "Library", "Author", "authors", "name:unique", "external_id:uuid:unique",
          "born:date", "state:enum:draft:active", "--scope")
    eagle(app, "gen.schema", "Book", "books", "title:string:unique", "author_id:references:authors",
          "issued_at:utc_datetime", "--scope")
    eagle(app, "gen.resource", "Library", "Book", "books")
    eagle(app, "gen.json", "Public", "Country", "countries", "slug:unique")
    eagle(app, "gen.json", "Public", "Region", "regions", "country_id:references:countries", "name")
    eagle(app, "gen.context", "Public", "Capital", "capitals", "region_id:references:regions:unique", "name")
    eagle(app, "gen.embedded", "Bookmark", "ref:uuid", "seen:date", "stage:enum:pending:sent")
    eagle(app, "gen.schema", "Bad", "bad", "owner_id:references:authors", code=2)
    eagle(app, "gen.schema", "Bad", "bad", "owner_id:references:countries", "--scope", code=2)
    eagle(app, "gen.schema", "Bad", "bad", "state:enum:one:one", code=2)
    eagle(app, "gen.embedded", "Tag", "slug:unique", code=2)
    if split:
        eagle(app, "gen.pulse", "Library", "Book", "books")
    eagle(app, "deps")
    return app


class User:
    def __init__(self, port):
        self.port = port
        self.cookies = SimpleCookie()
        self.origin = f"http://127.0.0.1:{port}"
        self.token = ""

    def issue(self, method, path, *, body=None, headers=None, status=200):
        cookie = "; ".join(f"{key}={entry.value}" for key, entry in self.cookies.items())
        sent = {"Cookie": cookie, "Origin": self.origin, **(headers or {})}
        code, received, page = request(self.port, method, path, body, sent)
        # Don't echo application credentials or a proof URL in a failed check.
        assert code == status, (method, urlsplit(path).path, code, status)
        for value in received.get_all("Set-Cookie", []):
            self.cookies.load(value)
        return page, received

    def form(self, path, fields, status):
        body = urlencode({**fields, "_csrf_token": self.token})
        return self.issue("POST", path, status=status, body=body,
                          headers={"Content-Type": "application/x-www-form-urlencoded"})[0]

    def call(self, method, path, value=None, *, status=200, tag=None):
        sent = {"X-CSRF-Token": self.token, "Accept": "application/json", "Content-Type": "application/json"}
        if tag is not None:
            sent["If-Match"] = tag
        body = json.dumps(value) if value is not None else None
        page, headers = self.issue(method, "/api/" + path, body=body, headers=sent, status=status)
        return (json.loads(page) if page else None), headers.get("ETag")

    def login(self, address, mail):
        target = "/users/log-in"
        self.token = Inputs(self.issue("GET", target)[0]).values["_csrf_token"]
        self.form(target, {"email": address}, 200)
        deliveries = [json.loads(p.read_bytes()) for p in mail.glob("*.json")]
        link, = [urlsplit(item["body"]) for item in deliveries if item["address"] == address]
        assert f"{link.scheme}://{link.netloc}" == self.origin
        form = Inputs(self.issue("GET", link.path + "?" + link.query)[0]).values
        self.form("/users/confirm", form, 303)

    def sign_in(self, address, mail):
        self.login(address, mail)
        info = json.loads(self.issue("GET", "/users/scope")[0])
        self.token = info["csrf_token"]
        return info["subject"]


def issues(result):
    return {(item["field"], item["code"]) for item in result["errors"]}


def exercise(app, binary):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        mail = root / "mail"
        database = root / "library.sqlite3"
        with listener(app, binary, BLOOD_MAIL_PATH=str(mail), BLOOD_DB_PATH=str(database)) as port:
            first, second, public = User(port), User(port), User(port)
            subject = first.sign_in("first@example.test", mail)
            other = second.sign_in("second@example.test", mail)
            assert subject != other
            form = first.issue("GET", "/authors/new")[0]
            assert b'type="date"' in form and b'value="draft"' in form and b'value="active"' in form
            invalid = dict(name="N", external_id="invalid", born="2023-02-29", state="archived")
            errors, _ = first.call("POST", "authors", invalid, status=422)
            assert {entry["field"] for entry in errors["errors"]} == {"external_id", "born", "state"}
            uid = "11111111-AAAA-4C9D-AB25-222222222222"
            draft = dict(name="Dana", external_id=uid, born="2024-02-29", state="active")
            a, tag = first.call("POST", "authors", draft, status=201)
            b, _ = second.call("POST", "authors", draft, status=201)
            assert a["id"] != b["id"] and a["external_id"] == uid.lower()
            duplicates, _ = first.call("POST", "authors", {**draft, "name": "Other"}, status=422)
            assert issues(duplicates) == {("external_id", "unique")}
            duplicate_name = {**draft, "external_id": "22222222-aaaa-4c9d-ab25-222222222222"}
            html = first.form("/authors", {f"author[{key}]": value for key, value in duplicate_name.items()}, 422)
            assert b"Already in use." in html and b"Dana" in html

            book = dict(title="Private", author_id=a["id"], issued_at="2025-02-01T09:00:00+01:00")
            malformed, _ = first.call("POST", "books", {**book, "issued_at": "2025-02-01"}, status=422)
            assert issues(malformed) == {("issued_at", "utc_datetime")}
            denied, _ = second.call("POST", "books", book, status=422)
            missing, _ = second.call("POST", "books", {**book, "author_id": 999}, status=422)
            assert issues(denied) == {("author_id", "reference")} and denied == missing
            stored, book_tag = first.call("POST", "books", book, status=201)
            assert stored["issued_at"] == "2025-02-01T08:00:00Z"
            path = "books/" + str(stored["id"])
            errors, _ = first.call("PATCH", path, {"author_id": b["id"]}, tag=book_tag, status=422)
            assert errors == denied and first.call("GET", path)[0] == stored
            first.call("DELETE", "authors/" + str(a["id"]), tag=tag, status=409)
            first.call("DELETE", path, tag=book_tag, status=204)
            first.call("DELETE", "authors/" + str(a["id"]), tag=tag, status=204)

            def insert_same(_):
                return request(port, "POST", "/api/countries", '{"slug":"one"}',
                               {"Content-Type": "application/json"})[0]
            with ThreadPoolExecutor(max_workers=4) as pool:
                assert sorted(pool.map(insert_same, range(4))) == [201, 422, 422, 422]
            country, = public.call("GET", "countries")[0]["entries"]
            rid = country["id"]
            sibling, sibling_tag = public.call("POST", "countries", {"slug": "two"}, status=201)
            path = "countries/" + str(sibling["id"])
            errors, _ = public.call("PATCH", path, {"slug": "one"}, tag=sibling_tag, status=422)
            assert issues(errors) == {("slug", "unique")}
            assert public.call("GET", path) == (sibling, sibling_tag)
            public.call("DELETE", path, tag=sibling_tag, status=204)
            public.call("POST", "regions", {"country_id": rid, "name": "North"}, status=201)
            _, country_tag = public.call("GET", f"countries/{rid}")
            public.call("DELETE", f"countries/{rid}", tag=country_tag, status=409)

        with sqlite3.connect(database) as db:
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert db.execute("SELECT owner_subject FROM authors").fetchall() == [(other,)]
            columns = db.execute("PRAGMA foreign_key_list(books)").fetchall()
            assert {(row[3], row[4]) for row in columns} == {("owner_subject", "owner_subject"), ("author_id", "id")}


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp))
        binary = app / "server"
        command(app, "blood", "build", "reading.main", "--dev", "-o", binary, "--all-errors")
        exercise(app, binary)
        eagle(app, "test")
        print("Typed fields, concurrent uniqueness and account-bound references passed")
