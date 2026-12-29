"""Check an HTTP workspace that consumes a separate typed data package."""

from pathlib import Path
from tempfile import TemporaryDirectory

import fields
from fresh import command, describe, eagle


def create(root, rev=None):
    eagle(root, "new", "invalid", "--split", "--library", code=2)
    eagle(root, "new", "invalid", "--split", "--member", code=2)
    app = fields.create(root, rev, split=True)
    data = app / "pkg" / "reading_data"
    web = app / "apps" / "reading"
    assert (data / "book_schema.blood").is_file() and not (web / "book_schema.blood").exists()
    assert (web / "books_json.blood").is_file() and not (data / "books_json.blood").exists()
    package = (data / "package.blood").read_text()
    for forbidden in ("name: \"http\"", "routes", "controller", "entry:", ".Net", ".Process", "session"):
        assert forbidden not in package
    assert "pkg/auth" in package and "pkg/repo" in package
    assert "reading_data" in (web / "package.blood").read_text()
    assert (web / "book_parents_tests.blood").is_file()
    assert "reading_data.BookRepository(sender, access.actor)" in (web / "registry.blood").read_text()
    assert "reading_data.migrate()" in (web / "registry.blood").read_text()
    # An application-owned edit in the data package must prevent a
    # partial update of web wiring or the manifest.
    registry = data / "registry.blood"
    before = {file: file.read_bytes() for file in app.rglob("*.blood")}
    state = (app / "eagle.json").read_bytes()
    try:
        registry.write_text("// conflicting data package change\n")
        eagle(app, "gen.resource", "Library", "BookmarkList", "lists", "name", code=2)
    finally:
        registry.write_bytes(before[registry])
    assert (app / "eagle.json").read_bytes() == state
    assert {file: file.read_bytes() for file in app.rglob("*.blood")} == before
    return app


def exercise(app, binary):
    flags = ["--app", binary]
    report = describe(app, "routes", "--check", *flags)
    assert report["checked"] == report["verified"] and not report["errors"], report
    detail = describe(app, "inspect", "PATCH", "/api/books/1", *flags)
    assert "reading_data.LibraryBookStore" in detail["services"]
    trace = {item["stage"]: item["file"] for item in detail["sources"]}
    assert trace["validation"] == "pkg/reading_data/book_schema.blood"
    assert trace["storage"] == "pkg/reading_data/library_books.blood"
    assert trace["dispatch"] == "apps/reading/books_json.blood"
    doc = describe(app, "openapi", *flags)
    assert "BookInput.Patch" in doc["components"]["schemas"] and "reading_data" not in repr(doc)
    fields.exercise(app, binary)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp))
        binary = app / "server"
        command(app, "blood", "build", "reading.main", "--dev", "-o", binary, "--all-errors")
        exercise(app, binary)
        eagle(app, "test")
        print("Split package generation, scoped storage, API and browser actions passed")
