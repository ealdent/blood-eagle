"""Exercise one durable, scoped workspace with private and public resources."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle, listener


def create(root, rev=None):
    args = ["--rev", rev] if rev else []
    eagle(root, "new", "garden", "--workspace", *args)
    project = root / "garden"
    eagle(project, "gen.resource", "Library", "Book", "books", "title", "--scope", code=2)
    eagle(project, "gen.auth", "Accounts", "User", "users", "--persistent")
    eagle(project, "gen.assets")
    eagle(project, "gen.pulse", "Library", "Book", "books", "title", "--javascript", "--scope")
    # Ownership is inherited when adding the JSON presentation later.
    eagle(project, "gen.json", "Library", "Book", "books")
    eagle(project, "gen.json", "Library", "Notice", "notices", "headline")
    eagle(project, "gen.html", "Library", "Notice", "notices", "--scope", code=2)
    eagle(project, "gen.presence", "Room", "--scope", "--worker")
    eagle(project, "gen.channel", "Feed")
    eagle(project, "gen.release")
    eagle(project, "deps")
    return project


def exercise(app, binary):
    args = ["--app", binary]
    assert describe(app, "config", *args)["response_ms"] == 120_000
    for value in (1, 300_000):
        assert describe(app, "config", *args, BLOOD_RESPONSE_MS=str(value))["response_ms"] == value
    for invalid in ("0", "300001", "-1", "not-an-integer"):
        eagle(app, "config", *args, BLOOD_RESPONSE_MS=invalid, code=2)
        with TemporaryDirectory() as disposable:
            journal = Path(disposable) / "accounts"
            result = subprocess.run(
                [binary, "serve"], cwd=app, text=True, capture_output=True, timeout=15,
                env=dict(os.environ, BLOOD_RESPONSE_MS=invalid, BLOOD_AUTH_PATH=str(journal)),
            )
            assert result.returncode == 2 and "BLOOD_RESPONSE_MS" in result.stderr
            assert not journal.exists()
    report = describe(app, "routes", "--check", *args)
    assert report["checked"] == report["verified"] == len(describe(app, "routes", *args))
    assert not report["errors"] and not report["warnings"], report
    # Simulate editing a generated action after compilation. The diagnostic
    # must identify the stale trace without requiring a new build.
    source = app / "apps" / "garden" / "user_verification.blood"
    original = source.read_text()
    try:
        source.write_text(original.replace("fn user_verify_form(", "fn changed("))
        stale = describe(app, "routes", "--check", *args, code=1)
        errors = stale["errors"]
        assert len(errors) == 1 and errors[0]["code"] == "missing_symbol"
        assert errors[0]["file"] == "apps/garden/user_verification.blood"
        assert errors[0]["symbol"] == "user_verify_form"
    finally:
        source.write_text(original)
    row = describe(app, "inspect", "GET", "/api/books", *args)
    assert "auth.Accounts" in row["services"] and not row["inline_handler"]
    assert any(source["symbol"] == "BookJsonRoute.to_path" for source in row["sources"])
    script = describe(app, "inspect", "GET", "/pulse/books/client.js", *args)
    assert script["inline_handler"] is False and script["focused_test"] == "blood test -k pulse"
    assert any(item["stage"] == "client" and item["symbol"] == "book_client" for item in script["sources"])
    event = describe(app, "inspect", "POST", "/pulse/books/events", *args)
    assert [(item["stage"], item["file"], item["symbol"]) for item in event["sources"]] == [
        ("authorization", "apps/garden/registry.blood", "request_account"),
        ("dispatch", "apps/garden/books_pulse.blood", "book_pulse"),
        ("event", "apps/garden/books_pulse.blood", "book_pulse_action"),
        ("links", "apps/garden/books_pulse_links.blood", "BookPulseRoute.to_path"),
        ("storage", "apps/garden/library_books.blood", "BookRepository"),
        ("render", "apps/garden/books_pulse.blood", "book_frame"),
    ], event["sources"]
    assert "auth.Accounts" not in describe(app, "inspect", "GET", "/api/notices", *args)["services"]
    for method in ("GET", "POST"):
        verify = describe(app, "inspect", method, "/users/reauthenticate", *args)
        assert verify["status"] == 200 and verify["focused_test"] == "blood test -k users"
        files = {part["stage"]: part["file"] for part in verify["sources"]}
        assert files["authorization"] == "apps/garden/user_verification.blood"
        if method == "POST":
            assert files["delivery"] == "apps/garden/accounts_user_notifier.blood"
    topics = describe(app, "channels", *args)
    assert [c["topic"] for c in topics] == ["room:{subject}", "feed:{subject}"]
    assert all(topic["worker_events"] == ["message"] for topic in topics)
    with TemporaryDirectory() as private:
        root = Path(private)
        env = {
            "BLOOD_AUTH_PATH": str(root / "accounts"),
            "BLOOD_MAIL_PATH": str(root / "mail"),
            "BLOOD_DB_PATH": str(root / "garden.sqlite3"),
            "BLOOD_SESSION_KEY": eagle(app, "gen.secret").strip(),
        }
        with listener(app, binary, **env) as port:
            browser = Path(__file__).with_suffix(".mjs")
            for check in [browser, browser.with_name("verification.mjs")]:
                subprocess.run(
                    ["node", str(check)],
                    env=dict(os.environ, BLOOD_PORT=str(port), AUTH_TEST_DIR=str(root)),
                    timeout=180 if check == browser else 900, check=True,
                )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp))
        binary = app / "server"
        command(app, "blood", "build", "garden.main", "--dev", "-o", binary, "--all-errors")
        exercise(app, binary)
        eagle(app, "test")
        print("Two-account HTTP, pulse stream, WebSocket and long-poll isolation checks passed")
