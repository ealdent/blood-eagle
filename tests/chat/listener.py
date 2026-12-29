"""Exercise a compiled chat server with only the Python standard library."""

import base64
from contextlib import contextmanager, ExitStack
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import http.client
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time


HOST = "127.0.0.1"
TOPIC = "room:books"


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def frame(data, opcode=1, *, fin=True):
    data = data if isinstance(data, bytes) else encode(data)
    mask = os.urandom(4)
    size = len(data)
    header = bytes([(128 if fin else 0) | opcode])
    if size < 126:
        header += bytes([128 | size])
    elif size <= 65535:
        header += struct.pack(">BH", 254, size)
    else:
        header += struct.pack(">BQ", 255, size)
    # Pre-masking hundreds of near-limit frames can dominate a timing run.
    # Apply the same repeating mask in bulk, including the final short word.
    key = (mask * ((size + 3) // 4))[:size]
    masked = int.from_bytes(data, "little") ^ int.from_bytes(key, "little")
    return header + mask + masked.to_bytes(size, "little")


def http_request(port, target, method="GET", body=None, headers=None):
    conn = http.client.HTTPConnection(HOST, port, timeout=5)
    try:
        conn.request(method, target, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, response.read(), response.headers
    finally:
        conn.close()


@contextmanager
def listener(binary, *, capture_output=False, arguments=(), **changes):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), **changes)
    output = subprocess.PIPE if capture_output else None
    with subprocess.Popen([str(Path(binary).resolve()), *arguments], env=env, stdout=output) as process:
        try:
            until = time.monotonic() + 5
            while process.poll() is None and time.monotonic() < until:
                try:
                    assert http_request(port, "/health")[:2] == (200, b"ok")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.01)
            else:
                raise RuntimeError("chat listener did not start")
            yield port, process
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                assert process.wait(timeout=5) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                raise


class Client:
    def __init__(self, port, name, *, prefix=b"", origin=None, status=101, protocols="phoenix", tls=None,
                 version="2.0.0", extensions=None, path="/socket/websocket", extra_headers=(),
                 expected_protocol="phoenix"):
        self.sock = socket.create_connection((HOST, port), timeout=5)
        host, scheme = HOST, "http"
        if tls is not None:
            host, scheme = "localhost", "https"
            self.sock = tls.wrap_socket(self.sock, server_hostname=host, suppress_ragged_eofs=False)
        self.incoming = self.sock.makefile("rb")
        origin = origin or f"{scheme}://{host}:{port}"
        selector = f"vsn={version}&" if version is not None else ""
        offer = "" if extensions is None else f"Sec-WebSocket-Extensions: {extensions}\r\n"
        protocol = "" if protocols is None else f"Sec-WebSocket-Protocol: {protocols}\r\n"
        fields = "".join(f"{key}: {value}\r\n" for key, value in extra_headers)
        identity = "" if name is None else f"name={name}"
        data = (f"GET {path}?{selector}{identity} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\nOrigin: {origin}\r\n"
                "Upgrade: websocket\r\nConnection: keep-alive, Upgrade\r\n"
                f"Sec-WebSocket-Version: 13\r\n{protocol}{fields}"
                f"{offer}Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
        self.sock.sendall(data.encode() + prefix)
        reply = self.incoming.readline()
        assert reply.startswith(f"HTTP/1.1 {status} ".encode()), reply
        headers = http.client.parse_headers(self.incoming)
        self.extensions = headers.get("Sec-WebSocket-Extensions")
        self.protocol = headers.get("Sec-WebSocket-Protocol")
        if status == 101:
            assert headers["Sec-WebSocket-Accept"] == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
            assert self.protocol == expected_protocol
        else:
            assert self.protocol is None

    def send(self, message, opcode=1):
        self.sock.sendall(frame(message, opcode))

    def receive(self, expected=1):
        two = self.incoming.read(2)
        assert len(two) == 2, "connection closed before frame"
        opcode, length = two
        if opcode == 0x88 and expected != 8 and 2 <= length <= 125:
            # Report the close code without logging any application-supplied reason.
            payload = self.incoming.read(length)
            assert len(payload) == length, "truncated WebSocket close frame"
            code = int.from_bytes(payload[:2], "big")
            raise AssertionError(f"unexpected WebSocket close {code} while awaiting opcode {expected}")
        assert opcode == 128 + expected and length < 128, (opcode, length)
        if length == 126:
            length = struct.unpack(">H", self.incoming.read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self.incoming.read(8))[0]
        raw = self.incoming.read(length)
        assert len(raw) == length
        return json.loads(raw) if expected == 1 else raw

    def close(self):
        self.incoming.close()
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def assert_reply(data, ref, status="ok"):
    assert data[1] == ref and data[3] == "phx_reply" and data[4]["status"] == status, data


def join(client, ref="1", topic=TOPIC):
    client.send([ref, ref, topic, "phx_join", {}])
    assert_reply(client.receive(), ref)
    state = client.receive()
    assert state[:4] == [ref, None, topic, "presence_state"], state
    return state[4]


def websocket(port):
    with Client(port, "invalid!", status=403), Client(port, "reader", origin="https://elsewhere", status=403):
        pass
    assert http_request(port, "/socket/websocket")[0] == 400
    assert http_request(port, "/socket/longpoll?vsn=1.0.0")[0] == 400
    with Client(port, "old", version="1.0.0", status=400):
        pass
    assert http_request(port, "/unknown")[0] == 404
    heartbeat = [None, "0", "phoenix", "heartbeat", {}]
    with Client(port, "ada", prefix=frame(heartbeat)) as a:
        assert_reply(a.receive(), "0")
        assert set(join(a)) == {"ada"}
        with Client(port, "sam") as b:
            assert set(join(b)) == {"ada", "sam"}
            assert "sam" in a.receive()[4]["joins"]
            msg = ["1", "2", TOPIC, "message", {"body": "hello 🌱", "author": "imposter"}]
            raw = encode(msg)
            split = raw.index(b"\xf0") + 1
            a.sock.sendall(frame(raw[:split], fin=False) + frame(b"test", 9) + frame(raw[split:], 0))
            assert a.receive(10) == b"test"
            assert_reply(a.receive(), "2")
            expected = [None, None, TOPIC, "message", {"body": "hello 🌱", "author": "ada"}]
            assert a.receive() == b.receive() == expected
            a.send(["1", "3", TOPIC, "typing", {}])
            assert b.receive()[3:] == ["typing", {"author": "ada"}]
            a.send(["1", "4", TOPIC, "away", {}])
            assert_reply(a.receive(), "4")
            diff = a.receive()
            assert b.receive() == diff
            new = diff[4]["joins"]["ada"]["metas"][0]
            old = diff[4]["leaves"]["ada"]["metas"][0]
            assert new["status"] == "away" and new["phx_ref_prev"] == old["phx_ref"]
            a.send(["1", "44", TOPIC, "reading", {}])
            assert_reply(a.receive(), "44")
            diff = a.receive()
            assert b.receive() == diff
            patched = diff[4]["joins"]["ada"]["metas"][0]
            assert patched["phx_ref_prev"] == new["phx_ref"]
            assert patched["reading"] is True and patched["status"] == "away"
            binary = bytes([0, 1, 1, len(TOPIC), 4]) + b"15" + TOPIC.encode() + b"echo\x00\xff"
            a.send(binary, 2)
            assert a.receive(2) == bytes([1, 1, 1, len(TOPIC), 2]) + b"15" + TOPIC.encode() + b"ok\x00\xff"
        assert "sam" in a.receive()[4]["leaves"]
        with Client(port, "sam") as b:
            assert set(join(b, "8")) == {"ada", "sam"}
            assert "sam" in a.receive()[4]["joins"]
            b.send(["1", "9", TOPIC, "phx_leave", {}])
            b.send(["8", "10", TOPIC, "message", {"body": "still here"}])
            assert_reply(b.receive(), "10")
            assert a.receive() == b.receive()
            b.send(["8", "11", TOPIC, "phx_leave", {}])
            assert_reply(b.receive(), "11")
            assert b.receive()[3] == "phx_close"
            assert "sam" in a.receive()[4]["leaves"]
        assert set(join(a, "12", "room:other")) == {"ada"}
        a.send(["1", "13", TOPIC, "recover", {}])
        assert_reply(a.receive(), "13")
        assert a.receive() == ["1", "1", TOPIC, "phx_error", {"reason": "channel_crash"}]
        a.send(["12", "14", "room:other", "message", {"body": "still here"}])
        assert_reply(a.receive(), "14")
        assert a.receive()[2:4] == ["room:other", "message"]
        assert set(join(a, "15")) == {"ada"}
        a.send(["1", "16", TOPIC, "stop", {}])  # A stale close must not end the new generation.
        a.send(["15", "17", TOPIC, "stop", {}])
        assert_reply(a.receive(), "17")
        assert a.receive() == ["15", "15", TOPIC, "phx_close", {}]
        a.send(b"\x03\xe8", 8)
        assert a.receive(8) == b"\x03\xe8"


def poll(port, query, *messages, path="/socket/longpoll"):
    path += "?vsn=2.0.0&" + query
    if messages:
        body = b"\n".join(base64.b64encode(m) if isinstance(m, bytes) else encode(m) for m in messages)
        status, data, headers = http_request(port, path, "POST", body, {"Content-Type": "application/x-ndjson"})
    else:
        status, data, headers = http_request(port, path)
    assert status == 200 and headers["Cache-Control"] == "no-store", (status, data)
    reply = json.loads(data)
    payloads = [json.loads(m) if isinstance(m, str) else base64.b64decode(m["binary"]) for m in reply["messages"]]
    return reply["status"], reply["token"], payloads


def longpoll(port):
    status, token, messages = poll(port, "name=lee&token=null")
    assert status == 410 and len(token) == 32 and not messages
    session = "token=" + token
    assert poll(port, session, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
    status, returned, messages = poll(port, session)
    assert status == 200 and returned == token and len(messages) == 2
    assert_reply(messages[0], "1")
    assert "lee" in messages[1][4]
    with Client(port, "jo") as ws:
        assert set(join(ws)) == {"lee", "jo"}
        assert "jo" in poll(port, session)[2][0][4]["joins"]
        with ThreadPoolExecutor(max_workers=1) as executor:
            waiting = executor.submit(poll, port, session)
            # A suspended poll shares the port with ordinary HTTP and sockets.
            assert http_request(port, "/health")[:2] == (200, b"ok")
            ws.send(["1", "2", TOPIC, "message", {"body": "poll"}])
            assert_reply(ws.receive(), "2")
            assert waiting.result(timeout=5)[2] == [ws.receive()]
        binary = bytes([0, 1, 1, len(TOPIC), 4]) + b"14" + TOPIC.encode() + b"echo\x00\xfe"
        assert poll(port, session, ["1", "3", TOPIC, "message", {"body": "batch"}], binary)[0] == 200
        messages = poll(port, session)[2]
        assert_reply(messages[0], "3")
        assert messages[1] == ws.receive()
        assert messages[2] == bytes([1, 1, 1, len(TOPIC), 2]) + b"14" + TOPIC.encode() + b"ok\x00\xfe"
        # Charge the Phoenix header as well as the binary body. A bad
        # final line must discard every previously decoded frame.
        header = bytes([0, 1, 1, len(TOPIC), 4]) + b"1b" + TOPIC.encode() + b"echo"
        data = (bytes(range(256)) * 256)[:65536 - len(header)]
        large = header + data
        assert poll(port, session, large, large + b"!")[0] == 413
        assert poll(port, session, large, header[:6])[0] == 400
        assert poll(port, session, large, [None, "h", "phoenix", "heartbeat", {}])[0] == 200
        echoed, beat = poll(port, session)[2]
        assert echoed == bytes([1, 1, 1, len(TOPIC), 2]) + b"1b" + TOPIC.encode() + b"ok" + data
        assert_reply(beat, "h")
        assert poll(port, session, ["1", "5", TOPIC, "phx_leave", {}])[0] == 200
        assert "lee" in ws.receive()[4]["leaves"]
        assert poll(port, session)[2][1][3] == "phx_close"
        assert poll(port, session) == (204, token, [])
    assert poll(port, "name=bad!")[0] == 403


def legacy(port):
    first = {"topic": TOPIC, "event": "phx_join", "ref": "1", "payload": {}}
    beat = {"topic": "phoenix", "event": "heartbeat", "ref": "2", "payload": {}}
    with Client(port, "earlier", version="1.0.0", prefix=frame(first)) as ws:
        reply = ws.receive()
        assert reply == {"topic": TOPIC, "event": "phx_reply", "ref": "1",
                         "payload": {"status": "ok", "response": {}}}
        assert set(ws.receive()["payload"]) == {"earlier"}
        with Client(port, "current", version=None) as modern:
            assert set(join(modern)) == {"earlier", "current"}
            assert "current" in ws.receive()["payload"]["joins"]
            ws.send(beat)
            assert ws.receive()["ref"] == "2"
            ws.send(["1", "3", TOPIC, "message", {"body": "wrong format"}])
            assert struct.unpack("!H", ws.receive(8)[:2])[0] == 1007
            assert "earlier" in modern.receive()[4]["leaves"]
    with Client(port, "old", version="1.0.0") as binary:
        binary.send(bytes([0, 1, 1, 1, 1]) + b"11re", 2)
        assert struct.unpack("!H", binary.receive(8)[:2])[0] == 1007

    path = "/socket/longpoll?name=prior&vsn=1.0.0"
    opened = json.loads(http_request(port, path)[1])
    assert opened["status"] == 410 and opened["token"]
    path += "&token=" + opened["token"]
    wrong = path.replace("1.0.0", "2.0.0")
    assert http_request(port, wrong)[0] == 400
    assert http_request(port, wrong, "POST", encode([None, "1", "phoenix", "heartbeat", {}]))[0] == 400
    invalid = encode(first) + b"\n" + encode([None, "3", "phoenix", "heartbeat", {}])
    headers = {"Content-Type": "application/x-ndjson"}
    assert json.loads(http_request(port, path, "POST", invalid, headers)[1])["status"] == 400
    good = encode(first) + b"\n" + encode(beat)
    assert json.loads(http_request(port, path, "POST", good, headers)[1])["status"] == 200
    assert http_request(port, wrong)[0] == 400
    returned = json.loads(http_request(port, path)[1])
    assert returned["status"] == 200
    assert [(m["event"], m["ref"]) for m in returned["messages"]] == [
        ("phx_reply", "1"), ("presence_state", None), ("phx_reply", "2"),
    ]


def idle_and_reuse(port):
    # Parked peers require no incoming activity to receive a broadcast. Reuse
    # descriptor numbers and deadline slots while one channel stays joined.
    with ExitStack() as stack:
        quiet = [stack.enter_context(Client(port, f"quiet{i}")) for i in range(32)]
        for i, client in enumerate(quiet):
            join(client, topic=f"room:quiet{i}")
        for i in range(64):
            with Client(port, "churn") as client:
                ref = str(i)
                client.send([None, ref, "phoenix", "heartbeat", {}])
                assert_reply(client.receive(), ref)
        with Client(port, "visitor") as other:
            assert set(join(other, topic="room:quiet0")) == {"quiet0", "visitor"}
            assert "visitor" in quiet[0].receive()[4]["joins"]
        assert "visitor" in quiet[0].receive()[4]["leaves"]
        # Exercise the fair per-turn frame budget and buffered continuation.
        burst = [frame([None, str(i), "phoenix", "heartbeat", {}]) for i in range(70)]
        quiet[-1].sock.sendall(b"".join(burst))
        for i in range(len(burst)):
            assert_reply(quiet[-1].receive(), str(i))


def queued_output(port):
    with Client(port, "writer") as sender, Client(port, "paused") as paused:
        join(sender)
        join(paused)
        assert sender.receive()[3] == "presence_diff"
        # Exceed a single write buffer. A binary reply larger than that
        # buffer must remain between its surrounding JSON messages.
        parts = []
        payload = b"b" * 19000
        for i in range(24):
            if i == 12:
                binary = bytes([0, 1, 1, len(TOPIC), 4]) + b"1b" + TOPIC.encode() + b"echo" + payload
                parts.append(frame(binary, 2))
            parts.append(frame(["1", str(i), TOPIC, "message", {"body": f"{i} " + "x" * 1500}]))
        sender.sock.sendall(b"".join(parts))
        for i in range(24):
            if i == 12:
                reply = bytes([1, 1, 1, len(TOPIC), 2]) + b"1b" + TOPIC.encode() + b"ok" + payload
                assert sender.receive(2) == reply
            assert_reply(sender.receive(), str(i))
            assert sender.receive()[4]["body"] == f"{i} " + "x" * 1500
        # The paused receiver never gated dispatch or the sender's replies.
        for i in range(24):
            assert paused.receive()[4]["body"] == f"{i} " + "x" * 1500


def limits_and_shutdown(port, process):
    for wire, expected in [
        (b"\x81\x02[]", 1002),
        (frame(b"not json"), 1007),
        (frame(b"x" * 65537), 1009),
    ]:
        with Client(port, "anon") as client:
            client.sock.sendall(wire)
            assert struct.unpack(">H", client.receive(8))[0] == expected
    with Client(port, "ready") as client:
        assert set(join(client, topic="room:shutdown")) == {"ready"}
        process.terminate()
        assert struct.unpack(">H", client.receive(8))[0] == 1001
        assert process.wait(timeout=5) == 0


def bounded_http(binary):
    with listener(binary, BLOOD_THREADS="4", BLOOD_DELAY_MS="1800", BLOOD_MAX_IN_FLIGHT="2") as (port, _):
        with Client(port, "reader") as client, ThreadPoolExecutor(max_workers=3) as pool:
            first = pool.submit(http_request, port, "/rooms/books")
            # Synchronize on a running lookup instead of guessing a sleep.
            until = time.monotonic() + 4
            while time.monotonic() < until:
                status, body, headers = http_request(port, "/health")
                assert status == 200 and body == b"ok"
                if headers["X-Room-Lookups"] == "1":
                    break
            else:
                raise AssertionError("failed to overlap fast and slow HTTP")
            # Race two identical slow requests for the remaining admission
            # slot. A health probe here could itself occupy the second slot.
            pending = [pool.submit(http_request, port, "/rooms/new") for _ in range(2)]
            done, running = wait(pending, timeout=4, return_when=FIRST_COMPLETED)
            assert len(done) == len(running) == 1, "HTTP admission budget was not enforced"
            status, _, headers = done.pop().result()
            assert status == 503 and headers["Retry-After"] == "1"
            second = running.pop()
            # Neither transport consumes the exhausted HTTP worker budget.
            assert set(join(client)) == {"reader"}
            status, token, _ = poll(port, "name=visitor")
            assert status == 410
            assert poll(port, "token=" + token, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
            assert "visitor" in client.receive()[4]["joins"]
            assert not first.done() and not second.done(), "socket work waited for the HTTP pool"
            for result, room in [(first.result(), "books"), (second.result(), "new")]:
                assert result[0] == 200 and json.loads(result[1])["topic"] == f"room:{room}"
            status, data, headers = http_request(port, "/health", method="HEAD")
            assert status == 200 and data == b"" and headers["Content-Length"] == "2"

    with listener(binary, BLOOD_DELAY_MS="500", BLOOD_MAX_IN_FLIGHT="1", BLOOD_RESPONSE_MS="150") as (port, _):
        assert http_request(port, "/rooms/late")[0] == 504
        assert http_request(port, "/health")[0] == 503
        until = time.monotonic() + 3
        while time.monotonic() < until:
            status, body, _ = http_request(port, "/health")
            if status == 200:
                assert body == b"ok", "stale worker result reached a reused descriptor"
                break
            assert status == 503
            time.sleep(0.01)
        else:
            raise AssertionError("worker capacity was not released")


if __name__ == "__main__":
    binary = sys.argv[1] if len(sys.argv) > 1 else "build/chat"
    sys.dont_write_bytecode = True
    from retention import verify as verify_retention
    with listener(binary) as (port, process):
        websocket(port)
        verify_retention(port)
        longpoll(port)
        idle_and_reuse(port)
        queued_output(port)
        limits_and_shutdown(port, process)
    with listener(binary, BLOOD_LEGACY_JSON="1") as (port, process):
        legacy(port)
    bounded_http(binary)
    from controls import verify as verify_controls
    from drain import verify as verify_drain
    from poll_pages import verify as verify_pages
    from poll_sessions import receive_idle, verify as verify_sessions
    from persistent import verify
    from guards import protection
    from values import verify as verify_values
    from mounts import verify as verify_mounts
    from metadata import verify as verify_metadata
    verify(binary)
    protection(binary)
    verify_values(binary)
    verify_mounts(binary)
    verify_metadata(binary)
    verify_controls(binary)
    verify_drain(binary)
    verify_pages(binary)
    verify_sessions(binary)
    receive_idle(binary)
    print("Passed WebSocket, long-poll, presence, reconnect, HTTP isolation, overload, deadlines and shutdown.")
