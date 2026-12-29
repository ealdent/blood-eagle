"""Read-only project diagnosis and catalog filtering without a compiler invocation."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fresh import describe, eagle


def contents(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def search(root):
    commands = describe(root, "help", "--json")
    rows = describe(root, "help", "--json", "--search", "--frozen")
    assert rows == [row for row in commands if "--frozen" in " ".join(row["usage"])]
    assert len(rows) >= 3
    matches = describe(root, "gen", "--search", "  jAvAsCrIpT ", "--json")
    assert [row["name"] for row in matches] == ["gen.pulse"]
    assert "gen.html" in eagle(root, "gen", "--search", "browser")
    assert "doctor" in eagle(root, "help", "--search", "wiring")
    assert not describe(root, "gen", "--search", "__absent__", "--json")
    for flags in [["--search"], ["--search", ""], ["--search", "b", "--search", "c"]]:
        eagle(root, "gen", *flags, code=2)
    eagle(root, "help", "routes", "--search", "GET", code=2)
    assert not list(root.iterdir())


def status(app, ok):
    before = contents(app)
    text = eagle(app, "doctor", "--json", code=0 if ok else 1)
    assert "modified-private-value" not in text
    report = json.loads(text)
    assert contents(app) == before
    assert report["name"] == "catalog" and report["ok"] == ok and report["toolchain"] == "0.0.25"
    return report, {item["path"]: item["status"] for item in report["files"]}


def check(root, flags):
    root.mkdir()
    eagle(root, "new", "catalog", *flags)
    app = root / "catalog"
    kind = "gen.context" if "--library" in flags else "gen.resource"
    eagle(app, kind, "Shelf", "Book", "books", "title", "code:unique")
    query = root / "query.sql"
    query.write_text("CREATE INDEX book_title ON books (title)")
    eagle(app, "gen.migration", "book_title", "--sql", query)
    if "--library" not in flags:
        eagle(app, "gen.logger")
    # User-owned source can change independently of managed files.
    schema = next(app.rglob("book_schema.blood"))
    schema.write_text(schema.read_text() + "// modified-private-value\n")
    (app / "package.lock").write_text("modified-private-value")
    report, files = status(app, True)
    assert len(report["migrations"]) == 2
    assert set(files.values()) == {"match"}
    assert set(files) == {
        str(path.relative_to(app)) for path in app.rglob("*")
        if path.name in {"workspace.blood", "registry.blood", "package.blood", "eagle.json"}
    }
    assert "Generator wiring matches" in eagle(app, "doctor")
    registry = next(app.rglob("registry.blood"))
    package = next(app.rglob("package.blood"))
    ledger = app / "eagle.json"
    original = ledger.read_text()
    ledger.write_text(json.dumps(json.loads(original)))
    registry.write_text("// modified-private-value\n")
    package.unlink()
    _, invalid = status(app, False)
    assert invalid["eagle.json"] == invalid[str(registry.relative_to(app))] == "changed"
    assert invalid[str(package.relative_to(app))] == "missing"
    package.mkdir()
    assert status(app, False)[1][str(package.relative_to(app))] == "not_regular"
    registry.unlink()
    registry.symlink_to(query)
    assert status(app, False)[1][str(registry.relative_to(app))] == "outside_root"
    eagle(app, "doctor", "--repair", code=2)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        base = Path(directory)
        search(base)
        layouts = [[], ["--member"], ["--workspace"], ["--split", "--typed", "--binary-id"],
                   ["--library"], ["--library", "--workspace"], ["--library", "--member"]]
        for index, args in enumerate(layouts):
            check(base / str(index), args)
    print("Verified catalog search and read-only wiring checks across seven layouts")
