"""Check generated OpenAPI schemas from an independent application binary."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle, listener, request


def create(root, rev=None):
    extra = ["--rev", rev] if rev else []
    eagle(root, "new", "typed_library", "--typed", *extra)
    app = root / "typed_library"
    assert json.loads((app / "eagle.json").read_bytes())["format"] == 2
    eagle(app, "gen.auth", "Accounts", "User", "users")
    eagle(app, "gen.schema", "Author", "authors", "name", "--scope")
    eagle(app, "gen.json", "Library", "Book", "books", "author_id:references:authors",
          "title:unique", "code:uuid", "published:date", "updated_at:utc_datetime",
          "state:enum:draft:printed", "available:bool", "price:float", "--scope")
    eagle(app, "gen.json", "Public", "Country", "countries", "slug:unique")
    eagle(app, "deps")
    return app


def check(app, binary):
    api = describe(app, "openapi", "--app", binary)
    assert api == json.loads(command(app, binary, "openapi"))
    assert api["openapi"] == "3.1.0"
    flags = ["--app", binary]
    url = "https://example.invalid/api/books/3?detail=private"
    detail = eagle(app, "routes", "--info", url, "--method", "PATCH", "--table", *flags)
    assert "books" in detail and "private" not in detail and "headers" in detail
    assert "BookJsonRoute.to_path" in detail and "books_json_links.blood" in detail
    assert describe(app, "test", "--route", "patch", url, *flags, "--dry-run") == ["blood", "test", "-k", "books"]
    assert not (app / "typed_library.sqlite3").exists()
    for private in ("owner_subject", "LibraryBookStore", "accountstore", ".blood", "request_account"):
        assert private not in repr(api)
    routes = api["paths"]
    create = routes["/api/books"]["post"]
    detail = routes["/api/books/{id}"]
    update = detail["patch"]
    page = routes["/api/books"]["get"]
    headers = {param["name"] for param in update["parameters"] if param["in"] == "header" and param["required"]}
    assert headers == {"X-CSRF-Token", "If-Match"}
    assert any(param["name"] == "_typed_library" and param["in"] == "cookie" for param in page["parameters"])
    assert not any(param["in"] == "cookie" for param in routes["/api/countries"]["get"]["parameters"])

    def shape(obj):
        return obj["content"]["application/json"]["schema"]["$ref"]

    base = "#/components/schemas/"
    assert shape(create["requestBody"]) == base + "BookInput"
    assert shape(detail["put"]["requestBody"]) == base + "BookInput"
    assert shape(update["requestBody"]) == base + "BookInput.Patch"
    assert shape(create["responses"]["201"]) == base + "Book"
    assert shape(page["responses"]["200"]) == base + "BookPage"
    components = api["components"]["schemas"]
    entry = components["BookInput"]
    fields = entry["properties"]
    assert set(entry["required"]) == set(fields) and "id" not in fields
    assert "required" not in components["BookInput.Patch"]
    assert fields["code"]["format"] == "uuid"
    assert fields["published"]["format"] == "date"
    assert fields["updated_at"]["format"] == "date-time"
    assert fields["state"]["enum"] == ["draft", "printed"]
    assert fields["author_id"]["type"] == "integer" and fields["author_id"]["minimum"] == 1
    assert fields["price"]["type"] == "number" and fields["available"]["type"] == "boolean"
    assert fields["title"]["maxLength"] == 255 and "account" in fields["title"]["description"]
    assert {"id", "version"} <= set(components["Book"]["properties"])
    page = components["BookPage"]["properties"]
    assert page["entries"]["items"]["$ref"] == base + "Book"
    assert page["next"]["anyOf"][1] == {"type": "null"}
    # The published record and page shapes must also match actual JSON.
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with listener(app, binary, BLOOD_DB_PATH=str(root / "catalog.sqlite3"), BLOOD_MAIL_PATH=str(root / "mail")) as port:
            prefix = "/api/countries"
            input_data = {"slug": "test"}
            assert set(input_data) == set(components["CountryInput"]["required"])
            status, _, data = request(port, "POST", prefix, json.dumps(input_data), {"Content-Type": "application/json"})
            row = json.loads(data)
            assert status == 201 and set(row) == set(components["Country"]["properties"])
            status, _, data = request(port, "GET", prefix)
            listed = json.loads(data)
            assert status == 200 and set(listed) == set(components["CountryPage"]["required"])
            assert listed == {"entries": [row], "next": None}
    return api


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp))
        binary = app / "server"
        command(app, "blood", "build", "typed_library.main", "--dev", "-o", binary, "--all-errors")
        api = check(app, binary)
        print("Generated", len(api["components"]["schemas"]), "typed JSON components")
