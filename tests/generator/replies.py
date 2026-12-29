"""Compare a fresh project's OpenAPI replies with its actual HTTP responses."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import command, describe, eagle, listener


def make(root, revision):
    flags = ["--rev", revision] if revision else []
    eagle(root, "new", "press", "--typed", "--workspace", "--db-wait-ms", "400", *flags)
    app = root / "press"
    package = app / "apps" / "press"
    manifest = app / "eagle.json"
    eagle(app, "gen.replies", code=2)
    eagle(app, "gen.resource", "Library", "Book", "books", "title:unique", "--conditional")
    entry = package / "main.blood"
    original = entry.read_bytes()
    ledger = manifest.read_bytes()
    request = ["gen.replies"]
    proposal = describe(app, "plan", "--source", *request)
    assert len(proposal["files"]) == 5 and not proposal["needs_lock"]
    eagle(app, *request, "--dry-run")
    assert manifest.read_bytes() == ledger and entry.read_bytes() == original
    module = package / "api_replies.blood"
    entry.write_bytes(original + b"// application edits\n")
    try:
        eagle(app, *request, code=2)
        assert manifest.read_bytes() == ledger and not module.exists()
        assert entry.read_bytes().endswith(b"// application edits\n")
    finally:
        entry.write_bytes(original)
    eagle(app, *request)
    eagle(app, *request, code=2)
    baseline = entry.read_bytes()
    assert b"documented_api(move table)" in baseline
    edited = module.read_bytes() + b"// A local response policy.\n"
    module.write_bytes(edited)
    eagle(app, "gen.json", "Library", "Review", "reviews", "book_id:references:books", "body")
    eagle(app, "gen.json", "Public", "Edition", "editions", "title", "--only", "show")
    eagle(app, "gen.auth", "Accounts", "User", "users")
    eagle(app, "gen.json", "Team", "Draft", "drafts", "title", "--scope", "--only", "index,create")
    assert entry.read_bytes() == baseline and module.read_bytes() == edited
    assert describe(app, "doctor", "--json")["ok"]
    return app


def schema(response):
    return response["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]


def contracts(app, binary):
    doc = describe(app, "openapi", "--app", binary)
    models = doc["components"]["schemas"]
    assert set(models["Eagle.Error"]["required"]) == {"code", "message"}
    assert set(models["Eagle.FieldIssue"]["required"]) == {"code", "message", "field"}
    errors = models["Eagle.Validation"]["properties"]["errors"]
    assert errors["type"] == "array" and errors["items"]["$ref"] == "#/components/schemas/Eagle.FieldIssue"
    paths = doc["paths"]
    listing = paths["/api/books"]["get"]["responses"]
    assert schema(listing["200"]) == "BookPage"
    assert "404" not in listing and "ETag" not in listing["200"]["headers"]
    assert schema(listing["413"]) == "Eagle.Error"
    assert "Eagle.Error" not in json.dumps(paths["/books"])
    assert "Eagle.Error" not in json.dumps(paths["/health"])
    assert "Location" in paths["/api/books"]["post"]["responses"]["201"]["headers"]
    member = paths["/api/books/{id}"]
    for method in ["put", "patch"]:
        codes = member[method]["responses"]
        assert schema(codes["200"]) == "Book"
        assert all(schema(codes[str(n)]) == "Eagle.Error" for n in [400, 404, 406, 412, 413, 415, 428, 500, 503, 504])
        assert schema(codes["422"]) == "Eagle.Validation"
        assert "304" not in codes and "409" not in codes
        assert codes["504"]["headers"]["X-Command-Outcome"]["required"]
        assert not codes["503"]["headers"]["X-Command-Outcome"]["required"]
    read = member["get"]["responses"]
    assert "content" not in read["304"] and "428" not in read and "412" in read
    removal = member["delete"]["responses"]
    assert "content" not in removal["204"] and "409" in removal and "422" not in removal
    assert "ETag" not in removal["204"]["headers"]
    ordinary = paths["/api/editions/{id}"]["get"]
    assert "412" not in ordinary["responses"] and "304" in ordinary["responses"]
    assert any(p["name"] == "If-None-Match" and not p.get("required") for p in ordinary["parameters"])
    private = paths["/api/drafts"]["post"]["responses"]
    assert "Location" not in private["201"]["headers"] and "Cache-Control" in private["201"]["headers"]
    assert "401" in private and "403" in private
    return paths


def exercise(app, binary):
    paths = contracts(app, binary)
    with TemporaryDirectory() as scratch:
        database = Path(scratch) / "books.sqlite3"
        mail = Path(scratch) / "mail"
        with listener(app, binary, BLOOD_DB_PATH=str(database), BLOOD_MAIL_PATH=str(mail),
                      BLOOD_WORKERS="4", BLOOD_THREADS="4") as port:
            user = User(port)

            def check(method, name, status, body=None, key=None, **headers):
                path = "/api/" + name
                url = path if key is None else f"{path}/{key}"
                operation = paths[path if key is None else path + "/{id}"][method.lower()]
                expected = operation["responses"][str(status)]
                sent = {"Content-Type": "application/json", "Accept": "application/json", **headers}
                if body is not None and not isinstance(body, str):
                    body = json.dumps(body)
                raw, received = user.issue(method, url, body=body, headers=sent, status=status)
                for header, rule in expected.get("headers", {}).items():
                    if rule["required"]:
                        assert received.get(header), (method, path, status, header)
                if "content" not in expected:
                    assert not raw
                    return None, received
                data = json.loads(raw)
                ref = schema(expected)
                if ref == "Eagle.Error":
                    assert set(data) == {"code", "message"}
                if ref == "Eagle.Validation":
                    assert data["errors"] and all(set(e) == {"field", "code", "message"} for e in data["errors"])
                return data, received

            check("GET", "books", 406, Accept="text/html")
            check("GET", "books", 413, Accept=", ".join(["application/json"] * 65))
            check("GET", "books", 404, key=900)
            check("POST", "books", 415, "plain", **{"Content-Type": "text/plain"})
            check("POST", "books", 400, "{")
            check("POST", "books", 422, {})
            row, headers = check("POST", "books", 201, {"title": "First"})
            key = row["id"]
            tag = headers["ETag"]
            assert headers["Location"] == f"/api/books/{key}"
            check("POST", "books", 422, {"title": "First"})
            check("GET", "books", 200, key=key)
            check("GET", "books", 304, key=key, **{"If-None-Match": "W/" + tag})
            check("GET", "books", 412, key=key, **{"If-Match": '"old"'})
            check("PATCH", "books", 428, {}, key)
            check("PATCH", "books", 412, {}, key, **{"If-Match": '"old"'})
            row, headers = check("PUT", "books", 200, {"title": "Second"}, key, **{"If-Match": tag})
            book_tag = headers["ETag"]
            review, headers = check("POST", "reviews", 201, {"book_id": key, "body": "Good"})
            check("DELETE", "books", 409, key=key, **{"If-Match": book_tag})
            check("DELETE", "reviews", 204, key=review["id"], **{"If-Match": headers["ETag"]})
            check("DELETE", "books", 204, key=key, **{"If-Match": book_tag})
            check("GET", "drafts", 401)
            user.sign_in("reader@example.test", mail)
            check("POST", "drafts", 403, {"title": "Private"})
            draft, headers = check("POST", "drafts", 201, {"title": "Private"}, **{"X-CSRF-Token": user.token})
            assert draft["title"] == "Private" and not headers.get("Location")
            assert headers["Cache-Control"] == "private, no-store"
            with closing(sqlite3.connect(database)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                try:
                    _, reply = check("POST", "books", 504, {"title": "Claimed"})
                    assert reply["X-Command-Outcome"] == "unconfirmed"
                    _, queued = check("POST", "books", 503, {"title": "Withdrawn"})
                    assert queued["X-Command-Outcome"] == "not-started"
                finally:
                    writer.rollback()


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as tmp:
        project = make(Path(tmp), revision)
        print("Validated response metadata planning, edits and extension")
        if "--check" in sys.argv:
            eagle(project, "deps")
            command(project, "blood", "check", "--all-errors")
            binary = project / "server"
            command(project, "blood", "build", "press.main", "--dev", "--all-errors", "-o", binary)
            exercise(project, binary)
            eagle(project, "test")
            print("Verified generated JSON outcomes and headers against HTTP replies")
