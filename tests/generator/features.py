"""Generate and run the data stack entirely outside the source workspace."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fresh import command, eagle, listener, request


def files(project):
    return {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()}


def data(project):
    eagle(project, "gen.embedded", "Address", "street", "postal_code")
    eagle(project, "gen.schema", "Book", "books", "title", "published:boolean", "year:integer", "price:float")
    schema = project / "book_schema.blood"
    edited = schema.read_text() + "\n// A project-specific change.\n"
    schema.write_text(edited)
    before = files(project)
    preview = eagle(project, "gen.context", "Library", "Book", "books", "--dry-run")
    assert "library_books.blood" in preview and files(project) == before
    eagle(project, "gen.context", "Library", "Book", "books", "description", code=2)
    eagle(project, "gen.schema", "Other", "books", "name", code=2)
    eagle(project, "gen.schema", "Bad", "bad", "age:unknown", code=2)
    assert files(project) == before
    eagle(project, "gen.context", "Library", "Book", "books")
    assert schema.read_text() == edited
    registry = project / "registry.blood"
    original = registry.read_text()
    registry.write_text(original + "// local edit\n")
    before = files(project)
    eagle(project, "gen.context", "Library", "Author", "authors", "name", code=2)
    assert files(project) == before
    registry.write_text(original)
    eagle(project, "gen.context", "Library", "Author", "authors", "name")
    assert "BookRepository(sender), AuthorRepository(sender)" in registry.read_text()
    assert len(json.loads((project / "eagle.json").read_text())["features"]) == 5


def build(project):
    eagle(project, "deps")
    lock = (project / "package.lock").read_text()
    for package in ("changes", "repo", "sql", "sql.sqlite", "bsqlite"):
        assert f'name: "{package}"' in lock
    eagle(project, "test")
    binary = project / "server"
    command(project, "blood", "build", "office.main", "--dev", "-o", binary)
    assert eagle(project, "migrate", "--app", binary).strip() == "Applied 2 migrations."
    assert eagle(project, "migrate", "--app", binary).strip() == "Applied 0 migrations."
    assert (project / "office.sqlite3").is_file()
    with listener(project, binary) as port:
        assert request(port, "GET", "/health")[0] == 200
    return binary


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        project = Path(temp) / "office"
        eagle(temp, "new", "office")
        data(project)
        build(project)
        print("Generated schema, embedded validation, SQLite contexts and migration checks passed")
