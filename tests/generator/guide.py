"""Compare ledger-only maps with every generated source in fresh projects."""

from pathlib import Path
from tempfile import TemporaryDirectory

from fresh import describe, eagle


def paths(summary):
    result = set(summary["entry"]) | set(summary["managed"])
    for row in summary["features"]:
        result.update(row["sources"])
        result.update(row["tests"])
    return {path for path in result if path.endswith(".blood")}


def check(app):
    summary = describe(app, "guide", "--json")
    expected = {str(src.relative_to(app)) for src in app.rglob("*.blood")}
    actual = paths(summary)
    assert actual == expected, (sorted(expected - actual), sorted(actual - expected))
    baseline = describe(app, "doctor", "--json")
    assert "modules" not in baseline
    assert set(summary["managed"]) == {row["path"] for row in baseline["files"]}
    extended = describe(app, "doctor", "--json", "--modules")
    modules = extended.pop("modules")
    assert extended == baseline
    assert all(row["status"] == "present" for row in modules)
    assert len({row["path"] for row in modules}) == len(modules)
    assert {row["path"] for row in modules} == actual - set(summary["managed"])
    assert [row["position"] for row in summary["features"]] == list(range(1, len(summary["features"]) + 1))
    return summary


def projects(root):
    eagle(root, "new", "press", "--split", "--typed", "--api-prefix", "/v2")
    app = root / "press"
    check(app)
    eagle(app, "gen.auth", "Accounts", "User", "users", "--default-scope", "--persistent")
    eagle(app, "gen.embedded", "Tag", "caption")
    eagle(app, "gen.schema", "Author", "authors", "name", "salary:int:redact", "--table", "contributors")
    book = ["Library", "Book", "books"]
    eagle(app, "gen.context", *book, "title", "author_id:references:authors", "--preload", "author_id")
    eagle(app, "gen.pulse", *book, "--javascript", "--forms", "--labels", "author_id:name", "--web", "Catalog")
    eagle(app, "gen.json", *book, "--only", "index,show", "--web", "Reference")
    eagle(app, "gen.replies")
    eagle(app, "gen.logger")
    eagle(app, "gen.migration_status")
    eagle(app, "gen.assets")
    eagle(app, "gen.presence", "News", "--worker")
    eagle(app, "gen.release", "--docker")
    all_features = check(app)
    assert "salary" not in eagle(app, "guide", "--json")
    assert all(row["scoped"] for row in all_features["features"] if row["kind"] in ("socket", "channel", "presence"))
    only = describe(app, "guide", "Book", "--json")
    assert only["features"] == [row for row in all_features["features"] if row.get("model") == "Book"]
    schema, context, page, pulse, api = only["features"]
    assert all(row["scoped"] for row in only["features"])
    assert schema["table"] == "books" and context["parents"] == [{
        "field": "author_id", "model": "Author", "table": "contributors",
        "schema": "pkg/press_data/author_schema.blood", "preloaded": True,
    }]
    assert api["root"] == "/v2/reference/books" and api["actions"] == ["index", "show"]
    assert page["root"] == "/catalog/books" and pulse["root"] == "/catalog/pulse/books"
    assert pulse["forms"] and pulse["javascript"] and pulse["labels"][0]["value"] == "name"
    text = eagle(app, "guide", "Book")
    assert "eagle inspect" in text and "Show `name` from `author_id`" in text
    assert all(path in text for row in only["features"] for path in row["sources"] + row["tests"])
    for options in (["--json", "--json"], ["Ghost"], ["Book", "Author"], ["--dir"], [""]):
        eagle(app, "guide", *options, code=2)

    # Local edits remain acceptable. The optional module check only
    # tests metadata, including targets outside the generated checkout.
    source = app / api["sources"][0]
    source.write_bytes(b"local override" + bytes([255]))
    assert describe(app, "doctor", "--modules", "--json")["ok"]
    tests = app / api["tests"][0]
    tests.unlink()
    page_file = app / page["sources"][0]
    page_file.write_bytes(b"")
    outside = root / "outside.blood"
    outside.write_text("example outside this project")
    editor = app / pulse["sources"][0]
    editor.unlink()
    editor.symlink_to(outside)
    assert describe(app, "doctor", "--json")["ok"]
    problems = describe(app, "doctor", "--modules", "--json", code=1)
    assert not problems["ok"]
    expected = {
        str(tests.relative_to(app)): "missing", str(page_file.relative_to(app)): "empty",
        str(editor.relative_to(app)): "outside_root",
    }
    assert {row["path"]: row["status"] for row in problems["modules"] if row["status"] != "present"} == expected
    eagle(app, "doctor", "--modules", "--modules", code=2)

    # The ledger is sufficient. Never read application-owned source,
    # start a compiler or load secrets for this report.
    copy = root / "copy"
    copy.mkdir()
    (copy / "eagle.json").write_bytes((app / "eagle.json").read_bytes())
    assert describe(copy, "guide", "--json", PATH="") == all_features
    assert eagle(copy, "guide", "Book", PATH="") == text
    assert list(copy.iterdir()) == [copy / "eagle.json"]
    (copy / "eagle.json").unlink()
    (copy / "eagle.json").symlink_to(app / "eagle.json")
    eagle(copy, "guide", "--json", code=1)

    for name, flags in [("solo", ["--linked-reads", "--db-wait-ms", "700"]), ("localapp", ["--member"]), ("desk", ["--workspace"]),
                        ("records", ["--library"]), ("archive", ["--library", "--workspace"])]:
        eagle(root, "new", name, *flags)
        app = root / name
        eagle(app, "gen.context", *book, "title")
        script = root / "change.sql"
        script.write_text("CREATE INDEX custom_text ON books(title);\n")
        eagle(app, "gen.migration", "by_title", "--sql", script)
        library = "--library" in flags
        if not library:
            eagle(app, "gen.pulse", *book)
        details = check(app)
        assert details["http"] == (not library)
        assert details["linked_reads"] == (name == "solo")
        if details["linked_reads"]:
            assert details["database_wait_ms"] == 700
            assert "700 ms" in eagle(app, "guide")
        assert "custom_text" not in eagle(app, "guide")
        if not library:
            assert "without a JavaScript client" in eagle(app, "guide")
        if name == "archive":
            eagle(app, "new.web", "archive_site")
            assert check(app)["data_package"] == "archive"


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        projects(Path(tmp))
    print("Verified source and test maps in six layouts, including ledger-only and scoped views")
