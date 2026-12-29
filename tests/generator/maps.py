"""Exercise typed JSON maps, nested validation and OpenAPI wire types."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from fields import User, issues
from fresh import describe, eagle, listener, request


def create(root, revision=None):
    version = ["--rev", revision] if revision else []
    eagle(root, "new", "invoice_app", "--split", "--typed", "--binary-id", *version)
    app = root / "invoice_app"
    fields = ["details:map", "notes:map:redact", "tags:array:string", "photo:binary"]
    eagle(app, "gen.resource", "Finance", "Bill", "bills", *fields, "--timestamps")
    eagle(app, "gen.pulse", "Finance", "Bill", "bills")
    eagle(app, "gen.json", "Finance", "Line", "lines", "bill_id:references:bills", "details:map")
    eagle(app, "gen.embedded", "Settings", "prefs:map")
    eagle(app, "gen.schema", "Bad", "invalid", "details:map:unique", code=2)
    return app


def exercise(app, binary):
    schemas = describe(app, "openapi", "--app", binary)["components"]["schemas"]
    for name in ("Bill", "BillInput", "BillInput.Patch"):
        fields = schemas[name]["properties"]
        assert fields["details"]["type"] == "object" and fields["details"]["additionalProperties"]
        assert fields["tags"]["maxItems"] == 64
        assert fields["photo"]["contentEncoding"] == "base64"
        assert ("notes" in fields) == (name != "Bill")
    db = app / "invoices.sqlite3"
    details = {"amount": 2**53 + 1, "rows": [{"empty": None}, True, "<entry>"], "title": "東京"}
    draft = {"details": details, "notes": {"message": "do-not-show"}, "tags": ["a"], "photo": "AQI="}
    with listener(app, binary, BLOOD_DB_PATH=str(db)) as port:
        user = User(port)
        item, tag = user.call("POST", "bills", draft, status=201)
        path = "bills/" + item["id"]
        assert "notes" not in item and item["details"] == details
        assert user.call("GET", path) == (item, tag)
        deep = {}
        for _ in range(16):
            deep = {"child": deep}
        for invalid in ([], 42, False, "{}", deep, {"x": "a" * 32768}):
            rejected, _ = user.call("PATCH", path, {"details": invalid}, status=422, tag=tag)
            assert ("details", "map") in issues(rejected)
        status, _, _ = request(port, "PATCH", "/api/" + path, '{"details":"' + "a" * 65536 + '"}',
                               {"If-Match": tag, "Content-Type": "application/json"})
        assert status == 413
        code, _, body = request(port, "PATCH", "/api/" + path, '{"details":{"x":{"y":1,"y":2}}}',
                                {"If-Match": tag, "Content-Type": "application/json"})
        assert code == 422 and ("details", "map") in issues(json.loads(body))
        changed, again = user.call("PATCH", path, {"tags": ["b"]}, tag=tag)
        assert changed["details"] == details and "notes" not in changed
        code, _, page = request(port, "GET", "/bills/" + item["id"])
        assert code == 200 and b"&lt;entry&gt;" in page and b"do-not-show" not in page
    with listener(app, binary, BLOOD_DB_PATH=str(db)) as port:
        assert User(port).call("GET", path) == (changed, again)
    with closing(sqlite3.connect(db)) as conn, conn:
        assert json.loads(conn.execute("SELECT details FROM bills").fetchone()[0]) == details
        conn.execute("UPDATE bills SET details='[true]'")
    with listener(app, binary, BLOOD_DB_PATH=str(db)) as port:
        code, _, body = request(port, "GET", "/api/" + path)
        assert code == 503 and b"do-not-show" not in body


if __name__ == "__main__":
    revision = sys.argv[3] if len(sys.argv) == 4 and sys.argv[2] == "--rev" else None
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp), revision)
        eagle(app, "deps")
        eagle(app, "check", "--frozen")
        eagle(app, "build", "--frozen")
        exercise(app, app / "build" / "invoice_app")
        assert "failed=0" in eagle(app, "test", "--frozen")
        print("Verified nested object validation, row decoding, OpenAPI and restart")
