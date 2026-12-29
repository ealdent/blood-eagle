"""HTTP/1.1 and Phoenix transports sharing one persistent listener."""

import http.client
import json
import select
import socket
import sys
import time

sys.dont_write_bytecode = True
from listener import Client, HOST, assert_reply, encode, frame, http_request, join, listener, poll


GET = b"GET /health HTTP/1.1\r\nHost: local\r\n\r\n"
POST = b"POST /echo HTTP/1.1\r\nHost: local\r\n"
CLOSE = b"GET /health HTTP/1.1\r\nHost: local\r\nConnection: close\r\n\r\n"
CHUNKED = POST + b"Transfer-Encoding: chunked\r\n\r\n"


def reply(stream, status, *, head=False):
    raw = stream.readline()
    assert raw.startswith(f"HTTP/1.1 {status} ".encode()), raw
    headers = http.client.parse_headers(stream)
    n = 0 if head else int(headers.get("Content-Length", "0"))
    body = stream.read(n)
    assert len(body) == n
    return body, headers


def connect(port):
    return socket.create_connection((HOST, port), timeout=6)


def persistent(port):
    with connect(port) as sock, sock.makefile("rb") as rx:
        # Read past the first transport read's worth of requests. One
        # response must drain before dispatching the next request on this link.
        sock.sendall(GET * 180 + GET.replace(b"GET", b"HEAD") + CLOSE + GET)
        for _ in range(180):
            assert reply(rx, 200)[0] == b"ok"
        assert reply(rx, 200, head=True)[1]["Content-Length"] == "2"
        data, headers = reply(rx, 200)
        assert data == b"ok" and headers["Connection"] == "close"
        assert rx.read(1) == b""

    with connect(port) as sock, sock.makefile("rb") as rx:
        sock.sendall(POST + b"Content-Length: 3\r\nExpect: 100-continue\r\n\r\n")
        reply(rx, 100)
        sock.sendall(b"\x00\xff1" + CHUNKED + b"3;ext=x\r\nabc\r\n2\r\nde\r\n0\r\nX-Test: ok\r\n\r\n" + GET)
        assert reply(rx, 200)[0] == b"\x00\xff1"
        data, headers = reply(rx, 200)
        assert data == b"abcde" and headers["X-Trailer-Bytes"] == "12", (data, headers)
        assert reply(rx, 200)[0] == b"ok"
        sock.sendall(GET)
        sock.shutdown(socket.SHUT_WR)
        assert reply(rx, 200)[0] == b"ok"
        assert rx.read(1) == b""

    for invalid, expected in (
        (POST + b"Content-Length: 262145\r\nExpect: 100-continue\r\n\r\n", 413),
        (CHUNKED + b"40001\r\n", 413),
        (CHUNKED + b"not-a-size\r\n", 400),
        (POST + b"Expect: unsupported\r\nContent-Length: 7\r\n\r\n", 417),
        (POST + b"X-Long: " + b"a" * 8200 + b"\r\n\r\n", 431),
    ):
        with connect(port) as sock, sock.makefile("rb") as rx:
            sock.sendall(invalid)
            assert reply(rx, expected)[1]["Connection"] == "close"
            assert rx.read(1) == b""


def switch_protocols(port):
    start = b"GET /socket/longpoll?vsn=2.0.0&name=user HTTP/1.1\r\nHost: local\r\n\r\n"
    with connect(port) as sock, sock.makefile("rb") as rx:
        sock.sendall(GET + start)
        assert reply(rx, 200)[0] == b"ok"
        opened = json.loads(reply(rx, 200)[0])
        token = opened["token"]
        query = start.replace(b"name=user", b"token=" + token.encode())
        sock.sendall(query + GET + CLOSE)
        empty = json.loads(reply(rx, 200)[0])
        assert empty == {"token": token, "status": 204, "messages": []}
        assert reply(rx, 200)[0] == reply(rx, 200)[0] == b"ok"
        assert rx.read(1) == b""

    with connect(port) as sock, sock.makefile("rb") as rx:
        upgrade = (b"GET /socket/websocket?vsn=2.0.0&name=user HTTP/1.1\r\nHost: local\r\n"
                   b"Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
                   b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
        sock.sendall(GET + upgrade + frame([None, "1", "phoenix", "heartbeat", {}]))
        assert reply(rx, 200)[0] == b"ok"
        reply(rx, 101)
        kind, size = rx.read(2)
        assert kind == 129 and size < 126
        assert_reply(json.loads(rx.read(size)), "1")


def paced_poll(binary):
    with listener(binary, BLOOD_POLL_DISPATCH="8") as (port, _):
        status, token, _ = poll(port, "name=burst")
        assert status == 410 and token
        route = f"/socket/longpoll?vsn=2.0.0&token={token} HTTP/1.1\r\nHost: {HOST}:{port}\r\n"
        get = ("GET " + route + "\r\n").encode()

        def post(body):
            return ("POST " + route + "Content-Type: application/x-ndjson\r\n" +
                    f"Content-Length: {len(body)}\r\n\r\n").encode() + body

        frames = [encode([None, str(i), "phoenix", "heartbeat", {}]) for i in range(101)]
        body = b"\n".join(frames[:100])
        with connect(port) as a, connect(port) as b, a.makefile("rb") as ra, b.makefile("rb") as rb:
            # The duplicate response proves exactly one GET is waiting.
            a.sendall(get)
            b.sendall(get)
            readable, _, _ = select.select([a, b], [], [], 3)
            assert len(readable) == 1
            writer, rx, other = (a, ra, rb) if readable[0] is a else (b, rb, ra)
            assert json.loads(reply(rx, 200)[0])["status"] == 500
            # Never dispatch a malformed prefix or a later pipelined
            # request ahead of the active POST's final acknowledgement.
            writer.sendall(post(body + b"\n[") + post(body) + post(frames[100]) + GET)
            for expected in (400, 200, 200):
                ack = json.loads(reply(rx, 200)[0])
                assert ack == dict(status=expected, token="", messages=[])
            assert reply(rx, 200)[0] == b"ok"
            first = json.loads(reply(other, 200)[0])
            assert first["status"] == 200 and first["token"] == token
            packets = [json.loads(raw) for raw in first["messages"]]
            assert 0 < len(packets) < 100
            status, key, rest = poll(port, "token=" + token)
            assert status == 200 and key == token and len(packets + rest) == 101
            for i, packet in enumerate(packets + rest):
                assert_reply(packet, str(i))
    print("Long-poll GET consumed an ordered prefix while pipelined POSTs finished in order.")


def deadlines(binary):
    with listener(binary, BLOOD_HTTP_REQUESTS="2", BLOOD_HTTP_KEEPALIVE_MS="300",
                  BLOOD_HTTP_BODY_MS="300") as (port, _):
        with connect(port) as sock, sock.makefile("rb") as rx:
            sock.sendall(GET * 3)
            assert reply(rx, 200)[0] == b"ok"
            assert reply(rx, 200)[1]["Connection"] == "close"
            assert rx.read(1) == b""
        with connect(port) as sock, sock.makefile("rb") as rx:
            sock.sendall(GET)
            assert reply(rx, 200)[0] == b"ok"
            assert rx.read(1) == b""
        with connect(port) as sock, sock.makefile("rb") as rx:
            sock.sendall(POST + b"Content-Length: 20\r\n\r\npart")
            assert reply(rx, 408)[1]["Connection"] == "close"

    with listener(binary, BLOOD_DELAY_MS="1000", BLOOD_THREADS="4") as (port, _):
        with connect(port) as sock, sock.makefile("rb") as rx:
            sock.sendall(GET.replace(b"/health", b"/rooms/books"))
            until = time.monotonic() + 4
            while time.monotonic() < until:
                if http_request(port, "/health")[2]["X-Room-Lookups"] == "1":
                    break
            else:
                raise AssertionError("could not overlap requests")
            sock.sendall(GET)
            with Client(port, "sibling") as other:
                assert set(join(other)) == {"sibling"}
                assert http_request(port, "/health")[2]["X-Room-Lookups"] == "1"
            assert json.loads(reply(rx, 200)[0])["topic"] == "room:books"
            assert reply(rx, 200)[0] == b"ok"


def verify(binary):
    with listener(binary) as (port, _):
        persistent(port)
        switch_protocols(port)
    paced_poll(binary)
    deadlines(binary)
    print("Passed keep-alive, pipeline ordering, fixed and chunked bodies, continue, upgrades and deadlines.")


if __name__ == "__main__":
    verify(sys.argv[1])
