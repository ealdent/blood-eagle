"""Compile an independent context consumer and enforce its SQL read budget."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle


CONSUMER = '''namespace reader

pub fn main() -> u8 {
    try {
        provide { std.sys.Host, std.tasks.PoolTasks } {
@connection@            provide { @driver@ } {
@check@                let _ = catalog.migrate() ?? return 1
                let first = auth.Scope {
                    user: auth.User {
                        id: 1, email: "one@example.test", subject: "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                    },
                    authenticated_at: 1, expires_at: 300,
                }
                let other = first.clone()
                other.user.subject = "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
                let setup = catalog.Owner.new(8) ?? return 2
                defer setup.release()
                let writer = setup.sender()
                defer writer.release()
                scope {
                    let task = fork { setup.run() }
                    defer { setup.close(); std.tasks.Task.join_ok<()>(move task) }
                    let foreign = provide { catalog.AuthorRepository(writer, first), catalog.BookRepository(writer, first) } {
                        let .Ok(a) = catalog.validate_author([("name", "Ada")]) else { return 3 }
                        let .Ok(e) = catalog.validate_author([("name", "Sam")]) else { return 4 }
                        let author = catalog.LibraryAuthorStore.create(a) ?? return 5
                        let editor = catalog.LibraryAuthorStore.create(e) ?? return 6
                        let author_id = "${author.id}"
                        let editor_id = "${editor.id}"
                        for i in 0..51 {
                            let edit = if i == 50 { "" } else { editor_id.clone() }
                            let .Ok(row) = catalog.validate_book([
                                ("title", "Book $i"), ("author_id", author_id.clone()), ("editor_id", edit),
                            ]) else { return 7 }
                            let _ = catalog.LibraryBookStore.create(row) ?? return 8
                        }
                        author_id
                    }
                    provide { catalog.BookRepository(writer, other) } {
                        let .Ok(draft) = catalog.validate_book([("title", "Other"), ("author_id", foreign)]) else { return 9 }
                        let .Err(catalog.Failure.Invalid(issue)) = try catalog.LibraryBookStore.create(draft) else { return 10 }
                        if issue.code != "reference" { return 11 }
                    }
                }
                // Three statements for 50 books and two distinct references.
                // Two for the final book with no editor. One for the empty account.
                // Repeat those six reads with the compact row type and make
            // one extra unlabelled summary query including the lookahead.
            provide { sql.QueryBudget(13) } {
                    let db = catalog.Owner.new(8) ?? return 12
                    defer db.release()
                    let sender = db.sender()
                    defer sender.release()
                    scope {
                        let task = fork { db.run() }
                        defer { db.close(); std.tasks.Task.join_ok<()>(move task) }
                        provide { catalog.BookRepository(sender, first) } {
                            let page: catalog.BookWithParents = catalog.LibraryBookStore.list_with_parents(@start@) ?? return 13
                            if page.entries.len() != 50 || page.by_author_id.len() != 1 || page.by_editor_id.len() != 1 { return 14 }
                            for book in page.entries {
                                let author = page.by_author_id.get(book.author_id) ?? return 15
                                let .Some(id) = book.editor_id else { return 16 }
                                let editor = page.by_editor_id.get(id) ?? return 17
                                if author.name != "Ada" || editor.name != "Sam" { return 18 }
                            }
                            let after = page.next ?? return 19
                            let rest = catalog.LibraryBookStore.list_with_parents(after) ?? return 20
                            if rest.entries.len() != 1 || rest.next.is_some() { return 21 }
                            if rest.entries[0].title != "Book 50" || rest.entries[0].editor_id.is_some() { return 22 }
                            if rest.by_author_id.len() != 1 || !rest.by_editor_id.is_empty() { return 23 }
                        }
                        provide { catalog.BookRepository(sender, other) } {
                            let hidden = catalog.LibraryBookStore.list_with_parents(@start@) ?? return 24
                            if !hidden.entries.is_empty() || hidden.next.is_some() { return 25 }
                            if !hidden.by_author_id.is_empty() || !hidden.by_editor_id.is_empty() { return 26 }
                        }
                        if sql.QueryBudgetCtrl.remaining() != 7 { return 32 }
                        provide { catalog.BookRepository(sender, first) } {
                            let rows: Vec<catalog.BookSummary> = catalog.LibraryBookStore.summaries(@start@) ?? return 33
                            if rows.len() != 51 || rows[50].title != "Book 50" { return 34 }
                            let slim: catalog.BookSummaryWithParents = catalog.LibraryBookStore.summaries_with_parents(@start@) ?? return 35
                            if slim.entries.len() != 50 || slim.by_author_id.len() != 1 || slim.by_editor_id.len() != 1 { return 36 }
                            for i in 0..50 {
                                if slim.entries[i] != rows[i] || slim.entries[i].version != 1 { return 37 }
                            }
                            let author: catalog.BookAuthorIdSummary = slim.by_author_id.get(rows[0].author_id) ?? return 45
                            let id = rows[0].editor_id ?? return 46
                            let editor: catalog.Author = slim.by_editor_id.get(id) ?? return 47
                            if author.name != "Ada" || author.id != rows[0].author_id || editor.name != "Sam" { return 48 }
                            let after = slim.next ?? return 38
                            let rest = catalog.LibraryBookStore.summaries_with_parents(after) ?? return 39
                            if rest.entries.len() != 1 || rest.entries[0] != rows[50] || rest.next.is_some() { return 40 }
                            if !rest.by_editor_id.is_empty() || rest.by_author_id.len() != 1 { return 41 }
                        }
                        provide { catalog.BookRepository(sender, other) } {
                            let hidden = catalog.LibraryBookStore.summaries_with_parents(@start@) ?? return 42
                            if !hidden.entries.is_empty() || hidden.next.is_some() { return 43 }
                            if !hidden.by_author_id.is_empty() || !hidden.by_editor_id.is_empty() { return 44 }
                        }
                    }
                    if sql.QueryBudgetCtrl.remaining() != 0 || db.pending() != 0 { return 27 }
                }
            }
        }
        0
    } catch { _ => 28 }
}
'''

POSTGRES = '''            let url = std.sys.Env.var("BLOOD_DATABASE_URL") ?? return 29
            let config = pg.Config.from_url(url) ?? return 30
            if config.host != "127.0.0.1" { return 31 }
            let settings = sql.pg.PoolConfig.from_pg(config)
            settings.max_size = 1
'''

PREFLIGHT = '''                let issue = catalog.verify_storage() ?? return 32
                if issue.is_some() { return 33 }
'''


def generate(root, pg, revision):
    args = ["--library", "--workspace"]
    if pg:
        args.extend(["--binary-id", "--database", "postgres"])
    if revision:
        args.extend(["--rev", revision])
    eagle(root, "new", "catalog", *args)
    project = root / "catalog"
    external = ["--no-migration"] if pg else []
    eagle(project, "gen.context", "Library", "Author", "authors", "name", "--table", "people",
          "--primary-key", "author_key", "--scope", *external)
    eagle(project, "gen.schema", "Book", "books", "title", "notes:optional", "author_id:references:authors",
          "editor_id:optional:references:people", "--scope")
    old = (project / "eagle.json").read_bytes()
    context = ["gen.context", "Library", "Book", "books", "--no-schema", "--scope"]
    for field in ["owner_subject", "title", "author_id,author_id", "author_id,", "ignored"]:
        eagle(project, *context, "--preload", field, code=2)
    eagle(project, *context, "--preload", "author_id:name", code=2)
    eagle(project, *context, "--summary", "title", "--preload", "author_id:unknown", code=2)
    option = ["--preload", "author_id:name,editor_id", "--summary", "title"]
    plan = describe(project, "plan", "--source", *context, *option)
    source, = [row["source"] for row in plan["files"] if row["path"] == "pkg/catalog/library_books.blood"]
    assert "pub struct BookSummaryWithParents" in source
    assert "pub struct BookAuthorIdSummary" in source and "BookEditorIdSummary" not in source
    assert "SELECT author_key, name FROM people" in source
    assert "SELECT author_key, name, version FROM people" in source
    assert "SELECT id, title, author_id, editor_id, version FROM books" in source
    assert "pub struct BookWithParents" in source and "sql.tx_with<BookWithParents>" in source
    assert (project / "eagle.json").read_bytes() == old
    eagle(project, *context, *option)
    eagle(project, *context, *option, code=2)
    assert (project / "pkg/catalog/library_books.blood").read_text() == source
    ledger = json.loads((project / "eagle.json").read_text())
    assert ledger["features"][-1]["preload"] == ["author_id", "editor_id"]
    assert ledger["features"][-1]["summary_parents"] == [{"reference": "author_id", "value": "name"}]
    assert describe(project, "doctor", "--json")["ok"]
    web = describe(project, "plan", "--source", "new.web", "portal", "--auth", "Accounts", "User", "users")
    assert all(not item["path"].startswith("pkg/") for item in web["files"])
    changed, = [row["source"] for row in web["files"] if row["path"] == "eagle.json"]
    assert json.loads(changed)["features"][:len(ledger["features"])] == ledger["features"]
    # A public relationship can use a schema without a separate parent service.
    eagle(project, "gen.schema", "Country", "countries", "name")
    eagle(project, "gen.context", "Library", "City", "cities", "name",
          "country_id:references:countries", "--preload", "country_id")
    public = (project / "pkg/catalog/library_cities.blood").read_text()
    assert "pub struct CityWithParents" in public and "owner_subject" not in public
    return project


def add_consumer(project, pg):
    workspace = project / "workspace.blood"
    members = 'members: ["pkg/catalog"]'
    original = workspace.read_text()
    assert original.count(members) == 1
    if pg:
        # The reusable library has no network driver. Only this consumer
        # introduces pg and its TLS dependencies to the workspace.
        grants = """    grants: [
        Grant { via: ["pg", "tls"], caps: [.Fs] }
        Grant { via: ["pg", "tls.io"], caps: [.Fs, .Net] }"""
        assert original.count("    grants: [") == 1
        original = original.replace("    grants: [", grants)
    workspace.write_text(original.replace(members, 'members: ["pkg/catalog", "apps/reader"]'))
    consumer = project / "apps/reader"
    consumer.mkdir(parents=True)
    deps = (project / "pkg/catalog/package.blood").read_text().splitlines()
    auth, = [line for line in deps if 'name: "auth"' in line]
    adapters = ('''        Dep { name: "pg", source: .Blood, caps: [.Clock, .Fs, .Net, .Random] }
        Dep { name: "sql.pg", source: .Blood, caps: [.Clock, .Fs, .Net, .Random] }''' if pg else
                '''        Dep { name: "sql.sqlite", source: .Blood, caps: [.Clock, .Fs, .Stdio] }''')
    (consumer / "package.blood").write_text('''Package {
    name: "reader"
    entry: "reader.main"
    deps: [
@auth@
        Dep { name: "catalog", caps: [.Clock, .Random] }
        Dep { name: "sql", source: .Blood, caps: [.Clock] }
@drivers@
    ]
}
'''.replace("@auth@", auth).replace("@drivers@", adapters))
    code = CONSUMER.replace("@connection@", POSTGRES if pg else "").replace("@check@", PREFLIGHT if pg else "")
    code = code.replace("@driver@", "sql.pg.Open(settings)" if pg else "sql.sqlite.Memory")
    (consumer / "main.blood").write_text(code.replace("@start@", "std.Uuid.nil()" if pg else "0"))


def run_consumer(project, binary, pg):
    if not pg:
        command(project, binary)
        return
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))
    from cluster import postgres

    ddl = eagle(project, "tables", "Author", "--sql")
    with postgres() as db:
        db.sql(ddl)
        result = subprocess.run([binary], cwd=project, env={**os.environ, "BLOOD_DATABASE_URL": db.url},
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
        assert result.returncode == 0, f"typed PostgreSQL reader exited {result.returncode}"
        assert db.sql("SELECT count(*) FROM books") == "51"


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    database = "--postgres" in sys.argv
    with TemporaryDirectory() as tmp:
        app = generate(Path(tmp), database, revision)
        print("Validated typed preloads, mapped references, manifest roundtrip and invalid declarations")
        if "--check" in sys.argv:
            add_consumer(app, database)
            eagle(app, "deps")
            command(app, "blood", "check", "--all-errors")
            executable = app / "reader"
            command(app, "blood", "build", "reader.main", "--dev", "--all-errors", "-o", executable)
            run_consumer(app, executable, database)
            eagle(app, "test")
            print("Verified six statements for each three-page walk and one compact list query")
