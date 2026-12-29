"""Real JSON and browser requests against one freshly generated context."""

from html.parser import HTMLParser
from http.cookies import SimpleCookie
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from fresh import command, describe, eagle, listener, request


class Inputs(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.values = {}
        self.feed(page.decode())

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "input" and data.get("name"):
            self.values[data["name"]] = data.get("value", "")


def api(port):
    collection = "/api/books"
    media = {"Content-Type": "application/json"}
    assert request(port, "GET", collection, headers={"Accept": "text/plain"})[0] == 406
    assert request(port, "GET", collection + "?after=invalid")[0] == 400
    assert request(port, "POST", collection, "{}")[0] == 415
    assert request(port, "POST", collection, "{", media)[0] == 400
    status, _, body = request(port, "POST", collection, "{}", media)
    assert status == 422 and any(e["field"] == "title" for e in json.loads(body)["errors"])
    values = {"title": "  A & B  ", "price": 4.25, "year": 1989, "published": False}
    status, headers, body = request(port, "POST", collection, json.dumps(values), media)
    assert status == 201
    row = json.loads(body)
    assert row["title"] == "A & B" and row["version"] == 1 and not row["published"]
    path, tag = headers["Location"], headers["ETag"]
    assert path == f"{collection}/{row['id']}"
    assert request(port, "GET", path, headers={"If-None-Match": tag})[0] == 304
    assert request(port, "PATCH", path, "{}", media)[0] == 428
    guarded = {**media, "If-Match": tag}
    assert request(port, "PATCH", path, '{"title":null}', guarded)[0] == 422
    assert request(port, "PUT", path, '{"year":2000}', guarded)[0] == 422
    status, headers, body = request(port, "PATCH", path, '{"published":true}', guarded)
    assert status == 200 and headers["ETag"] != tag
    row = json.loads(body)
    assert row["title"] == "A & B" and row["price"] == 4.25 and row["published"]
    assert request(port, "DELETE", path, headers=guarded)[0] == 412
    assert request(port, "DELETE", path, headers={"If-Match": headers["ETag"]})[0] == 204
    assert request(port, "GET", path)[0] == 404


def pages(port):
    cookies = SimpleCookie()

    def visit(method, path, fields=None, origin=None):
        headers = {}
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v.value}" for k, v in cookies.items())
        body = None
        if fields is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Origin"] = origin or f"http://127.0.0.1:{port}"
            body = urlencode(fields)
        status, response, page = request(port, method, path, body, headers)
        for cookie in response.get_all("Set-Cookie", []):
            cookies.load(cookie)
        return status, response, page

    status, headers, page = visit("GET", "/books/new")
    assert status == 200 and headers["X-Frame-Options"] == "SAMEORIGIN"
    assert b'name="book[published]"' in page and b'type="number"' in page
    created = Inputs(page).values
    assert "_csrf_token" in created and cookies
    assert visit("POST", "/books", {})[0] == 403
    assert visit("POST", "/books", created, "https://other.example")[0] == 403
    status, _, invalid = visit("POST", "/books", created)
    assert status == 422 and b"required" in invalid
    fields = {
        **created, "book[title]": "<b>First</b>", "book[published]": "true",
        "book[year]": "2026", "book[price]": "12.25",
    }
    status, headers, _ = visit("POST", "/books", fields)
    assert status == 303
    target = headers["Location"]
    status, _, detail = visit("GET", target)
    assert status == 200 and b"&lt;b&gt;First&lt;/b&gt;" in detail and b"<b>First</b>" not in detail
    assert b"Book saved." in detail and b"Book saved." not in visit("GET", target)[2]
    assert f'href="{target}/edit"'.encode() in detail
    edit = visit("GET", target + "/edit")[2]
    assert f'action="{target}"'.encode() in edit and b'href="/books"' in edit
    fields = Inputs(edit).values
    assert fields["_method"].lower() == "patch" and fields["version"] == "1"
    fields.update({"book[published]": "false", "book[title]": "Revised"})
    assert visit("POST", target, fields)[0] == 303
    assert visit("POST", target, fields)[0] == 409
    data = json.loads(request(port, "GET", "/api" + target)[2])
    assert data["title"] == "Revised" and not data["published"] and data["version"] == 2
    return target


def pagination(port, target):
    # One record already exists. Cross the 50-row boundary and follow the
    # same cursor through the API response and the rendered next link.
    for index in range(50):
        payload = {"title": f"Title {index}", "year": 2026, "price": 4.5, "published": True}
        status, headers, body = request(port, "POST", "/api/books", json.dumps(payload),
                                        {"Content-Type": "application/json"})
        assert status == 201
        last = "/books/" + str(json.loads(body)["id"])
        assert headers["Location"] == "/api" + last
    page = json.loads(request(port, "GET", "/api/books")[2])
    assert len(page["entries"]) == 50
    cursor = page["entries"][-1]["id"]
    assert page["next"] == cursor
    next_url = f"/books?after={cursor}"
    first = request(port, "GET", "/books")[2].decode()
    assert f'href="{target}"' in first and f'href="{last}"' not in first
    assert f'href="{next_url}"' in first
    remaining = request(port, "GET", next_url)[2].decode()
    assert f'href="{last}"' in remaining and 'rel="next"' not in remaining


def exercise(project, binary):
    app = ["--app", binary]
    info = describe(project, "inspect", "GET", "/api/books/41", *app)
    assert info["presentation"] == "json" and info["services"] == ["LibraryBookStore"]
    assert info["max_body"] == 65536 and info["sources"][1]["symbol"] == "validate_book"
    for method, target, name, kind in (
        ("PATCH", "/api/books/41", "BookJsonRoute", "json"),
        ("GET", "/books/41/edit", "BookHtmlRoute", "html"),
        ("POST", "/books/41", "BookHtmlRoute", "html"),
    ):
        trace = describe(project, "inspect", method, target, *app)
        entry = next(row for row in trace["sources"] if row["stage"] == "links")
        assert entry["file"] == f"apps/office/books_{kind}_links.blood"
        assert entry["symbol"] == f"{name}.to_path"
        assert (project / entry["file"]).is_file()
    eagle(project, "gen.links", "Book", code=2)
    eagle(project, "gen.links", "Book", "--scope", code=2)
    table = describe(project, "routes", *app)
    assert len(table) == 17
    assert len({row["id"] for row in table}) == len(table)
    doc = describe(project, "openapi", *app)
    assert "201" in doc["paths"]["/api/books"]["post"]["responses"]
    operation = doc["paths"]["/api/books/{id}"]["patch"]
    assert any(param["name"] == "If-Match" for param in operation["parameters"])
    assert "application/json" in operation["requestBody"]["content"]
    with listener(project, binary) as port:
        api(port)
        target = pages(port)
        pagination(port, target)
    with listener(project, binary) as port:
        assert b"Revised" in request(port, "GET", target)[2]
        assert b"Revised" in request(port, "GET", "/books")[2]


def create(root):
    project = root / "office"
    eagle(root, "new", "office", "--workspace")
    eagle(project, "gen.resource", "Library", "Book", "books", "title", "published:boolean", "year:int", "price:float")
    eagle(project, "deps")
    return project


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        project = create(Path(temp))
        binary = project / "server"
        command(project, "blood", "build", "office.main", "--dev", "-o", binary)
        exercise(project, binary)
        eagle(project, "test")
        print("Generated JSON, browser session, form and persistence checks passed")
