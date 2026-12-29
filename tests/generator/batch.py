"""One CLI preflight and install must reproduce sequential generator output."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fresh import describe, eagle
from reuse import sources


def write(folder, commands):
    path = folder / "features.json"
    path.write_text(json.dumps(commands))
    return path.name


def reject(folder, commands):
    name = write(folder, commands)
    before = sources(folder)
    eagle(folder, "plan", "batch", name, code=2)
    eagle(folder, "batch", name, code=2)
    assert sources(folder) == before


def generate(folder, steps, *, fresh):
    name = write(folder, steps)
    before = sources(folder)
    eagle(folder, "batch", name, "--dry-run")
    summary = describe(folder, "plan", "batch", name)
    assert summary["command"] == "batch"
    assert all("source" not in f for f in summary["files"])
    details = describe(folder, "plan", "--source", "batch", name)
    assert details["root"] == ("catalog" if fresh else ".")
    files = details["files"]
    assert len({entry["path"] for entry in files}) == len(files)
    if fresh:
        assert all(f["action"] == "create" for f in files)
        assert details["needs_lock"] and any(f.get("template") for f in files)
    else:
        assert any(f["action"] == "update" for f in files)
    assert sources(folder) == before
    eagle(folder, "batch", name)
    app = folder / details["root"]
    for item in files:
        path = app / item["path"]
        assert path.read_text() == item["source"] and path.stat().st_size == item["bytes"]
    (folder / name).unlink()
    return app


def compare(root, flags, steps, additional):
    sequential, combined = root / "sequential", root / "combined"
    sequential.mkdir(parents=True)
    combined.mkdir()
    new = ["new", "catalog", *flags]
    eagle(sequential, *new)
    expected = sequential / "catalog"
    for args in steps:
        eagle(expected, *args)
    actual = generate(combined, [new, *steps], fresh=True)
    assert sources(expected) == sources(actual)
    for args in additional:
        eagle(expected, *args)
    generate(actual, additional, fresh=False)
    assert sources(expected) == sources(actual)
    return actual


def exercise(root, revision):
    extra = ["--rev", revision] if revision else []
    common = [
        ["gen.schema", "Book", "books", "title:unique", "--timestamps"],
        ["gen.context", "Library", "Book", "books", "--no-schema"],
    ]
    more_data = [
        ["gen.context", "Library", "Review", "reviews", "book_id:references:books", "rating:integer"],
    ]
    public = [
        ["gen.resource", "Library", "Book", "books", "--no-context"],
        ["gen.pulse", "Library", "Book", "books", "--javascript"],
        ["gen.logger"],
    ]
    more_web = [
        ["gen.json", "Library", "Review", "reviews", "--no-context"],
        ["gen.assets"],
        ["gen.release", "--docker"],
    ]
    compare(root / "lib", ["--library", "--binary-id", *extra], common, more_data)
    compare(root / "site", [*extra], [*common, *public], [*more_data, *more_web])
    app = compare(root / "split", ["--split", "--typed", "--binary-id", *extra],
                  [*common, *public], [*more_data, *more_web])
    reject(root, [])
    reject(root, ["gen.secret"])
    reject(root, [["new", "broken"], ["gen.logger"], ["gen.cert"]])
    reject(root, [["new", "broken", "--dir", "other"], ["gen.assets"]])
    reject(root, [["new", "broken"], ["gen.assets"], ["gen.assets"]])
    reject(root, [["new", "broken"], ["gen.schema", "Foo", "foos", "name", "--templates", "."]])
    reject(app, [["gen.socket"], ["deps"]])
    reject(app, [["gen.socket"], ["gen.auth", "Accounts", "User", "users", "--dry-run"]])
    reject(app, [["gen.socket"], *common])
    reject(app, [["gen.socket"]] * 129)
    # A collision in the last request must prevent the first one too.
    steps = [["gen.socket"], ["gen.schema", "Film", "films", "title"]]
    path = app / "pkg/catalog_data/film_schema.blood"
    path.write_text("private application file")
    reject(app, steps)
    path.unlink()
    registry = app / "apps/catalog/registry.blood"
    original = registry.read_text()
    registry.write_text(original + "// local edit\n")
    reject(app, steps)
    registry.write_text(original)
    (app / "features.json").unlink()
    assert not (app / "package.lock").exists()
    return app


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as scratch:
        app = exercise(Path(scratch), revision)
        if "--check" in sys.argv:
            eagle(app, "deps")
            eagle(app, "check", "--frozen")
        print("Verified batch parity, fresh and existing layouts, and preflight before writes")
