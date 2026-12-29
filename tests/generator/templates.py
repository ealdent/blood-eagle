"""Exercise explicit template input and render a custom generated page."""

from pathlib import Path
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle, listener, request
from plan import files, install


def create(root, split=True):
    layout = ["--split"] if split else []
    eagle(root, "new", "shelves", "--typed", *layout)
    app = root / "shelves"
    custom = root / "site"
    custom.mkdir()
    args = ["gen.resource", "Library", "Book", "books", "title", "--table", "stored_books"]
    report = describe(app, "plan", "--source", *args)
    slots = {entry["template"]: entry for entry in report["files"] if "template" in entry}
    assert "registry.blood" not in slots and "package.blood" not in slots
    assert {"schema.blood", "context.blood", "json.blood", "html.blood", "pages.blood"} <= slots.keys()
    prior = files(app)
    (custom / "registry.blood").write_text("// managed\n")
    (custom / "package.blood").write_text("// managed\n")
    with_templates = [*args, "--templates", custom]
    eagle(app, *with_templates, code=2)
    eagle(app, *with_templates, "--templates", custom, code=2)
    eagle(app, "gen.auth", "Auth", "User", "users", "--templates", custom, code=2)
    schema = custom / "schema.blood"
    for bad, status in ((b"", 2), (b"{{eagle.nope}}", 2), (b"{{eagle.source}}{{eagle.source}}", 2),
                        (b"\xff\n", 2), (b"x" * 131073, 1)):
        schema.write_bytes(bad)
        eagle(app, *with_templates, code=status)
    schema.unlink()
    schema.symlink_to(custom / "registry.blood")
    eagle(app, *with_templates, code=1)
    schema.unlink()
    assert files(app) == prior
    schema.write_text("// {{eagle.namespace}} {{eagle.table}}\n{{eagle.source}}")
    pages = slots["pages.blood"]["source"]
    assert "<h1>$title</h1>" in pages
    custom_page = pages.replace("<h1>$title</h1>", "<h1>{{eagle.model}} collection</h1>")
    (custom / "pages.blood").write_text(custom_page)
    (custom / "json_tests.blood").write_text(
        '{{eagle.source}}\n\ntest "{{eagle.plural}} use the selected context" {\n'
        '    assert "{{eagle.context}}" == "Library"\n}\n'
    )
    eagle(app, *with_templates, "--dry-run")
    assert files(app) == prior
    install(app, *with_templates)
    expected = "shelves_data" if split else "shelves"
    assert (app / slots["schema.blood"]["path"]).read_text().startswith(f"// {expected} stored_books\n")
    assert (app / slots["pages.blood"]["path"]).read_text() == custom_page.replace("{{eagle.model}}", "Book")
    old_schema = (app / slots["schema.blood"]["path"]).read_bytes()
    schema.write_text("{{eagle.invalid}}")
    eagle(app, "gen.pulse", "Library", "Book", "books", "--templates", custom, code=2)
    eagle(app, "gen.pulse", "Library", "Book", "books")
    assert (app / slots["schema.blood"]["path"]).read_bytes() == old_schema
    return app


def exercise(app, binary):
    result = describe(app, "routes", "--check", "--app", binary)
    assert result["verified"] == result["checked"] and not result["errors"]
    with listener(app, binary) as port:
        code, _, page = request(port, "GET", "/books")
        assert code == 200 and b"<h1>Book collection</h1>" in page


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        app = create(Path(temp))
        eagle(app, "deps")
        command(app, "blood", "check", "--all-errors")
        binary = app / "server"
        command(app, "blood", "build", "shelves.main", "--dev", "--all-errors", "-o", binary)
        exercise(app, binary)
        eagle(app, "test")
        print("Installed and served a split application with explicit local templates")
