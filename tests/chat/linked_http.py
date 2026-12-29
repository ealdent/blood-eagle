"""Linked requests and Phoenix transports sharing one HTTP/1.1 listener."""

from contextlib import closing, ExitStack
from http.client import HTTPConnection
import json
import socket
import struct
import sys
from time import monotonic, sleep

from listener import HOST, Client, assert_reply, http_request, join, listener, poll


def observe(port, waiting, stopped):
    until = monotonic() + 3
    while True:
        status, body, headers = http_request(port, "/health")
        assert (status, body) == (200, b"ok")
        actual = (int(headers["X-Waiting"]), int(headers["X-Stopped"]))
        # The old worker increments stopped just before decrementing
        # active. Require the replacement to have started in its own right.
        if actual == (waiting, stopped) and int(headers["X-Started"]) == waiting + stopped:
            return
        assert monotonic() < until, (actual, waiting, stopped)
        sleep(.005)


def hold(stack, port, duration, method="GET"):
    conn = stack.enter_context(closing(HTTPConnection(HOST, port, timeout=7)))
    # Advance this connection's request number before starting a wait.
    conn.request("GET", "/health")
    assert conn.getresponse().read() == b"ok"
    linked = conn.sock
    conn.request(method, f"/delay/{duration}")
    assert linked is conn.sock
    return conn


def refuse(port, url):
    status, _, headers = http_request(port, url)
    assert status == 503 and headers["Retry-After"] == "1", (status, headers)


def check_book(port):
    status, data, headers = http_request(port, "/api/books/9?bind=one")
    assert status == 200 and json.loads(data) == {"id": 9, "query": "bind=one"}
    assert int(headers["X-Request-Id"]) > 0


def exercise(binary, policy):
    with listener(binary, arguments=("--channels",), BLOOD_LINKED=policy) as (port, _), ExitStack() as stack:
        assert http_request(port, "/missing")[0] == 404
        status, _, headers = http_request(port, "/echo")
        assert status == 405 and "POST" in headers["Allow"]
        assert http_request(port, "/echo", "POST", b"\x00\xff")[:2] == (200, b"\x00\xff")
        assert http_request(port, "/api/books/9", "HEAD")[:2] == (200, b"")
        check_book(port)

        left = hold(stack, port, 5000)
        right = hold(stack, port, 4999, "HEAD")
        observe(port, 2, 0)
        parked = []
        if policy != "on":
            for ms in (5000, 4999):
                parked.append(hold(stack, port, ms))
                observe(port, 2, 0)
        refuse(port, "/delay/4998")
        if policy in ("reserved", "both"):
            check_book(port)
        else:
            refuse(port, "/api/books/9")

        # A full HTTP queue must leave the socket owner responsive.
        with Client(port, "ada") as ws:
            assert set(join(ws)) == {"ada"}
            status, token, _ = poll(port, "name=lee&token=null")
            assert status == 410
            query = "token=" + token
            assert poll(port, query, [None, "1", "phoenix", "heartbeat", {}])[0] == 200
            assert_reply(poll(port, query)[2][0], "1")
            ws.send([None, "2", "phoenix", "heartbeat", {}])
            assert_reply(ws.receive(), "2")
            observe(port, 2, 0)
            # Wait until the server has observed each FIN before dropping
            # an active reader. Local close alone cannot order peer events
            # on different connections and can race worker promotion.
            for conn in parked:
                conn.sock.shutdown(socket.SHUT_WR)
                assert conn.sock.recv(1) == b""
                conn.close()
            promoted = policy in ("keyed", "both")
            if promoted:
                # A full key refused this waiter earlier. The old head must
                # still be running when a fresh reader takes the freed slot.
                observe(port, 2, 0)
                replacement = hold(stack, port, 5000)
                observe(port, 2, 0)
                refuse(port, "/delay/5000")
            left.close()
            if promoted:
                # The replacement actually entered the handler. The two
                # closed waiters never did. A mere pause proves neither.
                observe(port, 2, 1)
                replacement.close()
            right.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            right.close()
            observe(port, 0, 3 if promoted else 2)
            check_book(port)
            ws.send([None, "3", "phoenix", "heartbeat", {}])
            assert_reply(ws.receive(), "3")
        print("Shared HTTP/1.1, WebSocket and LongPoll passed", policy, flush=True)


def timeout(binary):
    with listener(binary, arguments=("--channels",), BLOOD_LINKED="on",
                  BLOOD_RESPONSE_MS="1000") as (port, _), ExitStack() as stack:
        with Client(port, "reader") as ws:
            join(ws)
            conn = hold(stack, port, 5000)
            observe(port, 1, 0)
            result = conn.getresponse()
            assert result.status == 504
            result.read()
            observe(port, 0, 1)
            check_book(port)
            ws.send([None, "late", "phoenix", "heartbeat", {}])
            assert_reply(ws.receive(), "late")
        print("A worker timeout cancelled just its own read", flush=True)


if __name__ == "__main__":
    for name in ("on", "keyed", "reserved", "both"):
        exercise(sys.argv[1], name)
    timeout(sys.argv[1])
