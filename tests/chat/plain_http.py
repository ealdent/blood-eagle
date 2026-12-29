"""Exercise route admission, channels and streaming over the cleartext HTTP socket."""

from contextlib import closing, ExitStack
from http.client import HTTPConnection
import sys
from time import monotonic, sleep

from linked_http import check_book, hold, refuse
from listener import HOST, Client, assert_reply, http_request, join, listener, poll


def unlinked(binary):
    with listener(binary, arguments=("--channels",), BLOOD_LINKED="off",
                  BLOOD_WAIT_PROBE="on") as (port, _), ExitStack() as stack:
        check_book(port)
        left = hold(stack, port, 2500)
        right = hold(stack, port, 2499, "HEAD")
        until = monotonic() + 4
        while True:
            status, body, headers = http_request(port, "/health")
            assert status == 200 and body == b"ok" and "X-Stopped" not in headers
            if headers["X-Waiting"] == "2":
                break
            assert monotonic() < until, headers
            sleep(.005)
        refuse(port, "/api/books/9")
        assert http_request(port, "/missing")[0] == 404
        status, _, headers = http_request(port, "/echo")
        assert status == 405 and "POST" in headers["Allow"]
        # Both handlers stay occupied, even after one connection goes away.
        left.close()
        with Client(port, "lena") as ws:
            assert set(join(ws)) == {"lena"}
            status, token, _ = poll(port, "name=lee&token=null")
            assert status == 410
            query = "token=" + token
            assert poll(port, query, [None, "7", "phoenix", "heartbeat", {}])[0] == 200
            assert_reply(poll(port, query)[2][0], "7")
            ws.send([None, "8", "phoenix", "heartbeat", {}])
            assert_reply(ws.receive(), "8")
            assert http_request(port, "/health")[2]["X-Waiting"] == "2"
            refuse(port, "/api/books/9")
        done = right.getresponse()
        assert done.status == 200 and done.read() == b""
        check_book(port)
        print("Saturation preserved untracked HTTP health, errors and channel traffic", flush=True)


def wait_for(response, marker):
    until = monotonic() + 4
    body = b""
    while marker not in body:
        line = response.readline(4096)
        assert line and monotonic() < until, body[:256]
        body += line


def stream(binary, policy):
    with listener(binary, arguments=("--channels",), BLOOD_STREAMS="on",
                  BLOOD_LINKED=policy) as (port, server), ExitStack() as stack:
        events = stack.enter_context(closing(HTTPConnection(HOST, port, timeout=5)))
        events.request("GET", "/events/red")
        feed = stack.enter_context(events.getresponse())
        assert feed.status == 200 and feed.chunked
        wait_for(feed, b"data: red\n\n")
        with Client(port, "lea") as ws:
            assert set(join(ws)) == {"lea"}
            download = stack.enter_context(closing(HTTPConnection(HOST, port, timeout=5)))
            download.request("GET", "/export/65")
            wire = download.sock
            data = download.getresponse()
            assert data.status == 200 and data.chunked and data.headers["X-Example"] == "reports"
            assert data.read() == b"0123456789abcdef" * (2048 * 65)
            download.request("GET", "/health")
            assert wire is download.sock and download.getresponse().read() == b"ok"
            assert http_request(port, "/export/2", headers={"X-Preview": "deny"})[0] == 403
            assert http_request(port, "/publish/red", "POST", b"latest")[:2] == (200, b"1")
            wait_for(feed, b"data: latest\n\n")
            ws.send([None, "9", "phoenix", "heartbeat", {}])
            assert_reply(ws.receive(), "9")
        # A shutdown closes the event stream with a real terminal chunk.
        server.terminate()
        feed.read()
        assert server.wait(timeout=5) == 0
        print("Cleartext chunking, feeds, WebSocket and drain passed", policy, flush=True)


if __name__ == "__main__":
    unlinked(sys.argv[1])
    for mode in ("off", "on", "both"):
        stream(sys.argv[1], mode)
