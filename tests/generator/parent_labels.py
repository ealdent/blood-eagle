"""Verify explicit parent labels over scoped pages, pulse patches and API reads."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fields import User
from fresh import command, describe, eagle, listener
from pulse_forms import ROOT, SECRET, Stream
from pulse_push import barrier, hint, join, socket_for


def create(root, revision, *, size=7):
    flags = ["--rev", revision] if revision else []
    eagle(root, "new", "press", "--split", "--typed", "--binary-id", *flags)
    app = root / "press"
    eagle(app, "gen.auth", "Accounts", "User", "users", "--default-scope")
    eagle(app, "gen.json", "Library", "Author", "authors", "name", "nickname:optional", "contact:redact",
          "--table", "people", "--primary-key", "author_key")
    resource = ["Library", "Book", "books"]
    eagle(app, "gen.context", *resource, "title", "author_id:references:authors",
          "editor_id:optional:references:people", "--preload", "author_id:name,editor_id:nickname",
          "--page-size", str(size), "--summary", "title")
    ledger = (app / "eagle.json").read_bytes()
    for spec in ["author_id:nickname", "editor_id:name", "author_id:contact", "title:name", "editor_id:unknown", "bad", "author_id:name,author_id:nickname"]:
        eagle(app, "gen.html", *resource, "--labels", spec, code=2)
    eagle(app, "gen.pulse", *resource, "--page-size", str(2 if size == 1 else 1), code=2)
    labels = ["--labels", "author_id:name,editor_id:nickname"]
    eagle(app, "gen.html", *resource, "--only", "show", *labels, code=2)
    eagle(app, "gen.json", *resource, *labels, code=2)
    assert (app / "eagle.json").read_bytes() == ledger
    preview = describe(app, "plan", "--source", "gen.resource", *resource, *labels)
    source = {Path(file["path"]).name: file["source"] for file in preview["files"]}
    assert "summaries_with_parents(" in source["books_html.blood"]
    assert "summaries" not in source["books_json.blood"]
    assert "parent.contact" not in source["books_pages.blood"]
    eagle(app, "gen.pulse", *resource, "--javascript", "--forms", "--push", "--web", "Office", *labels)
    eagle(app, "gen.json", *resource)
    data = json.loads((app / "eagle.json").read_text())
    expected = [{"reference": "author_id", "value": "name"}, {"reference": "editor_id", "value": "nickname"}]
    for row in data["features"]:
        if row["kind"] in ("html", "pulse"):
            assert row["labels"] == expected
        else:
            assert "labels" not in row
    context, = [r for r in data["features"] if r["kind"] == "context" and r["model"] == "Book"]
    assert context["summary_parents"] == expected
    guide = describe(app, "guide", "Book", "--json")
    store, = [r for r in guide["features"] if r["kind"] == "context"]
    assert {row["field"]: row["summary_column"] for row in store["parents"]} == {
        "author_id": "name", "editor_id": "nickname",
    }
    assert "summaries select the key and `nickname`" in eagle(app, "guide", "Book")
    assert {row["kind"]: row["summary_field"] for row in guide["features"] if "summary_field" in row} == {
        "context": "title", "html": "title", "pulse": "title"
    }
    assert {row["kind"]: row["page_size"] for row in guide["features"] if "page_size" in row} == {
        "context": size, "pulse": size, "html": size, "json": size
    }
    assert describe(app, "doctor", "--json")["ok"]
    return app


def exercise(app, server, *, size=7):
    routes = describe(app, "routes", "--check", "--app", server)
    assert routes["checked"] == routes["verified"] and not routes["errors"]
    index = "/office/books"
    for path in [index, ROOT]:
        metadata = describe(app, "inspect", "GET", path, "--app", server)
        assert "load_book_summary_parents" in json.dumps(metadata) and "BookSummary" in json.dumps(metadata)
    with TemporaryDirectory() as tmp:
        mail = Path(tmp) / "mail"
        settings = {"BLOOD_DB_PATH": str(Path(tmp) / "books.sqlite3"), "BLOOD_MAIL_PATH": str(mail)}
        with listener(app, server, **settings) as port:
            owner = User(port)
            owner.sign_in("owner@example.test", mail)
            author, _ = owner.call("POST", "authors", {"name": "Ada & Kai", "contact": SECRET}, status=201)
            editor, tag = owner.call("POST", "authors", {
                "name": "Unselected", "nickname": "<Sam>", "contact": SECRET,
            }, status=201)
            draft = {"title": "Book", "author_id": author["id"]}
            book, _ = owner.call("POST", "books", {**draft, "editor_id": editor["id"]}, status=201)
            key = book["id"]
            for i in range(50):
                owner.call("POST", "books", {**draft, "title": f"Chapter {i:02}"}, status=201)
            # The lookahead row must start the next page in every presentation.
            seen = []
            suffix = ""
            for start in range(0, 51, size):
                listing, _ = owner.call("GET", "books" + suffix)
                expected = min(size, 51 - start)
                assert len(listing["entries"]) == expected
                assert not any(text in json.dumps(listing) for text in ["Ada", "Sam", "Unselected", SECRET])
                seen.extend(row["title"] for row in listing["entries"])
                more = start + expected < 51
                last = listing["entries"][-1]["id"]
                assert listing["next"] == (last if more else None)
                for path in [index, ROOT]:
                    page, _ = owner.issue("GET", path + suffix)
                    assert page.count(b'data-label="author_id"') == expected
                    assert page.count(b"Ada &amp; Kai") == expected
                    assert page.count(b'data-label="editor_id"') == int(start == 0)
                    assert (b"&lt;Sam&gt;" in page) == (start == 0)
                    assert b"Unselected" not in page and SECRET.encode() not in page
                    for row in listing["entries"]:
                        assert row["id"].encode() in page
                    assert (b'rel="next"' in page) == more
                    if more:
                        assert f'href="{path}?after={last}"'.encode() in page
                        assert f"Chapter {start + expected - 1:02}".encode() not in page
                suffix = f"?after={last}"
            assert seen == ["Book"] + [f"Chapter {i:02}" for i in range(50)]
            empty, _ = owner.call("GET", "books" + suffix)
            assert empty == {"entries": [], "next": None}
            stream = Stream(owner)
            assert 'data-live-submit="update"' in stream.send("edit", value=key)["editor"]
            # Both labels target the same mapped parent table. The subscriber
            # gets exactly one hint and only the affected book is rendered.
            with socket_for(port, owner) as client:
                join(client)
                owner.call("PATCH", "authors/" + editor["id"], {"nickname": "New <editor>"}, tag=tag)
                hint(client)
                barrier(client)
            changed = stream.send("refresh")
            assert set(changed) == {"record-" + key}
            assert "New &lt;editor&gt;" in changed["record-" + key]
            patch = stream.send("update", value=key, record_version=1, **{
                "book[title]": "Revised", "book[author_id]": author["id"], "book[editor_id]": "",
            })
            assert "Ada &amp; Kai" in patch["record-" + key] and "New" not in patch["record-" + key]
            viewer = User(port)
            viewer.sign_in("viewer@example.test", mail)
            for path in [index, ROOT]:
                page, _ = viewer.issue("GET", path)
                assert b"Ada" not in page and b"Revised" not in page and b'data-label="' not in page
            viewer.call("POST", "books", draft, status=422)


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp), revision)
        print("Validated parent label selection and ledger round trips")
        if "--check" in sys.argv:
            eagle(project, "deps")
            command(project, "blood", "check", "--all-errors")
            server = project / "server"
            command(project, "blood", "build", "press.main", "--dev", "--all-errors", "-o", server)
            exercise(project, server)
            eagle(project, "test")
            print("Scoped HTML and pulse name projections, pagination and changes passed")
