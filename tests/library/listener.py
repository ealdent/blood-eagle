"""Exercise Common Shelf across native HTTP clients and restarts."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from html.parser import HTMLParser
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode, urlsplit


HOST = "127.0.0.1"
BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/library").resolve()
SECRET = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


class Fields(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.values = {}
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            field = dict(attrs)
            self.values[field["name"]] = field.get("value", "")


class Client:
    def __init__(self, port, process=None, log=None):
        self.log = log
        self.port = port
        self.process = process
        self.cookie = None
        self.draining = False

    def events(self):
        # Inspect only complete lines and leave the server's file offset alone.
        fd = self.log.fileno()
        payload = os.pread(fd, os.fstat(fd).st_size, 0)
        return [json.loads(line) for line in payload.split(b"\n")[:-1] if line]

    def begin_drain(self):
        # Send SIGTERM once. The application can be joining its last worker
        # after the final HTTP reply, with the signal handler already gone.
        if not self.draining and self.process.poll() is None:
            self.process.terminate()
            self.draining = True

    def request(self, method, path, expected, data=None, headers=None):
        conn = HTTPConnection(HOST, self.port, timeout=10)
        try:
            options = dict(headers or {})
            if self.cookie:
                options["Cookie"] = self.cookie
            if data is not None:
                if path.startswith("/api/"):
                    data = json.dumps(data)
                    options["Content-Type"] = "application/json"
                else:
                    data = urlencode(data)
                    options["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request(method, path, data, options)
            response = conn.getresponse()
            raw = response.read().decode()
            assert response.status in expected, (method, path, response.status, raw[:240])
            if cookie := response.getheader("Set-Cookie"):
                self.cookie = cookie.split(";", 1)[0]
            return raw, response
        finally:
            conn.close()


def database_env(database):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_LIBRARY_")}
    env["BLOOD_SESSION_KEY"] = SECRET
    if isinstance(database, (Path, str)):
        env["BLOOD_LIBRARY_PATH"] = str(database)
    else:
        env["BLOOD_LIBRARY_POSTGRES"] = database.url
    return env


@contextmanager
def running(path, *, readers=None, writers=None, split=None, per_book=None, linked=False):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = dict(database_env(path), BLOOD_PORT=str(port), BLOOD_PUBLIC_ORIGIN=f"http://{HOST}:{port}")
    if readers is not None:
        env["BLOOD_LIBRARY_READERS"] = str(readers)
    if writers is not None:
        env["BLOOD_LIBRARY_WRITERS"] = str(writers)
    if per_book is not None:
        env["BLOOD_LIBRARY_PER_BOOK"] = str(per_book)
    if split is not None:
        env["BLOOD_LIBRARY_SPLIT"] = "true" if split else "false"
    with tempfile.TemporaryFile(mode="w+") as log:
        with subprocess.Popen([BINARY, "linked" if linked else "serve"], env=env, stdout=log, stderr=log) as proc:
            client = Client(port, proc, log)
            try:
                deadline = monotonic() + 10
                while proc.poll() is None and monotonic() < deadline:
                    try:
                        with socket.create_connection((HOST, port), timeout=1):
                            break
                    except ConnectionRefusedError:
                        sleep(.025)
                else:
                    log.seek(0)
                    raise AssertionError(f"startup failed {proc.returncode}: {log.read()[:400]}")
                yield client
            finally:
                client.begin_drain()
                try:
                    code = proc.wait(timeout=10)
                    if code != 0:
                        log.seek(0)
                        raise AssertionError(f"server exited {code}: {log.read()[-800:]}")
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
        log.seek(0)
        events = log.read()
        assert SECRET not in events and "A & B <Test>" not in events
        if "BLOOD_LIBRARY_POSTGRES" in env:
            assert path.password not in events
        ids = [json.loads(line)["request_id"] for line in events.splitlines()]
        assert len(ids) == len(set(ids))


def forms(client):
    _, root = client.request("GET", "/", [302])
    assert root.getheader("Location") == "/books"
    _, refusal = client.request("GET", "/books/new", [406], headers={"Accept": "application/json"})
    assert refusal.getheader("Set-Cookie") is None and client.cookie is None
    assert refusal.getheader("X-Content-Type-Options") == "nosniff"
    assert refusal.getheader("Vary") == "Accept"
    new, res = client.request("GET", "/books/new", [200])
    assert res.getheader("Cache-Control") == "private, no-store"
    fields = Fields(new).values
    assert fields["_csrf_token"] and client.cookie
    fields.update({"book[title]": "A & B <Test>", "book[author]": "Alex", "book[year]": "2020"})
    prior = client.cookie
    _, denied = client.request("POST", "/books", [403], {**fields, "_csrf_token": "missing"})
    assert denied.getheader("Set-Cookie") is None and client.cookie == prior
    assert denied.getheader("X-Content-Type-Options") == "nosniff"
    client.request("POST", "/books", [403], fields, {"Origin": "https://other.example"})
    invalid, _ = client.request("POST", "/books", [422], {**fields, "book[year]": "-1"})
    assert 'aria-invalid="true"' in invalid and Fields(invalid).values["book[title]"] == fields["book[title]"]
    assert 'aria-describedby="f-book-year--errors"' in invalid
    duplicate, _ = client.request("POST", "/books", [422], [*fields.items(), ("book[title]", "Other")])
    assert Fields(duplicate).values["book[title]"] == ""
    assert "Provide one value." in duplicate and 'aria-describedby="f-book-title--errors"' in duplicate
    _, saved = client.request("POST", "/books", [303], fields)
    path = saved.getheader("Location")
    assert path == "/books/1"
    # A CSRF refusal must leave the pending one-use flash intact.
    prior = client.cookie
    _, denial = client.request("POST", "/books", [403], {**fields, "_csrf_token": "wrong"})
    assert denial.getheader("Set-Cookie") is None and client.cookie == prior
    page, _ = client.request("GET", path, [200])
    assert "A &amp; B &lt;Test&gt;" in page and "Book added." in page
    again, _ = client.request("GET", path, [200])
    assert "Book added." not in again
    raw, api_response = client.request("GET", "/api" + path, [200])
    assert api_response.getheader("Set-Cookie") is None
    assert api_response.getheader("Vary") == "Accept"
    assert json.loads(raw)["title"] == "A & B <Test>"
    edit, _ = client.request("GET", path + "/edit", [200])
    attrs = Fields(edit).values
    assert attrs["_method"] == "patch"
    attrs["book[author]"] = "River"
    client.request("POST", path, [303], attrs)
    client.request("POST", path, [409], attrs)
    return path


def api(client, path):
    data = dict(title="Cat", author="Lee", year=2001)
    invalid, _ = client.request("POST", "/api/books", [422], {**data, "title": ""})
    assert json.loads(invalid)["errors"][0]["field"] == "title"
    raw, created = client.request("POST", "/api/books", [201], data)
    assert json.loads(raw)["version"] == 1
    url = created.getheader("Location")
    tag = created.getheader("ETag")
    assert url == "/api/books/2" and tag
    for condition in (tag, '*', 'W/' + tag, f'"first,choice", W/{tag}'):
        cached, reply = client.request("GET", url, [304], headers={"If-None-Match": condition})
        assert not cached and reply.getheader("ETag") == tag
    conn = HTTPConnection(HOST, client.port, timeout=5)
    try:
        conn.putrequest("GET", url)
        conn.putheader("If-None-Match", '"absent"')
        conn.putheader("If-None-Match", 'W/' + tag)
        conn.endheaders()
        reply = conn.getresponse()
        assert reply.status == 304 and not reply.read() and reply.getheader("ETag") == tag
    finally:
        conn.close()
    client.request("GET", url, [412], headers={"If-Match": 'W/' + tag, "If-None-Match": tag})
    client.request("PATCH", url, [428], data, {"If-Match": "*"})
    client.request("PATCH", url, [412], data, {"If-Match": "W/" + tag})
    client.request("PATCH", url, [400], data, {"If-Match": tag + ", invalid"})
    client.request("PATCH", url, [412], data, {"If-Match": tag, "If-None-Match": tag})
    client.request("PATCH", url, [428], {"title": "No tag"})
    client.request("PUT", url, [422], {"title": "Missing fields"}, {"If-Match": tag})

    for field in ("title", "year", "author"):
        error, _ = client.request("PATCH", url, [422], {field: None}, {"If-Match": tag})
        assert any(e["field"] == field and e["code"] == "required" for e in json.loads(error)["errors"])
    unchanged, _ = client.request("GET", url, [200])
    assert json.loads(unchanged) == {**data, "id": 2, "version": 1}

    def write(i):
        _, res = Client(client.port).request("PATCH", url, [200, 412], {"title": f"Revised {i}"},
                                                     {"If-Match": f'"stale,quoted", {tag}'})
        return res.status

    with ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(write, range(6)))
    assert results.count(200) == 1 and results.count(412) == 5
    raw, res = client.request("GET", url, [200])
    row = json.loads(raw)
    assert row["version"] == 2 and row["title"].startswith("Revised ") and row["author"] == data["author"]
    client.request("DELETE", url, [412], headers={"If-Match": tag})
    client.request("DELETE", url, [204], headers={"If-Match": res.getheader("ETag")})
    client.request("GET", url, [404])
    raw, _ = client.request("GET", "/api/books", [200])
    assert [r["author"] for r in json.loads(raw)["entries"]] == ["River"]
    raw, _ = client.request("GET", "/api" + path, [200])
    assert json.loads(raw)["version"] == 2
    client.request("GET", "/api/books/A", [400])
    client.request("GET", "/api/books", [406], headers={"Accept": "text/html"})
    client.request("GET", "/books", [406], headers={"Accept": "application/json"})


class Links(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.next = None
        self.previous = None
        self.links = []
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "a" and "href" in values:
            self.links.append(values["href"])
        if tag == "a" and values.get("rel") == "next":
            assert self.next is None
            self.next = values["href"]
        if tag == "a" and values.get("rel") == "prev":
            assert self.previous is None
            self.previous = values["href"]


def walk_pages(client, filters, order, titles, size):
    """Follow the server's links end to end, then back to the first book."""
    pages = [titles[i:i + size] for i in range(0, len(titles), size)]
    selected = {**filters, "order": order, "limit": str(size)}
    target = "/api/books?" + urlencode(selected)
    for index in [*range(len(pages)), *range(len(pages) - 2, -1, -1)]:
        raw, response = client.request("GET", target, [200])
        page = json.loads(raw)
        entries = page["entries"]
        assert [book["title"] for book in entries] == pages[index], (order, size, index, page)
        earlier, later = index > 0, index + 1 < len(pages)
        assert ("previous" in page) == earlier
        if earlier:
            assert page["previous"] == entries[0]["id"]
        assert page["next"] == (entries[-1]["id"] if later else None)
        relations = {}
        header = response.getheader("Link")
        for part in header.split(", ") if header else []:
            link, rel = part.split('>; rel="')
            assert link.startswith("</api/books?") and rel in ('prev"', 'next"')
            name = rel[:-1]
            assert name not in relations
            relations[name] = link[1:]
            key, book = ("before", entries[0]) if name == "prev" else ("after", entries[-1])
            expected = {**selected, key: str(book["id"])}
            if order == "added":
                del expected["order"]  # default omitted from generated links
            else:
                expected[key + "_year"] = str(book["year"])
            assert parse_qs(urlsplit(link[1:]).query) == {k: [v] for k, v in expected.items()}
        assert ("prev" in relations) == earlier and ("next" in relations) == later
        returning = "before" in parse_qs(urlsplit(target).query)
        target = relations.get("prev" if returning or not later else "next")


def browse(client):
    author = "Renée O'Connor & Co."
    for title, year, writer in (("First", 2018, author), ("Second", 2019, author),
                                ("Third", 2019, author), ("Outside", 2019, "Sam"),
                                ("Fourth", 2019, author), ("Before", 2012, author)):
        client.request("POST", "/api/books", [201], {"title": title, "year": year, "author": writer})
    filters = {"order": "recent", "from": "2018", "to": "2019", "author": author, "limit": "2"}
    url = "/api/books?" + urlencode(filters)
    raw, first = client.request("GET", url, [200])
    one = json.loads(raw)
    assert [book["title"] for book in one["entries"]] == ["Second", "Third"]
    assert one["next"] == one["entries"][-1]["id"]
    link = first.getheader("Link")
    assert link.startswith("<") and link.endswith('>; rel="next"'), link
    target = link.split(">", 1)[0][1:]
    assert target.startswith("/api/books?")
    expected = {**filters, "after": str(one["next"]), "after_year": "2019"}
    assert parse_qs(urlsplit(target).query) == {k: [v] for k, v in expected.items()}
    raw, second = client.request("GET", target, [200])
    two = json.loads(raw)
    assert [book["title"] for book in two["entries"]] == ["Fourth", "First"]
    assert two["next"] is None and two["previous"] == two["entries"][0]["id"]
    back = second.getheader("Link")
    assert back.startswith("<") and back.endswith('>; rel="prev"'), back
    previous = back.split(">", 1)[0][1:]
    expected = {**filters, "before": str(two["previous"]), "before_year": "2019"}
    assert parse_qs(urlsplit(previous).query) == {k: [v] for k, v in expected.items()}
    raw, again = client.request("GET", previous, [200])
    assert json.loads(raw) == one and again.getheader("Link") == link
    for order in ("added", "year", "recent"):
        titles = ["First", "Second", "Third", "Fourth"]
        if order == "recent":
            titles = titles[1:] + titles[:1]
        for size in range(1, len(titles) + 1):
            walk_pages(client, filters, order, titles, size)
    body, _ = client.request("GET", url.removeprefix("/api"), [200])
    assert "Second" in body and "Outside" not in body
    next_page = Links(body).next
    assert next_page == target.removeprefix("/api") and Links(body).previous is None
    body, _ = client.request("GET", next_page, [200])
    assert "Fourth" in body and Links(body).next is None
    assert Links(body).previous == previous.removeprefix("/api")
    again, _ = client.request("GET", Links(body).previous, [200])
    assert Links(again).next == next_page and Links(again).previous is None
    assert any("/batch/edit?" in href and urlsplit(href).query == urlsplit(previous).query
               for href in Links(again).links)
    report_link, = [href for href in Links(body).links if href.startswith("/authors?")]
    retained = {k: [filters[k]] for k in ("author", "from", "to")}
    assert parse_qs(urlsplit(report_link).query) == retained
    summary, _ = client.request("GET", report_link, [200])
    assert 'scope="row"' in summary and 'data-col="books">4</td>' in summary
    assert "2018–2019" in summary and "Sam" not in summary
    assert any(href.startswith("/books?") and parse_qs(urlsplit(href).query) == retained
               for href in Links(summary).links)
    assert 'data-col="recent"' not in summary
    show, = [href for href in Links(summary).links if href.startswith("/authors?")]
    assert parse_qs(urlsplit(show).query) == {**retained, "recent": ["3"]}
    full, _ = client.request("GET", show, [200])
    assert 'data-col="books">4</td>' in full
    assert full.index(">Second</a>") < full.index(">Third</a>") < full.index(">Fourth</a>")
    for omitted in ("First", "Before", "Outside"):
        assert f">{omitted}</a>" not in full
    hide, = [href for href in Links(full).links if href.startswith("/authors?")]
    assert hide == report_link
    latest, _ = client.request("GET", "/authors?recent=1&from=2018&to=2019", [200])
    assert ">Second</a>" in latest and ">Outside</a>" in latest and ">Third</a>" not in latest
    assert 'data-col="books">4</td>' in latest and 'data-col="books">1</td>' in latest
    earlier, _ = client.request("GET", "/authors?recent=1&to=2018", [200])
    assert ">First</a>" in earlier and ">Before</a>" not in earlier
    empty, _ = client.request("GET", "/authors?recent=5&from=2100", [200])
    assert "No authors match" in empty and 'colspan="5"' in empty
    client.request("GET", "/api/authors?recent=3", [400])
    for invalid in ("6", "1&recent=1", "-1", "x", ""):
        client.request("GET", "/authors?recent=" + invalid, [400])
    raw, _ = client.request("GET", "/api/authors?from=2018&to=2019", [200])
    groups = [{"author": author, "books": 4, "years": 2, "earliest": 2018, "latest": 2019},
              {"author": "Sam", "books": 1, "years": 1, "earliest": 2019, "latest": 2019}]
    assert json.loads(raw) == groups
    raw, _ = client.request("GET", "/api" + report_link, [200])
    assert json.loads(raw) == groups[:1]
    raw, _ = client.request("GET", "/api/authors?limit=1&from=2018", [200])
    assert json.loads(raw) == groups[:1]
    raw, _ = client.request("GET", "/api/authors?from=2100", [200])
    assert json.loads(raw) == []
    client.request("GET", "/authors", [406], headers={"Accept": "application/json"})
    client.request("GET", "/api/authors", [406], headers={"Accept": "text/html"})
    for invalid in ("order=year", "limit=51", "from=2020&to=2019", "author=a&author=b", "after=2"):
        for route in ("/authors?", "/api/authors?"):
            client.request("GET", route + invalid, [400])
    raw, _ = client.request("GET", "/api/books?limit=1&order=year", [200])
    assert json.loads(raw)["entries"][0]["title"] == "Before"
    raw, _ = client.request("GET", "/api/books?limit=1", [200])
    assert json.loads(raw)["entries"][0]["title"] == "First"
    for bad in ("order=title", "order=year&after=2", "after_year=2024", "order=recent&after_year=2024",
                "before=0", "before=-1", "before=1&before=1", "after=0&before=2", "before_year=2020",
                "order=year&before=2", "order=year&before=2&after_year=2017", "before=2&before_year=2017",
                "order=recent&before=4&before_year=0", "order=recent&before=4&before_year=4&before_year=5",
                "from=2019&to=2000", "limit=51", "limit=0", "from=0", "to=10000", "author=x&author=y"):
        for prefix in ("/api/books?", "/books?"):
            client.request("GET", prefix + bad, [400])


class BatchInputs(HTMLParser):
    """Keep repeated order markers and the browser's field order."""

    def __init__(self, body):
        super().__init__()
        self.pairs = []
        self.ids = set()
        self.invalid = {}
        self.action = None
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        field = dict(attrs)
        if "id" in field:
            assert field["id"] not in self.ids
            self.ids.add(field["id"])
        if tag == "form":
            assert self.action is None and field["method"] == "post"
            self.action = field["action"]
        if tag == "input":
            self.pairs.append((field["name"], field.get("value", "")))
            if field.get("aria-invalid") == "true":
                self.invalid[field["name"]] = field.get("aria-describedby")

    def replace(self, updates):
        assert set(updates) <= dict(self.pairs).keys()
        return [(k, updates.get(k, v)) for k, v in self.pairs]


def batch(client):
    resource = "/api/books/batch/edit"
    target = "/books/batch/edit"
    filters = {"author": "Batch & Co", "limit": "2", "order": "year"}
    search = "?" + urlencode(filters)

    def row(title, year):
        body, _ = client.request("POST", "/api/books", [201],
                                 {"author": filters["author"], "title": title, "year": year})
        return json.loads(body)

    def fetch(book):
        raw, _ = client.request("GET", f"/api/books/{book['id']}", [200])
        return json.loads(raw)

    blank, _ = client.request("GET", target + search, [200])
    assert "no books" in blank and "<form " not in blank
    left, right = row("One", 1978), row("Two", 1980)
    other = row("Next page", 1982)
    first, second = left["id"], right["id"]
    title = f"books[{first}][title]"
    year = f"books[{second}][year]"
    listing, _ = client.request("GET", "/books" + search, [200])
    assert "Edit this page of books" in listing
    form, _ = client.request("GET", target + search, [200])
    controls = BatchInputs(form)
    assert urlsplit(controls.action).path == target
    assert parse_qs(urlsplit(controls.action).query) == {k: [v] for k, v in filters.items()}
    markers = [v for k, v in controls.pairs if k == "books[_order][]"]
    assert markers == [str(first), str(second)]
    assert "Next page" not in form and title in dict(controls.pairs)
    client.request("POST", controls.action, [403], controls.replace({"_csrf_token": ""}))
    client.request("POST", controls.action, [400], [*controls.pairs, (title, "Extra")])
    client.request("POST", controls.action, [400],
                   [*controls.pairs, (f"books[{other['id']}][year]", "2000")])
    client.request("POST", controls.action, [409], [*controls.pairs, ("books[_order][]", str(first))])
    invalid = controls.replace({title: "", year: "12000"})
    # A received order is a presentation choice and cannot grant access.
    invalid = [(k, str(second if v == str(first) else first) if k == "books[_order][]" else v)
               for k, v in invalid]
    errors, _ = client.request("POST", controls.action, [422], invalid)
    shown = BatchInputs(errors)
    assert [v for k, v in shown.pairs if k == "books[_order][]"] == markers[::-1]
    assert dict(shown.pairs)[year] == "12000" and dict(shown.pairs)[title] == ""
    assert errors.count('aria-invalid="true"') == 2
    assert f"f-books-{second}-year" in shown.ids and f"f-books-{first}-title" in shown.ids
    assert shown.invalid == {title: f"f-books-{first}-title--errors", year: f"f-books-{second}-year--errors"}
    assert set(shown.invalid.values()) <= shown.ids
    assert fetch(left) == left and fetch(right) == right

    # The first update is valid, the second version is stale. Roll back both.
    stale = controls.replace({title: "Partial", f"books[{second}][version]": "900"})
    client.request("POST", controls.action, [409], stale)
    assert fetch(left) == left and fetch(right) == right
    _, saved = client.request("POST", shown.action, [303], shown.replace({title: "Moss & Rain", year: "1979"}))
    location = urlsplit(saved.getheader("Location"))
    assert location.path == "/books" and parse_qs(location.query) == parse_qs(search[1:])
    result, _ = client.request("GET", saved.getheader("Location"), [200])
    assert "Saved 2 books." in result and "Moss &amp; Rain" in result
    client.request("POST", controls.action, [409], controls.pairs)
    assert fetch(left) == {**left, "title": "Moss & Rain", "version": 2}
    assert fetch(right) == {**right, "year": 1979, "version": 2}

    changed = [{**fetch(left), "title": "Rain"}, {**fetch(right), "title": "Snow"}]
    client.request("POST", resource, [400], {"books": []})
    client.request("POST", resource, [413], {"books": [left] * 51})
    client.request("POST", resource, [422], {"books": [left, left]})
    errors, _ = client.request("POST", resource, [422], {"books": [
        {**changed[0], "title": ""}, {**changed[1], "year": 0}]})
    assert {e["field"] for e in json.loads(errors)["errors"]} == {title, year}
    client.request("POST", resource, [409], {"books": [changed[0], right]})
    client.request("POST", resource, [404], {"books": [changed[0], {**right, "id": 900000}]})
    assert fetch(left)["title"] == "Moss & Rain" and fetch(left)["version"] == 2
    origin = {"books": changed}
    with ThreadPoolExecutor(max_workers=2) as executor:
        def save(_):
            body, res = Client(client.port).request("POST", resource, [200, 409], origin)
            if res.status == 200:
                assert json.loads(body) == {"updated": 2}
            return res.status

        assert sorted(executor.map(save, [0, 1])) == [200, 409]
    assert fetch(left) == {**changed[0], "version": 3}
    assert fetch(right) == {**changed[1], "version": 3}
    assert fetch(other) == other
    return first, second


def exercise(db):
    env = database_env(db)
    for expected in (3, 0):
        applied = subprocess.check_output([BINARY, "migrate"], env=env, text=True, timeout=10)
        assert applied.strip() == f"Applied {expected} migrations."
    with running(db) as client:
        path = forms(client)
        api(client, path)
    with running(db, readers=0) as client:
        page, _ = client.request("GET", path, [200])
        assert "River" in page
        delete = Fields(page).values
        assert delete["_method"] == "delete"
        client.request("POST", path, [303], delete)
        client.request("GET", path, [404])
        browse(client)
        first, second = batch(client)
    with running(db, readers=2) as client:
        for key, title in ((first, "Rain"), (second, "Snow")):
            body, _ = client.request("GET", f"/api/books/{key}", [200])
            assert json.loads(body)["title"] == title and json.loads(body)["version"] == 3
        contract(client)
    replayable_creates(db)


def replayable_creates(db):
    path = "/api/books"
    source = dict(title="Retry book", author="Juniper", year=2001)
    key = "client-3.2026_first"
    header = {"Idempotency-Key": key}

    def create(port):
        raw, reply = Client(port).request("POST", path, [201], source, header)
        return (json.loads(raw), reply.getheader("Location"), reply.getheader("ETag"),
                reply.getheader("Idempotency-Replayed"))

    with running(db) as client:
        for invalid in ("", "key,key", "a b", "bad/key", '"unterminated', "x" * 129):
            client.request("POST", path, [400], source, {"Idempotency-Key": invalid})
        client.request("POST", path, [413], source, {"Idempotency-Key": "x" * 131})
        client.request("POST", path, [400], source, {**header, "idempotency-key": key})
        client.request("POST", path, [422], {**source, "year": -1}, header)
        with ThreadPoolExecutor(max_workers=6) as pool:
            attempts = list(pool.map(create, [client.port] * 6))
        book, location, tag, _ = attempts[0]
        assert all(result[:3] == attempts[0][:3] for result in attempts)
        assert [result[3] for result in attempts].count(None) == 1
        assert [result[3] for result in attempts].count("true") == 5
        raw, _ = client.request("GET", path + "?author=Juniper", [200])
        assert json.loads(raw)["entries"] == [book]
        client.request("POST", path, [409], {**source, "year": 2002}, header)

    with running(db) as client:
        raw, replay = client.request("POST", path, [201], {**source, "title": " Retry book "},
                                     {"Idempotency-Key": f'"{key}"'})
        assert json.loads(raw) == book and replay.getheader("Location") == location
        assert replay.getheader("Idempotency-Replayed") == "true" and replay.getheader("ETag") == tag
        _, changed = client.request("PATCH", location, [200], {"year": 2020}, {"If-Match": tag})
        client.request("POST", path, [409], source, header)
        client.request("DELETE", location, [204], headers={"If-Match": changed.getheader("ETag")})
        client.request("POST", path, [409], source, header)


def contract(client):
    spec = json.loads(subprocess.check_output([BINARY, "openapi"], timeout=10))
    paths = spec["paths"]
    models = spec["components"]["schemas"]
    entries = paths["/api/books"]
    item = paths["/api/books/{id}"]
    edit = paths["/api/books/batch/edit"]["post"]
    authors = paths["/api/authors"]["get"]

    def payload(description):
        return description["content"]["application/json"]["schema"]

    def model(schema):
        key = schema["$ref"].removeprefix("#/components/schemas/")
        return models[key]

    def matches(record, schema):
        assert set(schema["required"]) <= record.keys() == schema["properties"].keys()

    def exchange(operation, method, url, status, data=None, headers=None):
        reply = operation["responses"][str(status)]
        body, response = client.request(method, url, [status], data, headers)
        for name, header in reply.get("headers", {}).items():
            if header["required"]:
                assert response.getheader(name), name
        if "content" in reply:
            assert response.getheader("Content-Type").startswith("application/json")
            return json.loads(body), response
        assert not body and status in (204, 304)
        return None, response

    fields = entries["get"]["parameters"]
    assert {item["name"] for item in fields} == {
        "author", "from", "to", "order", "limit", "after", "after_year", "before", "before_year"
    }
    assert len(fields) == 9 and all(item["in"] == "query" and not item["required"] for item in fields)
    assert {p["name"] for p in authors["parameters"]} == {"author", "from", "to", "limit"}
    for method in ("get", "put", "patch", "delete"):
        op = item[method]
        assert {"400", "404", "412", "503"} <= op["responses"].keys()
        params = {field["name"]: field for field in op["parameters"]}
        assert params["id"]["schema"]["type"] == "integer"
        assert params["If-Match"]["required"] == (method != "get")
        assert params["If-Match"]["in"] == params["If-None-Match"]["in"] == "header"
        assert not params["If-None-Match"]["required"]
        if method != "get":
            assert "428" in op["responses"]

    source = dict(title="Leaf", author="Ada", year=2025)
    create = entries["post"]
    assert {"409", "504", "503"} <= create["responses"].keys()
    assert any(p["name"] == "Idempotency-Key" and p["in"] == "header" and not p["required"]
               for p in create["parameters"])
    assert "Idempotency-Replayed" in create["responses"]["201"]["headers"]
    matches(source, model(payload(create["requestBody"])))
    assert model(payload(item["put"]["requestBody"])) == models["BookInput"]
    assert "required" not in model(payload(item["patch"]["requestBody"]))
    book, reply = exchange(create, "POST", "/api/books", 201, source)
    matches(book, model(payload(create["responses"]["201"])))
    location, tag = reply.getheader("Location"), reply.getheader("ETag")
    exchange(item["get"], "GET", location, 304, headers={"If-None-Match": tag})
    invalid, _ = exchange(item["patch"], "PATCH", location, 422, {"title": ""}, {"If-Match": tag})
    errors = model(payload(item["patch"]["responses"]["422"]))
    matches(invalid, errors)
    matches(invalid["errors"][0], model(errors["properties"]["errors"]["items"]))

    page, _ = exchange(entries["get"], "GET", "/api/books?author=Ada", 200)
    schema = model(payload(entries["get"]["responses"]["200"]))
    assert set(schema["required"]) == page.keys() == {"entries", "next"}
    assert set(schema["properties"]) == {"entries", "next", "previous"}
    assert schema["properties"]["previous"]["minimum"] == 1
    _, first = exchange(entries["get"], "GET", "/api/books?limit=1", 200)
    target = first.getheader("Link").split(">", 1)[0][1:]
    middle, _ = exchange(entries["get"], "GET", target, 200)
    matches(middle, schema)
    assert middle["previous"] == middle["entries"][0]["id"]
    assert book in page["entries"]
    matches(book, model(schema["properties"]["entries"]["items"]))
    assert "Link" in entries["get"]["responses"]["200"]["headers"]
    groups, _ = exchange(authors, "GET", "/api/authors?author=Ada", 200)
    rows = payload(authors["responses"]["200"])
    assert rows["type"] == "array" and groups
    matches(groups[0], model(rows["items"]))

    books = model(payload(edit["requestBody"]))["properties"]["books"]
    assert (books["minItems"], books["maxItems"]) == (1, 50)
    assert model(books["items"]) == models["Book"]
    assert "409" in edit["responses"] and "412" not in edit["responses"]
    saved, _ = exchange(edit, "POST", "/api/books/batch/edit", 200, {"books": [book]})
    matches(saved, model(payload(edit["responses"]["200"])))
    _, current = exchange(item["get"], "GET", location, 200)
    exchange(item["delete"], "DELETE", location, 204, headers={"If-Match": current.getheader("ETag")})


def main():
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "library.sqlite3"
        env = database_env(db)
        for invalid in ("9", "-1", "abc"):
            probe = subprocess.run([BINARY, "migrate"], timeout=10, text=True, capture_output=True,
                                   env={**env, "BLOOD_LIBRARY_READERS": invalid})
            assert probe.returncode == 2 and "BLOOD_LIBRARY_READERS" in probe.stderr
            assert not db.exists()
        for invalid in ("0", "2", "9", "-1", "abc"):
            probe = subprocess.run([BINARY, "migrate"], timeout=10, text=True, capture_output=True,
                                   env={**env, "BLOOD_LIBRARY_WRITERS": invalid})
            assert probe.returncode == 2 and "BLOOD_LIBRARY_WRITERS" in probe.stderr
            assert not db.exists()
        for split, readers in (("sometimes", "1"), ("true", "0")):
            probe = subprocess.run([BINARY, "migrate"], timeout=10, text=True, capture_output=True,
                                   env={**env, "BLOOD_LIBRARY_SPLIT": split, "BLOOD_LIBRARY_READERS": readers})
            assert probe.returncode == 2 and "BLOOD_LIBRARY_SPLIT" in probe.stderr
            assert not db.exists()
        exercise(db)
    print("Passed SQLite migration, browser forms, flash, CSRF, JSON, concurrent updates and restart.")


if __name__ == "__main__":
    main()
