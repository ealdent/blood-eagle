"""Transport-level admission and authToken compatibility with disposable values."""

import base64
import json
import secrets
import struct
import sys

sys.dont_write_bytecode = True
from listener import Client, TOPIC, assert_reply, encode, frame, http_request, join, listener, poll


def authenticated(binary):
    token = secrets.token_urlsafe(32)
    with listener(binary, BLOOD_SOCKET_TOKEN=token) as (port, _):
        with Client(port, "guest", status=403):
            pass
        assert poll(port, "name=guest")[0] == 403
        credential = "base64url.bearer.phx." + base64.b64encode(token.encode()).decode().rstrip("=")
        with Client(port, "reader", protocols="phoenix, " + credential) as reader:
            assert set(join(reader)) == {"reader"}
            with Client(port, "guest", protocols=f"phoenix, {credential}, {credential}", status=400):
                pass
            oversized = "base64url.bearer.phx." + base64.b64encode(b"x" * 4097).decode().rstrip("=")
            with Client(port, "guest", protocols="phoenix, " + oversized, status=400):
                pass
            path = "/socket/longpoll?vsn=2.0.0&name=writer"
            status, data, _ = http_request(port, path, headers={"X-Phoenix-AuthToken": token})
            opened = json.loads(data)
            assert status == 200 and opened["status"] == 410
            headers = {"X-Phoenix-LongPoll-Token": opened["token"], "Content-Type": "application/json"}
            _, raw, _ = http_request(port, path, "POST", encode(["1", "1", TOPIC, "phx_join", {}]), headers)
            assert json.loads(raw)["status"] == 200
            _, raw, _ = http_request(port, path, headers=headers)
            messages = [json.loads(item) for item in json.loads(raw)["messages"]]
            assert_reply(messages[0], "1")
            assert set(messages[1][4]) == {"reader", "writer"}
            assert set(reader.receive()[4]["joins"]) == {"writer"}
            assert http_request(port, path + "&token=conflict", headers=headers)[0] == 400
            assert http_request(port, path + "&vsn=2.0.0", headers=headers)[0] == 400
            other_host = dict(headers, Host="localhost:" + str(port))
            _, raw, _ = http_request(port, path, headers=other_host)
            assert json.loads(raw)["status"] == 403


def origin_policy(binary):
    trusted = "https://books.invalid"
    parent = "https://editors.invalid:8443"
    guest = "https://one.two.editors.invalid:8443"
    path = "/socket/longpoll?vsn=2.0.0&name=reader"
    with listener(binary, BLOOD_SOCKET_ORIGIN=trusted, BLOOD_SOCKET_SUBDOMAINS=parent) as (port, _):
        for rejected in (f"http://127.0.0.1:{port}", "https://x.books.invalid", "http://one.editors.invalid:8443",
                         "https://one.editors.invalid", "https://noteditors.invalid:8443"):
            with Client(port, "reader", origin=rejected, status=403):
                pass
            for method in ("GET", "OPTIONS"):
                assert http_request(port, path, method, headers={"Origin": rejected})[0] == 403
        assert http_request(port, path)[0] == 403
        for accepted in (trusted, parent, guest):
            with Client(port, "reader", origin=accepted) as client:
                assert set(join(client)) == {"reader"}
            status, _, cors = http_request(port, path, "OPTIONS", headers={"Origin": accepted})
            assert status == 204 and cors["Access-Control-Allow-Origin"] == accepted
        status, data, cors = http_request(port, path, headers={"Origin": guest})
        opened = json.loads(data)
        assert status == 200 and cors["Access-Control-Allow-Origin"] == guest and opened["status"] == 410
        headers = {"X-Phoenix-LongPoll-Token": opened["token"], "Origin": guest}
        body = encode([None, "bound", "phoenix", "heartbeat", {}])
        for method in ("GET", "POST"):
            wrong = dict(headers, Origin=trusted)
            status, data, _ = http_request(port, path, method, body if method == "POST" else None, wrong)
            assert status == 200 and json.loads(data) == {"status": 403, "messages": [], "token": ""}
        assert json.loads(http_request(port, path, "POST", body, headers)[1])["status"] == 200
        message, = json.loads(http_request(port, path, headers=headers)[1])["messages"]
        assert_reply(json.loads(message), "bound")
    print("Explicit origin lists and subdomain rules protected upgrades, preflight and poll resumption.")


def named_origins(binary):
    public = "https://chat.invalid"
    private = "https://[2001:db8::cafe]:8443"
    reader = "/readers/reader/socket"
    with listener(binary, BLOOD_NAMED_SOCKETS="1", BLOOD_SOCKET_ORIGIN=public,
                  BLOOD_READER_ORIGIN=private) as (port, _):
        for mount, allowed, denied in [("/socket", public, private), (reader, private, public)]:
            ws = mount + "/websocket"
            path = mount + "/longpoll?name=reader"
            with Client(port, "reader", path=ws, origin=allowed) as client:
                assert set(join(client)) == {"reader"}
            with Client(port, "reader", path=ws, origin=denied, status=403):
                pass
            headers = {"Origin": allowed}
            status, _, cors = http_request(port, path, "OPTIONS", headers=headers)
            assert status == 204 and cors["Access-Control-Allow-Origin"] == allowed
            status, data, _ = http_request(port, path, headers=headers)
            opened = json.loads(data)
            assert status == 200 and opened["status"] == 410
            headers["X-Phoenix-LongPoll-Token"] = opened["token"]
            beat = encode([None, "bound", "phoenix", "heartbeat", {}])
            for wrong in ({"Origin": denied}, {}):
                wrong["X-Phoenix-LongPoll-Token"] = opened["token"]
                for method in ("OPTIONS", "GET", "POST"):
                    result = http_request(port, path, method, beat if method == "POST" else None, wrong)
                    assert result[0] == 403 and result[2]["Access-Control-Allow-Origin"] is None
            assert json.loads(http_request(port, path, "POST", beat, headers)[1])["status"] == 200
            [reply] = json.loads(http_request(port, path, headers=headers)[1])["messages"]
            assert_reply(json.loads(reply), "bound")
    print("Named WebSocket and long-poll origin rules stayed separate from listener defaults.")


def frame_sizes(binary):
    beat = [None, "cap", "phoenix", "heartbeat", {}]
    packet = encode(beat)
    assert 32 < len(packet) <= 64
    with listener(binary, BLOOD_WS_FRAME_BYTES="32") as (port, _):
        # Per-frame limits do not reduce complete messages, control frames,
        # outgoing replies or long-poll delivery.
        with Client(port, "reader") as ws:
            ws.sock.sendall(frame(packet[:32], fin=False) + frame(b"p" * 125, 9) + frame(packet[32:], 0))
            assert ws.receive(10) == b"p" * 125
            assert_reply(ws.receive(), "cap")
        token = "token=" + poll(port, "name=reader")[1]
        assert poll(port, token, beat)[0] == 200
        assert_reply(poll(port, token)[2][0], "cap")
        # The length header alone suffices to reject an oversized first
        # frame, a standalone binary frame or a continuation.
        for oversized in (frame(packet)[:2], frame(b"x" * 126, 2)[:4],
                          frame(b"[", fin=False) + frame(b"x" * 33, 0)[:2]):
            with Client(port, "reader") as ws:
                ws.sock.sendall(oversized)
                assert struct.unpack(">H", ws.receive(8))[0] == 1009


def protection(binary):
    frame_sizes(binary)
    authenticated(binary)
    origin_policy(binary)
    named_origins(binary)
    with listener(binary, BLOOD_FRAGMENTS="2", BLOOD_FRAGMENT_MS="350", BLOOD_POLL_SESSIONS="1",
                  BLOOD_POLL_BATCH="2") as (port, _):
        status, token, _ = poll(port, "name=first")
        assert status == 410 and poll(port, "name=second")[0] == 500
        session = "token=" + token
        beat = [None, "1", "phoenix", "heartbeat", {}]
        assert poll(port, session, beat, beat, beat)[0] == 400
        assert poll(port, session, beat, ["bad"])[0] == 400
        assert poll(port, session, beat, b"bad")[0] == 400
        oversized = [None, "2", "phoenix", "heartbeat", {"body": "x" * 65536}]
        assert poll(port, session, beat, oversized)[0] == 413
        assert poll(port, session, beat, b"x" * 65537)[0] == 413
        path = "/socket/longpoll?vsn=2.0.0&" + session
        headers = {"Content-Type": "application/x-ndjson; charset=utf-8"}
        malformed = b'[null,"2","phoenix","heartbeat",{"title":"\xff"}]'
        for line in (malformed, b"", b"!invalid-base64"):
            body = encode(beat) + b"\n" + line + b"\n"
            _, raw, _ = http_request(port, path, "POST", body, headers)
            assert json.loads(raw)["status"] == 400
        # No preceding valid line from any failed batch may have run.
        assert poll(port, session, beat)[0] == 200
        replies = poll(port, session)[2]
        assert len(replies) == 1
        assert_reply(replies[0], "1")
        body = b" \t" + encode(beat) + b"\r\n" + encode(beat) + b"\n"
        _, raw, _ = http_request(port, path, "POST", body, headers)
        assert json.loads(raw)["status"] == 200 and len(poll(port, session)[2]) == 2
        # The independent poll-session limit preserves WebSocket admission.
        with Client(port, "reader") as ws:
            assert set(join(ws)) == {"reader"}
            ws.sock.sendall(frame(b"[", fin=False) + frame(b"", 0, fin=False) + frame(b"]", 0))
            assert struct.unpack(">H", ws.receive(8))[0] == 1008
        with Client(port, "reader") as ws:
            ws.sock.sendall(frame(b"[", fin=False) + frame(b"pong", 9))
            assert ws.receive(10) == b"pong"
            assert struct.unpack(">H", ws.receive(8))[0] == 1008
    print("Passed Phoenix authToken, poll header and origin binding, batch and fragment limits.")


if __name__ == "__main__":
    protection(sys.argv[1])
