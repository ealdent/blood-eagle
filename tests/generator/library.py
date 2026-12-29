"""Exercise an externally generated Blood library from an independent member."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from fresh import command, eagle


def create(root, revision=None):
    flags = ["--rev", revision] if revision else []
    eagle(root, "new", "rejected", "--library", "--typed", code=2)
    assert not (root / "rejected").exists()
    eagle(root, "new", "drafts", "--library", *flags)
    eagle(root / "drafts", "gen.embedded", "Location", "city")
    standalone = (root / "drafts" / "package.blood").read_text()
    assert "toolchain:" in standalone and "changes" in standalone and "name: \"http\"" not in standalone
    # A standalone grant cannot exceed runtime caps. Both SQLite
    # packages must be direct test dependencies in this layout.
    eagle(root / "drafts", "gen.context", "Library", "Note", "notes", "body")
    eagle(root / "drafts", "deps")
    package = (root / "drafts/package.blood").read_text()
    testing, runtime = package.split("\n    deps:", 1)
    assert 'name: "bsqlite"' in testing and 'name: "sql.sqlite"' in testing
    assert "grants:" not in runtime and ".Fs" not in runtime
    eagle(root, "new", "local_data", "--member", "--library")
    eagle(root / "local_data", "gen.schema", "Post", "posts", "title")
    member = (root / "local_data" / "package.blood").read_text()
    assert "toolchain:" not in member and ".Git" not in member and "grants:" not in member
    eagle(root, "new", "catalog", "--library", "--workspace", *flags)
    project = root / "catalog"
    eagle(project, "gen.embedded", "Address", "street", "city")
    eagle(project, "gen.context", "Library", "Author", "authors", "name:unique")
    eagle(project, "gen.context", "Library", "Book", "books", "title", "author_id:references:authors")
    eagle(project, "gen.context", "Library", "Note", "notes", "body", "--scope")
    eagle(project, "gen.json", "Library", "Book", "books", code=2)
    eagle(project, "gen.socket", "User", code=2)
    eagle(project, "gen.release", code=2)
    eagle(project, "gen.auth", "Accounts", "User", "users", code=2)
    eagle(project, "gen.context", "Library", "Author", "authors", "--scope", code=2)
    eagle(project, "server", code=2)
    eagle(project, "routes", code=2)
    package = project / "pkg" / "catalog"
    assert not (package / "main.blood").exists()
    assert (package / "book_schema.blood").is_file()
    assert (package / "library_notes.blood").is_file()
    data = (package / "package.blood").read_text()
    assert "entry:" not in data and "caps: [.Clock, .Random]" in data
    tests, runtime = data.split("\n    deps:", 1)
    assert 'name: "sql.sqlite"' in tests and 'name: "sql.sqlite"' not in runtime
    eagle(project, "deps")
    return project


def check_dependencies(project):
    lock = (project / "package.lock").read_text()
    for path in ("changes", "repo", "auth", "sql", "sql.sqlite", "bsqlite"):
        assert 'name: "' + path + '"' in lock
    for path in ("routes", "http", "endpoint", "controller", "channels", "views", "session", "html"):
        assert 'name: "' + path + '"' not in lock
    assert ".Net" not in lock and ".Process" not in lock


def add_consumer(project):
    workspace = project / "workspace.blood"
    source = workspace.read_text()
    assert source.count('members: ["pkg/catalog"]') == 1
    workspace.write_text(source.replace(
        'members: ["pkg/catalog"]', 'members: ["pkg/catalog", "apps/reader"]',
    ))
    consumer = project / "apps" / "reader"
    consumer.mkdir(parents=True)
    deps = (project / "pkg/catalog/package.blood").read_text().splitlines()
    auth, = [line for line in deps if 'name: "auth"' in line]
    (consumer / "package.blood").write_text('''Package {
    name: "reader"
    entry: "reader.main"
    deps: [
@auth@
        Dep { name: "catalog", caps: [.Clock, .Random] }
        Dep { name: "sql", source: .Blood, caps: [.Clock] }
        Dep { name: "sql.sqlite", source: .Blood, caps: [.Clock, .Fs, .Stdio] }
    ]
}
'''.replace('@auth@', auth))
    (consumer / "main.blood").write_text('''namespace reader

pub fn main() -> u8 {
    try {
        provide { std.sys.Clock.Live, std.tasks.PoolTasks, sql.sqlite.Memory } {
            let count = catalog.migrate() ?? return 1
            if count != 3 { return 2 }
            match try catalog.Owner.new(0) {
                .Ok(owner) => { owner.release(); return 15 },
                .Err(_) => (),
            }
            let db = catalog.Owner.new(8) ?? return 3
            defer db.release()
            let sender = db.sender()
            defer sender.release()
            scope {
                let owner = fork { db.run() }
                defer { db.close(); std.tasks.Task.join_ok<()>(move owner) }
                provide { catalog.AuthorRepository(sender), catalog.BookRepository(sender) } {
                    let .Ok(input) = catalog.validate_author([("name", "  Ada ")]) else { return 4 }
                    if input.fields().name != "Ada" { return 14 }
                    let author = catalog.LibraryAuthorStore.create(input) ?? return 5
                    if author.name != "Ada" { return 6 }
                    let duplicate = try catalog.LibraryAuthorStore.create(input)
                    let .Err(catalog.Failure.Invalid(issue)) = duplicate else { return 7 }
                    if issue.code != "unique" { return 8 }
                    let attrs: Vec<(str, str)> = [("title", "Notes"), ("author_id", "${author.id}")]
                    let .Ok(draft) = catalog.validate_book(attrs) else { return 9 }
                    let saved = catalog.LibraryBookStore.create(draft) ?? return 10
                    let rows = catalog.LibraryBookStore.list(0) ?? return 11
                    if rows.len() != 1 || rows[0].id != saved.id || rows[0].author_id != author.id { return 12 }
                }
                // Synthetic principals exercise the typed account boundary.
                let first = auth.Scope {
                    user: auth.User {
                        id: 1, email: "one@example.test", subject: "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                    },
                    authenticated_at: 1, expires_at: 300,
                }
                let second = first.clone()
                second.user.subject = "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
                provide { catalog.NoteRepository(sender, first) } {
                    let .Ok(note) = catalog.validate_note([("body", "Personal")]) else { return 16 }
                    let _ = catalog.LibraryNoteStore.create(note) ?? return 17
                    let mine = catalog.LibraryNoteStore.list(0) ?? return 18
                    if mine.len() != 1 { return 19 }
                }
                provide { catalog.NoteRepository(sender, second) } {
                    let rows = catalog.LibraryNoteStore.list(0) ?? return 20
                    if !rows.is_empty() { return 21 }
                }
                if db.pending() != 0 { return 13 }
            }
        }
        0
    } catch { _ => 22 }
}
''')
    eagle(project, "deps")


def reject_unvalidated_input(app):
    # A consumer can read the public field projection, but the store
    # accepts only a draft produced by its own package's validator.
    command(app, "blood", "check", "--all-errors")
    source = app / "apps/reader/rejected.blood"
    with source.open("x") as out:
        out.write("""namespace reader

pub fn rejected() -> catalog.BookDraft {
    catalog.BookDraft { title: "", author_id: -1 }
}
""")
    try:
        result = subprocess.run(
            ["blood", "check", "--all-errors"], cwd=app,
            capture_output=True, text=True, timeout=1200,
        )
        report = result.stdout + result.stderr
        assert result.returncode and "privacy_violation" in report and "reader.rejected" in report
    finally:
        source.unlink()


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        app = create(Path(temp))
        check_dependencies(app)
        eagle(app, "test")
        add_consumer(app)
        binary = app / "reader"
        command(app, "blood", "build", "reader.main", "--dev", "--all-errors", "-o", binary)
        command(app, binary)
        reject_unvalidated_input(app)
        print("Generated data library, migrations and independent consumer passed")
