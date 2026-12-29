"""Exercise a generated app's public channel workers over both transports."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from extras import poll
from fresh import command, describe, eagle, listener, request

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chat"))
from listener import Client, TOPIC, assert_reply, join


def install_mounts(app):
    entry = app / "main.blood"
    main = entry.read_bytes()
    declarer = app / "socket_mounts.blood"
    manifest = app / "eagle.json"
    before = manifest.read_bytes()
    package = (app / "package.blood").read_bytes()
    handler = (app / "user_socket.blood").read_bytes()
    # A command needs a new dispatch arm. Do not partially install if the
    # application already owns a different main function.
    entry.write_bytes(main + b"\n// existing edit\n")
    eagle(app, "gen.socket", "User", "--mounts", code=2)
    assert entry.read_bytes() == main + b"\n// existing edit\n"
    assert manifest.read_bytes() == before and not declarer.exists()
    entry.write_bytes(main)
    eagle(app, "gen.socket", "User", "--mounts")
    assert (app / "package.blood").read_bytes() == package
    assert (app / "user_socket.blood").read_bytes() == handler
    eagle(app, "gen.socket", "User", "--mounts", code=2)
    default = '[socket.Mount.at("main", "/socket")]'
    template = declarer.read_text()
    assert default in template
    declarer.write_text(template.replace(default, '''[
        socket.Mount.at("main", "/socket"),
        socket.Mount.at("reader", "/spaces/{space}"),
        socket.Mount { name: "public", websocket: "/spaces/public/websocket" },
        socket.Mount { name: "inbox", longpoll: "/messages/{recipient}" },
    ]'''))
    return declarer.read_bytes()


def create(root, rev=None, *, mounts=False):
    extra = ["--rev", rev] if rev else []
    eagle(root, "new", "courier", *extra)
    app = root / "courier"
    eagle(app, "gen.socket", "User")
    if mounts:
        declarations = install_mounts(app)
    eagle(app, "gen.channel", "Room")
    channel = app / "room_channel.blood"
    channel.write_text(channel.read_text() + "\n// Own our handler\n")
    original = channel.read_bytes()
    eagle(app, "gen.channel", "Room", "--worker")
    assert channel.read_bytes() == original
    eagle(app, "gen.channel", "Room", "--worker", code=2)
    worker = app / "socket_worker.blood"
    # Exercise an actual edit to the application callback. This delay and
    # special message are test-only and never emitted by the generator.
    source = worker.read_text().replace("needs { std.sys.Clock }", "needs { std.sys.Clock, std.tasks.Tasks }")
    call = "        socket_event(ctx.peer, identity, message)"
    assert call in source
    worker.write_text(source.replace(call, '''        let value = message.payload.get("body") ?? std.json.Value.Null
        if value.as_str() == .Some("slow") {
            std.tasks.sleep(std.time.millis(1800)) ?? return channels.Action {}
            if ctx.cancelled() { return channels.Action {} }
        }
''' + call))
    edited = worker.read_bytes()
    eagle(app, "gen.presence", "Room")
    eagle(app, "gen.channel", "Feed")
    assert worker.read_bytes() == edited
    if mounts:
        assert (app / "socket_mounts.blood").read_bytes() == declarations
    eagle(app, "gen.channel", "Invalid", "--worker", "--worker", code=2)
    eagle(app, "gen.resource", "Books", "Book", "books", "title", "--worker", code=2)
    eagle(app, "deps")
    return app


def inspect_mounts(app, binary):
    options = ("--transport", "--app", binary)
    rows = describe(app, "routes", *options, BLOOD_WORKERS="0")
    assert [(row["method"], row["mount"], row["pattern"]) for row in rows] == [
        ("WS", "main", "/socket/websocket"),
        ("GET", "main", "/socket/longpoll"),
        ("POST", "main", "/socket/longpoll"),
        ("WS", "reader", "/spaces/{space}/websocket"),
        ("GET", "reader", "/spaces/{space}/longpoll"),
        ("POST", "reader", "/spaces/{space}/longpoll"),
        ("WS", "public", "/spaces/public/websocket"),
        ("GET", "inbox", "/messages/{recipient}"),
        ("POST", "inbox", "/messages/{recipient}"),
    ]
    for row in rows:
        assert row["source"] == "socket_mounts.blood" and row["result"] == "match"
        assert row["handler"] == "user_socket_connect" and row["handler_source"] == "user_socket.blood"
        assert row["transport"] == ("websocket" if row["method"] == "WS" else "longpoll")
    table = eagle(app, "routes", "--table", *options)
    assert "TRANSPORT" in table and "/messages/{recipient}" in table and "LANE" not in table

    target = "/spaces/secret%20id/websocket?token=do-not-log#private"
    assert describe(app, "inspect", "ws", "https://ignored.test" + target, *options) == rows[3]
    assert json.loads(command(app, binary, "transports", "WS", target)) == rows[3]
    assert describe(app, "inspect", "ws", "/spaces/public/websocket", *options) == rows[6]
    assert describe(app, "inspect", "GET", "/spaces/public/longpoll", *options) == rows[4]
    assert describe(app, "routes", "--info", "/messages/private?vsn=2", "--method", "post", *options) == rows[8]
    preflight = describe(app, "inspect", "options", "/messages/secret", *options)
    assert preflight == {**rows[7], "result": "preflight", "method": "OPTIONS"}
    for method in ("GET", "POST"):
        row = describe(app, "inspect", method, target, *options)
        assert row == {**rows[3], "result": "method_mismatch", "method": method}
        assert row["methods"] == ["WS"]
    text = eagle(app, "inspect", "ws", "/messages/secret?token=do-not-log", "--table", *options)
    assert "method_mismatch" in text and "GET, POST" in text
    assert "secret" not in text and "do-not-log" not in text
    miss = describe(app, "inspect", "GET", "/private?token=do-not-log", *options)
    assert miss["result"] == "unmatched" and not miss["pattern"] and not miss["mount"]
    assert "private" not in json.dumps(miss) and "do-not-log" not in json.dumps(miss)
    assert describe(app, "inspect", "GET", "/health", *options)["result"] == "unmatched"
    # The transport view never augments or substitutes the HTTP route table.
    assert describe(app, "inspect", "GET", "/socket/longpoll", "--app", binary)["status"] == 404
    assert describe(app, "inspect", "GET", "/health", "--app", binary)["status"] == 200
    assert [row["pattern"] for row in describe(app, "routes", "--app", binary)] == ["/", "/health"]
    eagle(app, "inspect", "WS", "/socket/websocket", "--app", binary, code=2)
    eagle(app, "routes", "--check", *options, code=2)
    eagle(app, "inspect", "POST", "/messages/secret", "--locations", *options, code=2)


def exercise(app, binary, *, mounts=False):
    if mounts:
        inspect_mounts(app, binary)
    assert describe(app, "config", "--app", binary)["response_ms"] == 15_000
    assert describe(app, "config", "--app", binary, BLOOD_RESPONSE_MS="34000")["response_ms"] == 34_000
    inventory = describe(app, "channels", "--app", binary)
    assert [topic["topic"] for topic in inventory] == ["room:*", "feed:*"]
    assert all(topic["worker_events"] == ["message"] for topic in inventory)
    for topic in inventory:
        assert topic["workers"] == 2 and topic["max_in_flight"] == 16
        assert topic["per_channel"] == 4 and topic["timeout_ms"] == 3000
        assert topic["result_bytes"] > 0 and topic["result_events"] > 0
    with listener(app, binary) as port:
        if mounts:
            # One edited, polling-only declaration is live on the same listener.
            uri = "/messages/reader"
            assert request(port, "OPTIONS", uri)[0] == 204
            status, _, body = request(port, "GET", uri + "?name=reader&token=null")
            assert status == 200 and json.loads(body)["status"] == 410
            assert request(port, "PUT", uri)[0] == 405
        with Client(port, "reader") as first, Client(port, "other") as second:
            join(first)
            join(second, topic="room:other")
            first.send(["2", "2", "feed:updates", "phx_join", {}])
            assert_reply(first.receive(), "2")
            for key in ("slow", "two", "three", "four", "overflow"):
                first.send(["1", key, TOPIC, "message", {"body": key}])
            first.send([None, "beat", "phoenix", "heartbeat", {}])
            denied = first.receive()
            assert_reply(denied, "overflow", "error")
            assert denied[4]["response"] == {"reason": "busy"}
            assert_reply(first.receive(), "beat")
            assert request(port, "GET", "/health")[0] == 200
            # Another membership on the same socket must finish before
            # the blocked room. Wire order proves progress without a timer.
            first.send(["2", "parallel", "feed:updates", "message", {"body": "alert"}])
            assert_reply(first.receive(), "parallel")
            assert first.receive()[4] == {"author": "reader", "body": "alert"}
            second.send(["1", "free", "room:other", "message", {"body": "fast"}])
            assert_reply(second.receive(), "free")
            assert second.receive()[4] == {"body": "fast", "author": "other"}
            for key in ("slow", "two", "three", "four"):
                assert_reply(first.receive(), key)
                assert first.receive()[4] == {"body": key, "author": "reader"}

        status, token, _ = poll(port, "name=reader&token=null")
        assert status == 410 and token
        session = "token=" + token
        topic = "feed:updates"
        assert poll(port, session, ["1", "1", topic, "phx_join", {}])[0] == 200
        assert_reply(poll(port, session)[2][0], "1")
        assert poll(port, session, ["1", "2", topic, "message", {"body": "update"}])[0] == 200
        frames = poll(port, session)[2]
        assert_reply(frames[0], "2")
        assert frames[1][3:] == ["message", {"author": "reader", "body": "update"}]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp), mounts=True)
        binary = app / "server"
        command(app, "blood", "build", "courier.main", "--dev", "-o", binary, "--all-errors")
        exercise(app, binary, mounts=True)
        eagle(app, "test")
        print("Generated transport inspection, channel worker isolation, overload, order and polling passed")
