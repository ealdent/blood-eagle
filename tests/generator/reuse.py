"""Require existing generated contracts before adding application modules."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fresh import describe, eagle


def sources(app):
    return {file.relative_to(app): file.read_bytes() for file in app.rglob("*") if file.is_file()}


def reject(app, *argv):
    before = sources(app)
    eagle(app, *argv, code=2)
    eagle(app, "plan", *argv, code=2)
    assert before == sources(app)


def exercise(root, revision=None):
    extra = ["--rev", revision] if revision else []
    eagle(root, "new", "catalog", "--split", *extra)
    app = root / "catalog"
    data = app / "pkg" / "catalog_data"
    args = ["Library", "Book", "books", "title"]
    reject(app, "gen.schema", *args[1:], "--no-schema")
    reject(app, "gen.context", *args, "--no-context")
    reject(app, "gen.context", *args, "--no-schema")
    reject(app, "gen.resource", *args, "--no-schema")
    reject(app, "gen.pulse", *args, "--no-context")
    reject(app, "gen.socket", "--merge-with-existing-context")
    eagle(app, "gen.schema", *args[1:], "--timestamps")
    schema = data / "book_schema.blood"
    saved = "// Application validation belongs here.\n" + schema.read_text()
    schema.write_text(saved)
    reject(app, "gen.json", *args, "--no-context")
    reject(app, "gen.context", *args, "--no-schema", "--no-schema")
    reject(app, "gen.context", *args, "--merge-with-existing-context", "--no-merge-with-existing-context")
    eagle(app, "gen.context", *args[:3], "--no-schema", "--no-merge-with-existing-context")
    assert schema.read_text() == saved
    context = data / "library_books.blood"
    own = "// Application query policy belongs here.\n" + context.read_text()
    context.write_text(own)
    reject(app, "gen.html", *args, "--no-context", "--merge-with-existing-context")
    reject(app, "gen.json", "Other", *args[1:], "--no-context")
    reject(app, "gen.resource", *args[:3], "other", "--no-context")
    reject(app, "gen.json", "Library", "Item", "items", "name", "--no-merge-with-existing-context")
    report = describe(app, "plan", "--source", "gen.resource", *args, "--no-context")
    names = {entry["template"] for entry in report["files"] if "template" in entry}
    assert "json.blood" in names and "html.blood" in names
    assert "schema.blood" not in names and "context.blood" not in names
    eagle(app, "gen.resource", *args, "--no-context")
    eagle(app, "gen.pulse", *args[:3], "--no-context", "--no-schema")
    eagle(app, "gen.context", "Library", "Item", "items", "name", "--merge-with-existing-context")
    assert (data / "library_items.blood").is_file()
    assert schema.read_text() == saved and context.read_text() == own
    assert "require_schema" not in (app / "eagle.json").read_text()
    assert "require_context" not in (app / "eagle.json").read_text()
    if "--check" in sys.argv:
        eagle(app, "deps")
        eagle(app, "check", "--frozen")


if __name__ == "__main__":
    with TemporaryDirectory() as scratch:
        revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
        exercise(Path(scratch), revision)
    print("Verified schema and context prerequisites with application-owned sources")
