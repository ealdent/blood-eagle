"""Upload bounded binary controls through real generated browser forms."""

from base64 import b64encode
from contextlib import closing
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from fields import User
from resources import Inputs
from fresh import command, describe, eagle, listener


def create(root, revision=None, *, phoenix=False):
    flags = ["--rev", revision] if revision else []
    eagle(root, "new", "records", "--split", "--typed", "--binary-id", *flags)
    app = root / "records"
    eagle(app, "gen.auth", "Accounts", "User", "users", "--default-scope")
    resource = ["Archive", "Card", "cards"]
    data = ["photo:binary", "title:unique", "proof:redact:optional:binary"]
    manifest = app / "eagle.json"
    baseline = manifest.read_bytes()
    for invalid in ("", "title", "missing", "photo,photo", ",photo", "photo,"):
        eagle(app, "gen.resource", *resource, *data, "--uploads", invalid, code=2)
    for mode in ("gen.pulse", "gen.json", "gen.context"):
        eagle(app, mode, *resource, *data, "--uploads", "photo", code=2)
    eagle(app, "gen.html", *resource, *data, "--uploads", "photo", "--only", "index", code=2)
    assert manifest.read_bytes() == baseline
    create = ["gen.resource", *resource, *data, "--uploads", "photo,proof"]
    for field in ("photo", "proof", "missing"):
        eagle(app, *create, "--summary", field, code=2)
    if phoenix:
        create.extend(["--summary", "title"])
    proposal = describe(app, "plan", "--source", *create)
    planned = {p["path"]: p["source"] for p in proposal["files"]}
    assert "controller.multipart_index" in planned["apps/records/cards_html.blood"]
    assert "multipart_index" not in planned["apps/records/cards_json.blood"]
    # The direct Pulse command installs the same editor on a new resource.
    direct = ["gen.pulse", *resource, *data, "--uploads", "photo,proof", "--javascript", "--forms"]
    direct_files = describe(app, "plan", "--source", *direct)["files"]
    mapped = {row["path"]: row["source"] for row in direct_files}
    assert "controller.multipart_index" in mapped["apps/records/cards_html.blood"]
    assert "card_form(req, false)" in mapped["apps/records/cards_pulse.blood"]
    assert "multipart: true" in mapped["apps/records/cards_pulse_forms.blood"]
    assert manifest.read_bytes() == baseline
    eagle(app, *create)
    for path, source in planned.items():
        assert (app / path).read_text() == source
    eagle(app, "gen.pulse", *resource, "--forms", "--javascript", "--uploads", "proof", code=2)
    before = manifest.read_bytes()
    for preview in ("photo,photo", "title", "other"):
        eagle(app, "gen.pulse", *resource, "--forms", "--javascript", "--phoenix",
              "--image-previews", preview, code=2)
    eagle(app, "gen.pulse", *resource, "--forms", "--javascript", "--image-previews", "photo", code=2)
    assert manifest.read_bytes() == before
    transport = ["--phoenix", "--image-previews", "photo"] if phoenix else []
    eagle(app, "gen.pulse", *resource, "--forms", "--javascript", "--pages", "--validate-on-change", *transport)
    if phoenix and os.environ.get("EAGLE_BROWSER") == "1":
        command(app, "npm", "--prefix", "pulse_client", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
        command(app, "npm", "--prefix", "pulse_client", "run", "build")
    eagle(app, "gen.resource", "Archive", "Code", "codes", "name", "icon:binary", "--uploads", "icon",
          "--only", "create", "--no-scope")
    summary = describe(app, "guide", "Card", "--json")
    targets = [row["kind"] for row in summary["features"] if "uploads" in row]
    assert targets == ["html", "pulse"]
    pulse, = [row for row in summary["features"] if row["kind"] == "pulse"]
    assert pulse["uploads"] == ["photo", "proof"] and pulse["validate_on_change"] == ["title"]
    assert pulse.get("upload_topic") == ("lvu:*" if phoenix else None)
    assert pulse.get("summary_field") == ("title" if phoenix else None)
    assert pulse.get("image_previews") == (["photo"] if phoenix else None)
    assert describe(app, "doctor", "--json", "--modules")["ok"]
    return app


class Controls(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.files = {}
        self.forms = []
        self.feed(page.decode())

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "form" and data.get("enctype") == "multipart/form-data":
            self.forms.append(data)
        if tag == "input" and data.get("type") == "file":
            assert "value" not in data and data["name"] not in self.files
            self.files[data["name"]] = data


BOUNDARY = b"eagle-upload-test"
PHOTO = b"\x00\xffbinary\r\n--eagle-upload-test-suffix\r\n\x80\x7f"
PROOF = b"private copy - never echo"
NEW_PHOTO = bytes(range(256)) * 48
EMPTY = ("", b"")


def submit(client, url, files, *, title="Receipt", version=None, extra=(), status=303, csrf=True, method="POST", accept="text/html"):
    fields = [("card[title]", title)] + list(extra)
    if csrf:
        fields.append(("_csrf_token", client.token))
    if version is not None:
        fields.extend([("_method", "patch"), ("version", str(version))])
    lines = []
    for key, value in fields:
        lines.append(f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}'.encode())
    for name, values in files:
        filename, body = values
        lines.append((f'Content-Disposition: form-data; name="card[{name}]"; filename="{filename}"\r\n'
                      'Content-Type: application/octet-stream\r\n\r\n').encode() + body)
    marker = b"--" + BOUNDARY
    body = b"".join(marker + b"\r\n" + line + b"\r\n" for line in lines) + marker + b"--\r\n"
    return client.issue(method, url, body=body, status=status, headers={
        "Accept": accept, "Content-Type": f'multipart/form-data; boundary="{BOUNDARY.decode()}"'
    })


def hidden(page):
    for payload in [PHOTO, PROOF, NEW_PHOTO]:
        assert payload not in page and b64encode(payload) not in page
    assert b"picture.bin" not in page and b"private.bin" not in page


def stored(db):
    with closing(sqlite3.connect(db)) as connection:
        return connection.execute("SELECT title, photo, proof, version FROM cards").fetchall()


def text(data):
    return b64encode(data).decode()


def contract(project, binary, phoenix):
    paths = describe(project, "openapi", "--app", binary)["paths"]
    media = "multipart/form-data"
    form = "application/x-www-form-urlencoded"
    body = paths["/cards"]["post"]["requestBody"]
    assert body["required"] and set(body["content"]) == {media}
    schema = body["content"][media]["schema"]
    assert set(schema["required"]) == {"card[photo]", "card[title]"}
    fields = schema["properties"]
    assert fields["card[photo]"] == fields["card[proof]"] == {
        "type": "string", "format": "binary", "x-min-bytes": 1, "x-max-bytes": 12288,
    }
    assert set(fields) == {"_csrf_token", "card[title]", "card[photo]", "card[proof]"}
    member = paths["/cards/{id}"]
    for method in ("patch", "put", "post"):
        edit = member[method]["requestBody"]
        assert edit["required"] and set(edit["content"]) == {form, media}
        schema = edit["content"][media]["schema"]
        assert "_clear_proof" in schema["properties"]
        expected = {"version", "_method"} if method == "post" else {"version", "card[title]"}
        assert set(schema["required"]) == expected
    assert set(member["delete"]["requestBody"]["content"]) == {form}
    assert set(paths["/codes"]) == set(paths["/api/codes"]) == {"post"}
    assert "/codes/new" in paths and "/codes/{id}" not in paths and "/api/codes/{id}" not in paths
    assert set(paths["/codes"]["post"]["requestBody"]["content"]) == {media}
    assert set(paths["/api/codes"]["post"]["requestBody"]["content"]) == {"application/json"}
    assert set(paths["/api/cards"]["post"]["requestBody"]["content"]) == {"application/json"}
    route = describe(project, "inspect", "POST", "/cards", "--app", binary)
    assert any(p["file"] and p["name"] == "card[photo]" for p in route["multipart"])
    assert any(s["symbol"] == "card_form" for s in route["sources"])
    for method, path in (("GET", "/cards/new"), ("DELETE", "/cards/one")):
        plain = describe(project, "inspect", method, path, "--app", binary)
        assert "multipart" not in plain and all(s["symbol"] != "card_form" for s in plain["sources"])
    events = "/pulse/cards/events"
    if phoenix:
        topics = describe(project, "channels", "--app", binary)
        assert len(topics) == 2 and topics[0]["topic"].startswith("lv:eagle-")
        assert topics[1]["topic"] == "lvu:*" and not topics[1]["worker_events"]
        assert topics[1]["source"] == "apps/records/registry.blood"
        event_route = describe(project, "inspect", "POST", events, "--app", binary)
        assert "multipart" not in event_route and all(s["stage"] != "uploads" for s in event_route["sources"])
        assert media not in paths[events]["post"].get("requestBody", {}).get("content", {})
    else:
        event_op = paths[events]["post"]["requestBody"]
        assert event_op["required"] and set(event_op["content"]) == {form, media}
        event_data = event_op["content"][media]["schema"]
        assert event_data["required"] == ["event"]
        assert event_data["properties"]["card[photo]"] == fields["card[photo]"]
        assert "record_version" in event_data["properties"] and "_clear_proof" in event_data["properties"]
        event_route = describe(project, "inspect", "POST", events, "--app", binary)
        assert any(s["symbol"] == "card_form" and s["file"].endswith("cards_html.blood")
                   for s in event_route["sources"] if s["stage"] == "uploads")
    mount = describe(project, "inspect", "GET", "/pulse/cards", "--app", binary)
    assert not any(s["stage"] == "uploads" for s in mount["sources"])
    cases = [
        {"path": "/cards/new", "handler": "cards.new", "params": []},
        {"path": "/cards", "method": "POST", "id": route["id"]},
        {"path": "/cards/not-a-uuid", "handler": "cards.show", "params": ["not-a-uuid"]},
        {"path": "/codes", "method": "GET", "status": 405, "allow": "POST"},
        {"path": "/codes/one", "status": 404},
    ]
    fixture = project / "route-cases.json"
    fixture.write_text(json.dumps(cases))
    args = ["routes", "--check", "--cases", fixture.name, "--app", binary]
    checked = describe(project, *args)
    assert checked["cases"] == {"checked": 5, "verified": 5}
    assert not checked["errors"] and "5/5 cases verified" in eagle(project, *args, "--table")
    cases[2]["params"] = ["different"]
    fixture.write_text(json.dumps(cases))
    failed = describe(project, *args, code=1)
    assert failed["cases"] == {"checked": 5, "verified": 4}
    assert failed["errors"][0]["code"] == "case_wrong_params"
    assert "not-a-uuid" not in json.dumps(failed) and "different" not in json.dumps(failed)
    many = [{"path": f"/cards/{i}", "handler": "cards.show", "params": [str(i)]} for i in range(4096)]
    fixture.write_text(json.dumps(many))
    assert describe(project, *args)["cases"] == {"checked": 4096, "verified": 4096}
    fixture.write_text(json.dumps(many + [many[0]]))
    eagle(project, "routes", "--check", "--cases", fixture.name, "--app", "./missing", code=2)
    fixture.write_text('[{"path":"/","handlr":"typo"}]')
    eagle(project, "routes", "--check", "--cases", fixture.name, "--app", "./missing", code=2)


def pulse_files(user, other, db):
    path = "/pulse/cards"
    fields = Inputs(user.issue("GET", path)[0]).values
    assert fields["version"] == "0"
    fields.pop("event", None)
    fields.pop("_csrf_token")
    photo = ("photo", ("picture.bin", PHOTO))
    proof = ("proof", ("private.bin", PROOF))
    empty = [("photo", EMPTY), ("proof", EMPTY)]
    clear = ("_clear_proof", "true")

    def send(event, files=(), *, title="Journey", status=200, actor=user, state=None,
             change=(), csrf=True):
        args = list((state or fields).items()) + [("event", event), *change]
        body, headers = submit(actor, path + "/events", files, title=title, status=status,
                               csrf=csrf, extra=args, accept="application/json")
        hidden(body)
        if status not in (200, 409):
            return
        assert headers["Cache-Control"] == "private, no-store"
        patch = json.loads(body)
        if status == 409:
            assert patch["reset"] and str(patch["version"]) == fields["version"]
            return
        target = state or fields
        assert str(patch["base"]) == target["version"]
        assert patch["version"] == patch["base"] + 1
        target["version"] = str(patch["version"])
        return {row["key"]: row["markup"] for row in patch["changes"]["write"]}

    # Byte limits and event admission apply before a write can advance the stream.
    send("create", [photo], csrf=False, status=403)
    send("create", [photo, photo], status=400)
    send("create", [("photo", ("large", NEW_PHOTO + b"x"))], status=413)
    send("create", [photo], change=[clear], status=400)
    send("refresh", [photo], status=400)
    send("create", [photo], change=[("card[photo]", text(PHOTO))], status=400)
    for field in ("photo", "proof"):
        user.form(path + "/events", {"event": "validate", "field": field, "value": "draft"}, 400)
    user.form(path + "/events", {**fields, "event": "create", "card[photo]": text(PHOTO)}, 400)
    assert stored(db) == []
    assert "errors" in send("create", [photo, proof], title="")["editor"]
    old = fields.copy()
    created = send("create", [photo, proof])
    key, = [name.removeprefix("record-") for name in created if name.startswith("record-")]
    assert stored(db) == [("Journey", text(PHOTO), text(PROOF), 1)]
    send("create", [photo], title="Replayed", state=old, status=409)
    for suffix in ("", "/" + key, "/" + key + "/edit"):
        hidden(user.issue("GET", path + suffix)[0])
    current = [("value", key), ("record_version", "1")]
    send("update", [proof], change=[*current, clear], status=400)
    send("update", empty, change=[*current, ("_clear_photo", "true")], status=400)
    send("update", empty, change=current, title="Keep")
    assert stored(db) == [("Keep", text(PHOTO), text(PROOF), 2)]
    assert "This record changed" in send("update", [photo], change=current)["editor"]
    visitor = Inputs(other.issue("GET", path)[0]).values
    visitor.pop("event", None)
    visitor.pop("_csrf_token")
    current[1] = ("record_version", "2")
    denied = send("update", [photo], change=current, state=visitor, actor=other)
    assert "Record unavailable." in denied["editor"]
    assert stored(db) == [("Keep", text(PHOTO), text(PROOF), 2)]
    send("update", [("photo", ("picture.bin", NEW_PHOTO))], change=[*current, clear], title="Replace")
    assert stored(db) == [("Replace", text(NEW_PHOTO), None, 3)]
    user.form("/cards/" + key, {"_method": "delete", "version": "3"}, status=303)
    assert stored(db) == []


def socket_files(user, other, db):
    """Drive a connected form without scripts and confirm its stored bytes."""
    from urllib.parse import urlencode
    from pulse_push import PageForm, socket_for

    path = "/pulse/cards/new"
    body, _ = user.issue("GET", path)
    page = PageForm(body)
    topic = "lv:" + page.root
    token = page.fields["_csrf_token"]
    revision = page.fields["_pulse_revision"]
    join = {"url": user.origin + path, "session": page.ticket, "params": {"_csrf_token": token}}
    controls = Controls(body)
    assert set(controls.files) == {"card[photo]", "card[proof]"}
    entries = {"photo": ("0", NEW_PHOTO), "proof": ("1", PROOF)}
    fields = {"_csrf_token": token, "_pulse_revision": revision, "version": "0", "card[title]": "Wire"}

    def receive(ws, ref, status):
        packet = ws.receive()
        while packet[2].startswith("lvu:") and packet[3] == "phx_close":
            packet = ws.receive()
        assert packet[1] == ref and packet[3] == "phx_reply" and packet[4]["status"] == status, ref
        response = packet[4].get("response")
        if packet[2] == topic:
            for private in (text(PROOF), text(NEW_PHOTO), "proof.bin", "photo.bin"):
                assert private not in json.dumps(response)
        return response

    def offer(key):
        index, data = entries[key]
        return {"ref": "pulse-upload-" + key, "entries": [
            {"ref": index, "type": "application/octet-stream", "name": key + ".bin", "size": len(data)}
        ]}

    with socket_for(user.port, user) as ws:
        def send(ref, kind, payload, status="ok"):
            ws.send(["p", ref, topic, kind, payload])
            return receive(ws, ref, status)

        def choose(key, ref, status="ok", **overrides):
            selection = offer(key)
            meta = {"_target": f"card[{key}]", "token": token, "revision": revision}
            meta.update(overrides)
            send(ref, "event", {"event": "choose-" + key, "type": "form", "meta": meta, "value": "",
                               "uploads": {selection["ref"]: selection["entries"]}}, status)

        def submit_form(ref, status="error", **extra):
            return send(ref, "event", {"event": "create", "type": "form",
                                      "value": urlencode({**fields, **extra})}, status)

        send("p", "phx_join", join)
        choose("photo", "old", "error", revision=str(int(revision) + 1))
        choose("photo", "cancelled", "error", token="")
        choose("photo", "unrelated", "error", _target="card[proof]")
        submit_form("ordinary", **{"card[photo]": text(PHOTO)})
        choose("photo", "primary")
        choose("proof", "secondary")
        submit_form("incomplete")
        assert stored(db) == []
        for key, (index, data) in entries.items():
            reply = send("allow" + index, "allow_upload", offer(key))
            assert reply["config"]["chunk_size"] == 12288
            # The browser can send an entire file in one frame. A client
            # is still allowed to split it across smaller binary messages.
            size = 4096
            transfer = "lvu:" + index
            packet = {"token": reply["entries"][index]}
            channel = "u" + index
            with socket_for(other.port, other) as second:
                second.send([channel, channel, transfer, "phx_join", packet])
                receive(second, channel, "error")
            ws.send([channel, channel, transfer, "phx_join", packet])
            receive(ws, channel, "ok")
            progress = {"ref": "pulse-upload-" + key, "entry_ref": index, "progress": 100}
            send("partial" + index, "progress", progress, "error")
            for start in range(0, len(data), size):
                ref = "chunk" + index + str(start)
                prefix = bytes([0, len(channel), len(ref), len(transfer), 5])
                ws.send(prefix + (channel + ref + transfer + "chunk").encode() + data[start:start + size], 2)
                receive(ws, ref, "ok")
            send("complete" + index, "progress", progress)
            if key == "photo":
                submit_form("only-one")
                assert stored(db) == []
        submit_form("clear", _clear_proof="true")
        submit_form("save", "ok")
        submit_form("replay")
        assert stored(db) == [("Wire", text(NEW_PHOTO), text(PROOF), 1)]
    with closing(sqlite3.connect(db)) as connection:
        key, = connection.execute("SELECT id FROM cards WHERE title = 'Wire'").fetchone()
    user.form("/cards/" + key, {"_method": "delete", "version": "1"}, status=303)
    assert stored(db) == []


def exercise(project, binary, *, phoenix=False):
    contract(project, binary, phoenix)
    with TemporaryDirectory() as scratch:
        db = Path(scratch) / "records.sqlite3"
        mail = Path(scratch) / "mail"
        env = {"BLOOD_DB_PATH": str(db), "BLOOD_MAIL_PATH": str(mail)}
        with listener(project, binary, **env) as port:
            user = User(port)
            user.sign_in("record@example.test", mail)
            controls = Controls(user.issue("GET", "/cards/new")[0])
            assert len(controls.forms) == 1 and controls.forms[0]["action"] == "/cards"
            assert set(controls.files) == {"card[photo]", "card[proof]"}
            assert "required" in controls.files["card[photo]"] and "required" not in controls.files["card[proof]"]
            photo = ("photo", ("picture.bin", PHOTO))
            proof = ("proof", ("private.bin", PROOF))
            submit(user, "/cards", [photo, proof], csrf=False, status=403)
            submit(user, "/cards", [photo, photo], status=400)
            submit(user, "/cards", [photo, ("unknown", ("other.bin", b"data"))], status=400)
            submit(user, "/cards", [photo], extra=[("card[photo]", text(PHOTO))], status=400)
            submit(user, "/cards", [("photo", ("empty", b""))], status=400)
            submit(user, "/cards", [("photo", ("", b"data"))], status=400)
            submit(user, "/cards", [("photo", ("large", NEW_PHOTO + b"x"))], status=413)
            user.form("/cards", {"card[title]": "Input", "card[photo]": text(PHOTO)}, 400)
            invalid, _ = submit(user, "/cards", [photo, proof], title="", status=422)
            hidden(invalid)
            assert len(Controls(invalid).files) == 2 and stored(db) == []
            _, headers = submit(user, "/cards", [photo, proof])
            path = headers["Location"]
            assert path.startswith("/cards/")
            assert stored(db) == [("Receipt", text(PHOTO), text(PROOF), 1)]
            for url in [path, "/cards", "/pulse/cards", path + "/edit"]:
                page = user.issue("GET", url)[0]
                hidden(page)
            edit = Controls(page)
            assert all("required" not in attrs for attrs in edit.files.values())
            assert b'name="_clear_proof"' in page and b'name="_clear_photo"' not in page
            api, _ = user.call("GET", path[1:])
            assert api["photo"] == text(PHOTO) and "proof" not in api
            changed = [("photo", ("second.bin", NEW_PHOTO)), ("proof", EMPTY)]
            clear = [("_clear_proof", "true")]
            submit(user, path, [photo], version=1, method="DELETE", status=415)
            submit(user, path, [photo, proof], extra=clear, version=1, status=400)
            submit(user, path, changed, extra=clear + clear, version=1, status=400)
            submit(user, path, [("photo", EMPTY), ("proof", EMPTY)], title="Same", version=1)
            assert stored(db) == [("Same", text(PHOTO), text(PROOF), 2)]
            submit(user, path, changed, title="Stale", version=1, status=409)
            submit(user, path, changed, title="Replaced", version=2, extra=clear)
            assert stored(db) == [("Replaced", text(NEW_PHOTO), None, 3)]
            second = User(port)
            second.sign_in("other@example.test", mail)
            submit(second, path, [photo, proof], version=3, status=404)
            second.issue("GET", path, status=404)
            assert stored(db) == [("Replaced", text(NEW_PHOTO), None, 3)]
            user.form(path, {"_method": "delete", "version": "3"}, status=303)
            assert stored(db) == []
            assert not (project / "picture.bin").exists() and not (project / "private.bin").exists()
            if phoenix:
                socket_files(user, second, db)
                print("Verified LiveSocket input selection, grants, binary chunks, completion and editor revisions")
            else:
                pulse_files(user, second, db)
                print("Verified Pulse file policy, stream and record versions, retention, privacy and scope")
            if os.environ.get("EAGLE_BROWSER") == "1":
                subprocess.run(
                    ["node", str(Path(__file__).with_suffix(".mjs"))],
                    env=dict(os.environ, BLOOD_PORT=str(port), TEST_MAILBOX=str(mail),
                             EAGLE_PHOENIX="1" if phoenix else "0"), timeout=140, check=True,
                )
                with closing(sqlite3.connect(db)) as connection:
                    assert connection.execute("SELECT name, icon FROM codes").fetchall() == [
                        ("I/O & Δ", text(NEW_PHOTO))
                    ]
                assert not (project / "note.bin").exists()
                expected = [
                    ("Plain", text(NEW_PHOTO), text(b"do not reveal"), 1),
                    ("Updated", text(NEW_PHOTO), None, 2),
                ]
                if phoenix:
                    expected.append(("Polled", text(NEW_PHOTO), None, 2))
                assert sorted(stored(db)) == sorted(expected)
                print("Verified script-free and enhanced file uploads, drafts and exact stored bytes in Chromium")


if __name__ == "__main__":
    rev = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as root:
        phoenix = "--phoenix" in sys.argv
        app = create(Path(root), rev, phoenix=phoenix)
        print("Verified binary control selection, template and ledger compatibility")
        if "--check" in sys.argv:
            eagle(app, "deps")
            command(app, "blood", "check", "--all-errors")
            server = app / "server"
            command(app, "blood", "build", "records.main", "--dev", "--all-errors", "-o", server)
            exercise(app, server, phoenix=phoenix)
            eagle(app, "test")
            print("Verified generated multipart forms, edit retention, redaction and scope")
