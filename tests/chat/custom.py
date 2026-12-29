"""Opt-in application serializers with real Phoenix and direct wire checks."""

import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True

from listener import Client, encode, http_request, listener

BINARY = sys.argv[1] if len(sys.argv) > 1 else "build/chat"
CUSTOM = "/socket/longpoll?vsn=3.0.0&name=reader"
BEAT = {"j": None, "r": "1", "t": "phoenix", "e": "heartbeat", "p": {}}
LEGACY_BEAT = {"topic": "phoenix", "event": "heartbeat", "ref": "v1", "payload": {}}


def request(port, path, *frames):
    body = b"\n".join(x if isinstance(x, bytes) else encode(x) for x in frames)
    status, data, _ = http_request(
        port, path, "POST" if frames else "GET", body if frames else None,
        {"Content-Type": "application/x-ndjson"} if frames else {},
    )
    assert status == 200, (status, data)
    return json.loads(data)


def session(port):
    reply = request(port, CUSTOM)
    assert reply["status"] == 410 and reply["token"]
    return CUSTOM + "&token=" + reply["token"]


def expect_reply(reply, reference):
    assert reply == dict(BEAT, r=reference, e="phx_reply", s="ok"), reply


with listener(BINARY) as (port, _):
    assert http_request(port, CUSTOM)[0] == 400
    with Client(port, "no", version="3.0.0", status=400):
        pass

with listener(BINARY, BLOOD_CHAT_CODEC="2", BLOOD_LEGACY_JSON="1", BLOOD_NAMED_SOCKETS="1",
              BLOOD_POLL_SHARED_BYTES="65536", BLOOD_POLL_REPLY_PACKETS="1") as (port, _):
    assert http_request(port, "/readers/reader" + CUSTOM)[0] == 400
    with Client(port, "reader", version="3.0.0", path="/readers/reader/socket/websocket", status=400):
        pass
    with Client(port, "reader", version="3.0.1", status=400):
        pass
    with Client(port, "reader", version="3.0.0") as ws:
        ws.send(BEAT)
        expect_reply(ws.receive(), "1")
    poll = session(port)
    for older in ["1.0.0", "2.0.0"]:
        assert http_request(port, poll.replace("3.0.0", older))[0] == 400
    for bad in [b"{}", b"!", b"[]", b"null", b"\xff", dict(BEAT, extra="x"),
                dict(BEAT, t=""), dict(BEAT, p=[]), dict(BEAT, p="???"),
                encode(BEAT)[:-1] + b',"\\u0074":"other"}']:
        assert request(port, poll, BEAT, bad)["status"] == 400, bad
    assert request(port, poll)["status"] == 204
    assert request(port, poll, BEAT, dict(BEAT, r="2"))["status"] == 200
    for ref in ["1", "2"]:
        page = request(port, poll)
        assert page["status"] == 200 and len(page["messages"]) == 1
        expect_reply(json.loads(page["messages"][0]), ref)
    subprocess.run(
        ["node", str(Path(__file__).with_name("custom.mjs")), "--shared", "--recovery"],
        env=dict(os.environ, BLOOD_PORT=str(port)), timeout=40, check=True,
    )

# Example settings must not silently disable requested pressure limits.
for key in ("BLOOD_POLL_PENDING_BYTES", "BLOOD_POLL_PENDING_JSON_VALUES"):
    env = dict(os.environ)
    env.pop("BLOOD_POLL_DISPATCH", None)
    env[key] = "1024"
    assert subprocess.run([str(Path(BINARY).resolve())], env=env, timeout=5).returncode == 2
    env["BLOOD_POLL_DISPATCH"] = "1"
    env[key] = "invalid"
    assert subprocess.run([str(Path(BINARY).resolve())], env=env, timeout=5).returncode == 2

# Two 11-value envelopes just fit. The first rejected batch is smaller
# but denser. The second exceeds the byte limit by one byte.
left, right = dict(BEAT, r="first-reference"), dict(BEAT, r="second-reference")
wire_limit = len(encode(left)) + 1 + len(encode(right))
with listener(BINARY, BLOOD_CHAT_CODEC="1", BLOOD_POLL_DISPATCH="1",
              BLOOD_POLL_PENDING_BYTES=str(wire_limit), BLOOD_POLL_PENDING_JSON_VALUES="22") as (port, _):
    poll = session(port)
    dense = dict(BEAT, p={"more": 1})
    assert len(encode(BEAT)) + 1 + len(encode(dense)) < wire_limit
    assert request(port, poll, BEAT, dense)["status"] == 500
    assert request(port, poll, left, dict(right, r=right["r"] + "x"))["status"] == 500
    assert request(port, poll, left, right)["status"] == 200
    page = request(port, poll)
    assert page["status"] == 200 and len(page["messages"]) == 2
    for packet, expected in zip(page["messages"], (left, right)):
        expect_reply(json.loads(packet), expected["r"])

with listener(BINARY, BLOOD_CHAT_CODEC="1", BLOOD_JSON_VALUES="11", BLOOD_POLL_JSON_VALUES="21") as (port, _):
    poll = session(port)
    assert request(port, poll, BEAT, BEAT)["status"] == 413
    assert request(port, poll, dict(BEAT, p={"extra": 1}))["status"] == 413
    assert request(port, poll, BEAT)["status"] == 200
    page = request(port, poll)
    assert page["status"] == 200 and len(page["messages"]) == 1
    expect_reply(json.loads(page["messages"][0]), "1")

with listener(BINARY, BLOOD_CHAT_CODEC="1", BLOOD_LEGACY_JSON="1", BLOOD_NAMED_SOCKETS="1",
              BLOOD_CODEC_REQUIREMENT="~3.0.0", BLOOD_V1_REQUIREMENT="~1.0.0",
              BLOOD_V2_REQUIREMENT=">=2.0.0, <2.2.0") as (port, _):
    for version in ("1.1.0", "2.2.0", "2.1.8-beta.1", "3.1.0", "3.0.01", "2.1.0&vsn=2.0.0",
                    "2.1.8%2B" + "x" * 59):
        with Client(port, "reader", version=version, status=400):
            pass
        assert http_request(port, CUSTOM.replace("3.0.0", version))[0] == 400
    mount = "/readers/reader/socket/websocket"
    for version in ("1.0.8", "3.0.7"):
        with Client(port, None, path=mount, version=version, status=400):
            pass
        assert http_request(port, "/readers/reader" + CUSTOM.replace("3.0.0", version))[0] == 400
    with Client(port, None, path=mount, version="2.1.8%2Bbuild") as ws:
        ws.send([None, "ok", "phoenix", "heartbeat", {}])
        assert ws.receive()[1] == "ok"
    with Client(port, "earlier", version="1.0.9") as ws:
        ws.send(LEGACY_BEAT)
        assert ws.receive()["ref"] == "v1"
    for version, body in (("1.0.7", LEGACY_BEAT), ("3.0.8", BEAT)):
        path = CUSTOM.replace("3.0.0", version)
        opened = request(port, path)
        assert opened["status"] == 410
        path += "&token=" + opened["token"]
        assert http_request(port, path.replace(version, "2.1.7"))[0] == 400
        assert request(port, path, body)["status"] == 200
        # The session binds to the selected serializer. Two versions of
        # the same wire format can read a single token.
        page = request(port, path.replace(version, version[0] + ".0.10"))
        assert page["status"] == 200 and len(page["messages"]) == 1
        if version.startswith("1."):
            assert page["messages"][0]["ref"] == "v1"
        else:
            expect_reply(json.loads(page["messages"][0]), "1")
    subprocess.run(
        ["node", str(Path(__file__).with_name("custom.mjs")), "--versions"],
        env=dict(os.environ, BLOOD_PORT=str(port)), timeout=40, check=True,
    )

with listener(BINARY, BLOOD_CHAT_CODEC="1", BLOOD_LEGACY_JSON="1", BLOOD_NAMED_SOCKETS="1",
              BLOOD_CODEC_REQUIREMENT="phoenix:~> 3.0.0 or 3.7.2",
              BLOOD_V1_REQUIREMENT="phoenix:~> 1.0.0",
              BLOOD_V2_REQUIREMENT="phoenix:~> 2.0 and < 2.2.0 or ~> 3.0.0") as (port, _):
    for version in ("1.1.0-0", "2.2.0", "2.5.0", "3.1.0-0", "3.7.3", "3.7.2-rc", "3.0.1-rc.01"):
        with Client(port, "denied", version=version, status=400):
            pass
        assert http_request(port, CUSTOM.replace("3.0.0", version))[0] == 400
    # Elixir comparisons admit later prereleases and ignore build metadata.
    for version in ("2.1.8-rc.1", "2.2.0-rc.1"):
        with Client(port, "reader", version=version) as ws:
            ws.send([None, "next", "phoenix", "heartbeat", {}])
            assert ws.receive()[1] == "next"
    with Client(port, "reader", version="1.0.8") as ws:
        ws.send(LEGACY_BEAT)
        assert ws.receive()["ref"] == "v1"
    for version in ("3.0.9-dev", "3.7.2%2Bbuild"):
        path = CUSTOM.replace("3.0.0", version)
        opened = request(port, path)
        assert opened["status"] == 410
        poll = path + "&token=" + opened["token"]
        assert request(port, poll, BEAT)["status"] == 200
        page = request(port, poll)
        assert page["status"] == 200 and len(page["messages"]) == 1
        expect_reply(json.loads(page["messages"][0]), "1")
    # The custom match wins even though a later rule also admits V2.
    with Client(port, None, path="/readers/reader/socket/websocket", version="3.0.1", status=400):
        pass
    assert http_request(port, "/readers/reader" + CUSTOM.replace("3.0.0", "3.0.1"))[0] == 400
    subprocess.run(
        ["node", str(Path(__file__).with_name("custom.mjs")), "--versions"],
        env=dict(os.environ, BLOOD_PORT=str(port)), timeout=40, check=True,
    )

print("Custom version admission, Cargo and Phoenix requirements, batch limits, wire and poll checks passed")
