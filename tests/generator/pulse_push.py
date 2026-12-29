"""A generated Pulse page receives only hints for the current viewer's successful writes."""

from contextlib import closing
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from fields import User
from fresh import command, describe, eagle, listener
from pulse_forms import Stream, SECRET

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chat"))
from listener import Client, assert_reply

TOPIC = "pulse/book"


def create(directory, scoped=False, revision=None, *, phoenix=False):
    layout = ["--split", "--typed", "--binary-id", "--db-workers", "2",
              "--db-wait-ms", "500", "--linked-reads"] if scoped else ["--workspace"]
    if revision:
        layout.extend(["--rev", revision])
    eagle(directory, "new", "press", *layout)
    project = directory / "press"
    if scoped:
        eagle(project, "gen.auth", "Accounts", "User", "users")
    fields = ["Library", "Book", "books", "title:unique", "notes:optional", "pin:redact"]
    policy = ["--scope"] if scoped else []
    feature = ["gen.pulse", *fields, "--web", "Office", *policy]
    before = (project / "eagle.json").read_bytes()
    for flags in (["--push"], ["--push", "--forms"], ["--javascript", "--push", "--push"]):
        eagle(project, *feature, *flags, code=2)
        assert (project / "eagle.json").read_bytes() == before
    eagle(project, *feature, "--push", "--forms", "--javascript")
    web = project / "apps/press"
    source = (web / "books_client.blood").read_text()
    assert source.count('watchPulse(page, "pulse/book")') == 1
    assert "interval: 60000" in source and "@push" not in source
    assert (web / "user_socket.blood").is_file()
    if scoped:
        domain = project / "pkg/press_data"
        assert "publisher" not in (domain / "package.blood").read_text()
        assert "WriteEvents.committed" in (domain / "registry.blood").read_text()
        eagle(project, "gen.channel", "Room", "--worker")
        eagle(project, "gen.logger")
    eagle(project, "gen.json", "Library", "Book", "books")
    if phoenix:
        add_phoenix(project, web, policy)
    assert describe(project, "doctor", "--modules", "--json")["ok"]
    assert TOPIC in json.dumps(describe(project, "guide", "Book", "--json"))
    return project


def add_phoenix(project, web, policy):
    fields = ["title:unique", "notes:optional", "pin:redact"] if policy else ["title"]
    args = ["gen.pulse", "Catalog", "Memo", "memos", *fields, "--web", "Office", *policy]
    worker = web / "socket_worker.blood"
    before = (project / "eagle.json").read_bytes()
    existing = worker.read_bytes() if worker.exists() else None
    for flags in (["--phoenix"], ["--javascript", "--phoenix", "--phoenix"],
                  ["--javascript", "--phoenix", "--forms", "--forms"]):
        eagle(project, *args, *flags, code=2)
        assert (project / "eagle.json").read_bytes() == before
    editor = ["--forms", "--validate-on-change", "--pages"] if policy else []
    eagle(project, *args, "--phoenix", "--push", "--javascript", *editor)
    if existing:
        assert worker.read_bytes() == existing
    report = describe(project, "guide", "Memo", "--json")
    item = next(row for row in report["features"] if row["kind"] == "pulse")
    assert item["page_topic"].startswith("lv:eagle-") and item["push_topic"] == "pulse/memo"
    assert "PULSE_CLIENT.md" in item["sources"]
    if policy:
        assert item["validate_on_change"] == ["title", "notes"]
    if os.environ.get("EAGLE_BROWSER") == "1":
        command(project, "npm", "--prefix", "pulse_client", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
        command(project, "npm", "--prefix", "pulse_client", "run", "build")


def socket_for(port, user):
    cookie = "; ".join(f"{k}={v.value}" for k, v in user.cookies.items())
    return Client(port, "pulse", extra_headers=[("Cookie", cookie)])


class PageForm(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.fields = {}
        self.root = self.ticket = None
        self.feed(body.decode())
        self.close()
        assert self.root and self.ticket and self.fields["stream"] == self.ticket

    def handle_starttag(self, tag, attrs):
        node = dict(attrs)
        if "data-phx-main" in node:
            self.root = node["id"]
            self.ticket = node["data-phx-session"]
        elif tag == "input" and node.get("type") == "hidden":
            self.fields[node["name"]] = node["value"]


def verify_editor(ws, form, model, topic, base):
    # The page owns the selection. Reconcile the list between opening
    # the editor and saving, then replay the old form verbatim.
    def send(ref, kind, name, value, expected="ok"):
        action = {"type": kind, "event": name, "value": value}
        ws.send(["p", ref, topic, "event", action])
        response = ws.receive()
        assert response[1] == ref and response[3] == "phx_reply"
        assert response[4]["status"] == expected, (ref, expected)
        assert "private-editor-test-value" not in json.dumps(response)
        return response[4].get("response")

    send("click", "click", "new", {}, "error")
    for ref, url in (("outside", base + "-other/new"), ("bad", base + "/0/edit"),
                     ("cursor", base + "/new?after=1"), ("foreign", "https://other.invalid/office/pulse/memos")):
        ws.send(["p", ref, topic, "live_patch", {"url": url}])
        assert_reply(ws.receive(), ref, "error")
    ws.send(["p", "open", topic, "live_patch", {"url": base + "/new"}])
    opened = ws.receive()
    assert_reply(opened, "open")
    assert "live_patch" not in opened[4]["response"]
    blank = send("blank", "hook", "validate", {"field": "title", "value": "  "})
    assert list(blank) == ["diff"] and list(blank["diff"]) == ["r"] and blank["diff"]["r"]
    assert send("ok", "hook", "validate", {"field": "title", "value": "New"}) == {"diff": {"r": []}}
    send("redacted", "hook", "validate", {"field": "pin", "value": "private-editor-test-value"}, "error")
    send("unexpected", "hook", "validate", {"field": "notes", "value": "", "id": 1}, "error")
    send("rows", "form", "refresh", urlencode(form.fields))
    fields = {"_csrf_token": form.fields["_csrf_token"], "_pulse_revision": 1, "version": 0,
              model + "[title]": "From the editor", model + "[notes]": "", model + "[pin]": "private-editor-test-value"}
    saved = send("save", "form", "create", urlencode(fields))
    assert saved["live_patch"] == {"to": "/office/pulse/memos", "kind": "replace"}
    send("replay", "form", "create", urlencode(fields), "error")
    fields["_pulse_revision"] = 2
    fields[model + "[title]"] = "No open editor"
    send("closed", "form", "create", urlencode(fields), "error")


def connected_form(user, path="/office/pulse/memos", editor=None):
    """Exercise the real list with no JavaScript packages or client-side state."""
    body, headers = user.issue("GET", path)
    assert "no-store" in headers["Cache-Control"]
    form = PageForm(body)
    topic = "lv:" + form.root
    packet = {"url": user.origin + path, "session": form.ticket,
              "params": {"_csrf_token": form.fields["_csrf_token"]}}
    with socket_for(user.port, user) as ws:
        for ref, params in [("wrong-path", {"url": user.origin + path + "-other"}),
                            ("missing-token", {"params": {}})]:
            ws.send([ref, ref, topic, "phx_join", {**packet, **params}])
            assert_reply(ws.receive(), ref, "error")
        ws.send(["p", "p", topic, "phx_join", packet])
        response = ws.receive()
        assert response[1] == "p" and "rendered" in response[4]["response"]
        hook = {"type": "hook", "event": "refresh", "value": {}}
        ws.send(["p", "input", topic, "event", {**hook, "value": {"after": "42"}}])
        assert_reply(ws.receive(), "input", "error")
        ws.send(["p", "read", topic, "event", hook])
        assert_reply(ws.receive(), "read")
        action = {"type": "form", "event": "refresh", "value": urlencode(form.fields)}
        ws.send(["p", "bad", topic, "event", {**action, "value": ""}])
        assert_reply(ws.receive(), "bad", "error")
        ws.send(["p", "valid", topic, "event", action])
        assert_reply(ws.receive(), "valid")
        if editor:
            verify_editor(ws, form, editor, topic, user.origin + path)
            body = user.issue("GET", path)[0]
            assert body.count(b"From the editor") == 1 and b"No open editor" not in body
        barrier(ws)
        ws.send(["p", "leave", topic, "phx_leave", {}])
        assert_reply(ws.receive(), "leave")
    user.issue("POST", path + "/events", status=303, body=urlencode(form.fields),
               headers={"Content-Type": "application/x-www-form-urlencoded"})
    # A native refresh retires the previous ticket.
    with socket_for(user.port, user) as ws:
        ws.send(["retired", "retired", topic, "phx_join", packet])
        assert_reply(ws.receive(), "retired", "error")


def join(client):
    client.send(["1", "1", TOPIC, "phx_join", {}])
    assert_reply(client.receive(), "1")


def barrier(client):
    client.send([None, "ready", "phoenix", "heartbeat", {}])
    assert_reply(client.receive(), "ready")


def hint(client):
    packet = client.receive()
    assert packet[0] in (None, "1") and packet[1:] == [None, TOPIC, "refresh", {}], packet


def exercise(project, binary, scoped, *, phoenix=False):
    topics = describe(project, "channels", "--app", binary)
    expected = [TOPIC] + (["room:{subject}"] if scoped else [])
    if phoenix:
        assert topics[-1]["topic"].startswith("lv:eagle-")
        page_events = ["event", "cids_will_destroy", "cids_destroyed"]
        if scoped:
            page_events.append("live_patch")
        assert topics[-1]["worker_events"] == page_events
        expected.extend(["pulse/memo", topics[-1]["topic"]])
    assert [row["topic"] for row in topics] == expected
    if scoped:
        events = ["message", *topics[-1]["worker_events"]] if phoenix else ["message"]
        assert not topics[0]["worker_events"] and topics[1]["worker_events"] == events
    with TemporaryDirectory() as home:
        mail = Path(home) / "mail"
        database = Path(home) / "press.sqlite3"
        with listener(project, binary, BLOOD_MAIL_PATH=str(mail), BLOOD_DB_PATH=str(database),
                      BLOOD_WORKERS="4", BLOOD_THREADS="3") as port:
            first, other = User(port), User(port)
            if scoped:
                first.sign_in("first@example.test", mail)
                other.sign_in("other@example.test", mail)
            if phoenix:
                connected_form(first, editor="memo" if scoped else None)
            editor, reader = Stream(first), Stream(other)
            draft = {"book[title]": "On the wing", "book[notes]": "New", "book[pin]": SECRET}
            with socket_for(port, first) as a, socket_for(port, other) as b:
                join(a)
                join(b)
                # Socket clients can subscribe, never publish or write a record.
                a.send(["1", "2", TOPIC, "refresh", {}])
                assert_reply(a.receive(), "2", "error")
                assert not editor.send("refresh")
                barrier(a)
                created = editor.send("create", **draft)
                row, = [key for key in created if key.startswith("record-")]
                key = row.removeprefix("record-")
                hint(a)
                if not scoped:
                    hint(b)
                barrier(b)
                records = reader.send("refresh")
                assert (row in records) == (not scoped)
                assert "Already in use." in editor.send("create", **draft)["editor"]
                barrier(a)
                editor.send("edit", value=key)
                editor.send("update", value=key, record_version=1,
                            **{**draft, "book[title]": "Returned"})
                hint(a)
                if not scoped:
                    hint(b)
                editor.send("edit", value=key)
                editor.send("delete", value=key, record_version=2)
                hint(a)
                if not scoped:
                    hint(b)
                barrier(a)
                barrier(b)
                assert not first.call("GET", "books")[0]["entries"]
                if scoped:
                    # The database owns this command beyond the HTTP deadline.
                    # No hint before commit, exactly one afterward, private to a.
                    with closing(sqlite3.connect(database)) as gate:
                        gate.execute("BEGIN IMMEDIATE")
                        try:
                            editor.send("create", 504, **draft)
                            assert gate.execute("SELECT COUNT(*) FROM books").fetchone() == (0,)
                            barrier(a)
                            barrier(b)
                        finally:
                            gate.rollback()
                        hint(a)
                        assert gate.execute("SELECT title FROM books").fetchall() == [(draft["book[title]"],)]
                    barrier(a)
                    barrier(b)
                    assert not other.call("GET", "books")[0]["entries"]
            if os.environ.get("EAGLE_BROWSER") == "1":
                scripts = ["pulse_push.mjs"] + (["pulse_phoenix.mjs"] if phoenix else [])
                for script in scripts:
                    subprocess.run(["node", str(Path(__file__).with_name(script))],
                                   env=dict(os.environ, BLOOD_PORT=str(port),
                                            TEST_MAILBOX=str(mail) if scoped else ""), check=True, timeout=115)


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    scoped = "--scope" in sys.argv
    phoenix = "--phoenix" in sys.argv
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp), scoped, revision, phoenix=phoenix)
        eagle(app, "deps")
        # Compile all generated fixtures too. The web app installs the
        # publisher while standalone repository tests keep the quiet owner.
        eagle(app, "test")
        server = app / "server"
        command(app, "blood", "build", "press.main", "--dev", "--frozen", "--all-errors", "-o", server)
        exercise(app, server, scoped, phoenix=phoenix)
        print("Generated Pulse push passed write notifications, scoped delivery and recovery")
