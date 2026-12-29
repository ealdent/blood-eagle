"""Check disconnect notification with one worker, including work still queued."""
from contextlib import closing
import http.client
import socket
import struct
import tempfile
import time

import listener as web


def slow(port):
    client = socket.create_connection((web.HOST, port), timeout=5)
    client.sendall(b"GET /api/books/42 HTTP/1.1\r\nHost: localhost\r\n\r\n")
    return client


def drop(client, reset):
    # RST unambiguously abandons both directions of the connection.
    if reset:
        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    client.close()


def exercise(reset, policy):
    # Keep exactly three API admissions and one worker for this class.
    options = dict(BLOOD_WORKERS="1", BLOOD_MAX_IN_FLIGHT="3")
    if policy == "reserved":
        options.update(BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="6", BLOOD_HTML_WORKERS="1")
    elif policy == "keyed":
        options.update(BLOOD_PER_BOOK_WORKERS="1", BLOOD_PER_BOOK_MAX_IN_FLIGHT="2")
    with tempfile.TemporaryFile(mode="w+") as log:
        with web.listener(log, delay=5000, BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="4000",
                          BLOOD_TRACE="lifecycle", **options) as port:
            with closing(slow(port)) as first:
                web.wait_for_dispatch(log)
                with closing(slow(port)) as second, \
                        closing(http.client.HTTPConnection(web.HOST, port, timeout=3)) as fast:
                    # A complete reply on the third connection is impossible
                    # until the running worker stops. Prove admission is full.
                    fast.request("GET", "/api/books/7")
                    time.sleep(.03)
                    assert web.get(port, "/api/books/7", 503).getheader("Retry-After") == "1"
                    drop(second, reset)
                    web.get(port, "/health", 200)
                    start = time.monotonic()
                    drop(first, reset)
                    result = fast.getresponse()
                    body = result.read()
                    elapsed = time.monotonic() - start
                    assert result.status == 200 and b"The Secret Garden" in body
                    assert elapsed < 2, elapsed
                    for _ in range(15):
                        fast.request("GET", "/api/books/7")
                        again = fast.getresponse()
                        assert again.status == 200 and again.read() == body
        events = web.read_events(log)
        cancelled = [e for e in events if e["status"] == 499]
        assert len(cancelled) == 1 and cancelled[0]["request_id"] == 1, events
        assert cancelled[0]["stage"] == "catalog.cancelled"
        assert not cancelled[0]["response_bytes"]
        assert [e["status"] for e in events] == [200, 499] + [200] * 16, events
        assert sorted(e["request_id"] for e in events) == list(range(1, 19))
        print(f"{policy} worker released after disconnect, skipped the queued lookup and served book 7 in {elapsed*1e3:.2f} ms.")


def withdraw_waiter(reset):
    # The two requests for book 42 consume the entire admission budget,
    # but the per-key cap leaves a second worker free. That worker must
    # accept another key as soon as the waiting reader leaves.
    with tempfile.TemporaryFile(mode="w+") as log:
        with web.listener(log, delay=5000, BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="4000",
                          BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="2",
                          BLOOD_PER_BOOK_WORKERS="1", BLOOD_PER_BOOK_MAX_IN_FLIGHT="2",
                          BLOOD_TRACE="lifecycle") as port:
            with closing(slow(port)) as first:
                web.wait_for_dispatch(log)
                with closing(slow(port)) as second:
                    web.get(port, "/health", 200)
                    assert web.get(port, "/api/books/7", 503).getheader("Retry-After") == "1"
                    start = time.monotonic()
                    drop(second, reset)
                    while True:
                        with closing(http.client.HTTPConnection(web.HOST, port, timeout=2)) as fast:
                            fast.request("GET", "/api/books/7")
                            result = fast.getresponse()
                            body = result.read()
                        assert time.monotonic() - start < 2, "the waiter kept its slot until promotion"
                        if result.status == 200:
                            assert b"The Secret Garden" in body
                            break
                        assert result.status == 503
                        time.sleep(.005)
                    drop(first, reset)
        events = web.read_events(log)
        assert [e["status"] for e in events] == [200, 200, 499], events
        assert events[-1]["request_id"] == 1
        print(f"Reused a disconnected waiter's slot before its key was ready (reset={reset}).")


if __name__ == "__main__":
    web.MODE = "linked"
    for policy in ("pooled", "reserved", "keyed"):
        for reset in (True, False):
            exercise(reset, policy)
    for reset in (True, False):
        withdraw_waiter(reset)
    web.requests()
    web.bounded()
    web.stale_work()
    web.stale_work(reserve=True)
    web.reserved()
    web.keyed()
    web.concurrent()
    web.drain()
    print("Linked wire responses, overload, age, concurrent traces and drain passed.")
