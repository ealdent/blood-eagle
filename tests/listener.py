"""Black-box checks of a compiled catalog, including behavior absent from http.call."""

import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, closing, ExitStack
from concurrent.futures import ThreadPoolExecutor

HOST = "127.0.0.1"
BINARY = str(Path(sys.argv[1] if len(sys.argv) > 1 else "build/catalog").resolve())
MODE = "serve"
CANARY = "private_value_never_print"
ENV = dict(os.environ, BLOOD_SECRET=CANARY, BLOOD_DELAY_MS="0", BLOOD_TRACE="on",
           BLOOD_TIMEOUT_MS="200", BLOOD_INLINE_JSON="off")
for name in ("BLOOD_PER_BOOK_WORKERS", "BLOOD_PER_BOOK_MAX_IN_FLIGHT",
             "BLOOD_LISTENERS", "BLOOD_HTML_WORKERS", "BLOOD_DELAY_ID", "BLOOD_WORKERS", "BLOOD_MAX_IN_FLIGHT", "BLOOD_MAX_WORKER_DELAY_MS"):
    ENV.pop(name, None)


def command(*args, **changes):
    result = subprocess.run([BINARY, *args], capture_output=True, text=True,
                            env={**ENV, **changes}, timeout=5)
    assert CANARY not in result.stdout + result.stderr
    return result


@contextmanager
def listener(log, delay=0, **changes):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    env = dict(ENV, BLOOD_PORT=str(port), BLOOD_DELAY_MS=str(delay), **changes)
    with subprocess.Popen([BINARY, MODE], env=env, stderr=log, stdout=log) as process:
        try:
            until = time.monotonic() + 5
            while process.poll() is None and time.monotonic() < until:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.01)
            else:
                raise RuntimeError("catalog did not start")
            yield port
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                assert process.wait(timeout=8) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                raise


def read_events(log):
    log.seek(0)
    text = log.read()
    assert CANARY not in text
    events = [json.loads(line) for line in text.splitlines()]
    starts = [event["started"] for event in events if "started" in event]
    finishes = [event for event in events if "request_id" in event]
    if starts:
        assert sorted(starts) == sorted(event["request_id"] for event in finishes)
    return finishes


def wait_for_dispatch(log, pattern="/api/books/{id}"):
    # Read independently of the file offset used by the server's stderr.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        line, newline, _ = os.pread(log.fileno(), 4096, 0).partition(b"\n")
        if newline:
            assert json.loads(line) == {"started": 1, "method": "GET", "route": pattern}
            return
        time.sleep(.002)
    raise TimeoutError("first dispatch did not start")


def inspect():
    result = command("config", BLOOD_PORT="4555")
    cfg = json.loads(result.stdout)
    assert cfg["port"] == 4555 and cfg["port_source"] == "BLOOD_PORT"
    assert 1 <= cfg["workers"] <= cfg["worker_limit"] and cfg["max_in_flight"] >= cfg["workers"]
    assert cfg["listeners"] == 1 and cfg["listeners_source"] == "default"
    multi = json.loads(command("config", BLOOD_LISTENERS="3").stdout)
    assert multi["listeners"] == 3 and multi["listeners_source"] == "BLOOD_LISTENERS"
    for count in ["0", "33", CANARY]:
        assert command("compact", BLOOD_LISTENERS=count).returncode == 2
    assert command("serve", BLOOD_LISTENERS="2").returncode == 2
    for name in ("BLOOD_PER_BOOK_WORKERS", "BLOOD_PER_BOOK_MAX_IN_FLIGHT",
                 "BLOOD_PORT", "BLOOD_WORKERS", "BLOOD_MAX_IN_FLIGHT", "BLOOD_TIMEOUT_MS",
                 "BLOOD_DELAY_ID", "BLOOD_INLINE_JSON", "BLOOD_TRACE"):
        invalid = command("serve", **{name: CANARY})
        assert invalid.returncode == 2 and name in invalid.stderr
    invalid = command("serve", BLOOD_WORKERS=str(cfg["worker_limit"] + 1))
    assert invalid.returncode == 2 and "BLOOD_WORKERS" in invalid.stderr
    invalid = command("serve", BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="1")
    assert invalid.returncode == 2 and "BLOOD_MAX_IN_FLIGHT" in invalid.stderr
    assert json.loads(command("inspect", "GET", "/health").stdout)["inline_handler"]
    reserved = dict(BLOOD_WORKERS="4", BLOOD_MAX_IN_FLIGHT="13", BLOOD_HTML_WORKERS="2")
    invalid = command("compact", **reserved)
    assert invalid.returncode == 2 and "BLOOD_HTML_WORKERS" in invalid.stderr
    cfg = json.loads(command("config", **reserved).stdout)
    assert cfg["html_workers"] == 2 and cfg["html_max_in_flight"] == 6
    assert command("config", BLOOD_WORKERS="2", BLOOD_HTML_WORKERS="2").returncode == 2
    assert command("config", BLOOD_HTML_WORKERS="abc").returncode == 2
    assert command("config", BLOOD_INLINE_JSON="on", BLOOD_TRACE="off", **reserved).returncode == 2
    fast = dict(BLOOD_INLINE_JSON="on", BLOOD_TRACE="off")
    assert command("config", BLOOD_INLINE_JSON="on").returncode == 2
    assert command("config", BLOOD_DELAY_MS="1", **fast).returncode == 2
    assert json.loads(command("inspect", "GET", "/api/books/7", **fast).stdout)["inline_handler"]
    assert not json.loads(command("inspect", "GET", "/books/7", **fast).stdout)["inline_handler"]
    assert not json.loads(command("inspect", "GET", "/books/42").stdout)["inline_handler"]
    for verb, target, status in [("GET", "/api/books/42", 200), ("POST", "/api/books/7", 405),
                                 ("GET", "/books/42", 200), ("GET", "/unknown", 404)]:
        response = command("inspect", verb, target + "?token=" + CANARY)
        record = json.loads(response.stdout)
        assert record["status"] == status
        if status == 200:
            assert record["middleware"] == ["nosniff", "empty_body"]
            assert record["services"] == ["Catalog"]
            assert Path(record["source"]).is_file() and record["focused_test"]
            by_stage = {item["stage"]: item for item in record["sources"]}
            assert by_stage["catalog.lookup"]["symbol"] == "lookup"
            expected = "render_problem" if target.startswith("/books/") else "problem"
            assert by_stage["error"]["symbol"] == expected
            for item in record["sources"]:
                assert item["symbol"] in Path(item["file"]).read_text()
    assert command("inspect", "INVALID", "/").returncode == 2
    table = json.loads(command("routes").stdout)
    assert len(table) == 5 and len({entry["id"] for entry in table}) == 5
    spec = json.loads(command("openapi").stdout)
    assert spec["openapi"] == "3.1.0"
    assert set(spec["paths"]) == {entry["pattern"] for entry in table}
    assert spec["paths"]["/api/books/{id}"]["get"]["parameters"][0]["in"] == "path"


def requests():
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log) as port:
            client = http.client.HTTPConnection(HOST, port, timeout=3)
            ids = []
            for verb, path, status in [
                ("GET", "/api/books/42", 200), ("HEAD", "/api/books/42", 200),
                ("GET", "/api/books/99", 404), ("GET", "/unknown", 404),
                ("GET", "/api/books/abc", 400), ("POST", "/api/books/42", 405),
                ("GET", "/books/42", 200),
            ]:
                client.request(verb, path + "?token=" + CANARY, headers={"X-Test": CANARY})
                res = client.getresponse()
                data = res.read()
                assert res.status == status, (path, res.status)
                ids.append(int(res.getheader("X-Request-Id")))
                if path == "/api/books/42" and verb == "GET":
                    assert json.loads(data)["id"] == 42
                    expected = len(data)
                if verb == "HEAD":
                    assert int(res.getheader("Content-Length")) == expected and data == b""
                if status == 405:
                    assert res.getheader("Allow") == "GET, HEAD"
            client.close()
        events = read_events(log)
        assert [e["request_id"] for e in events] == ids and len(ids) == len(set(ids))
        assert [e["stage"] for e in events[2:5]] == ["catalog.lookup", "routing", "decode_id"]
        assert events[2]["route"] == "/api/books/{id}" and events[3]["route"] == ""


def disconnect():
    # A disconnected peer does not cancel an already running lookup.
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log, delay=5000, BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="1200",
                      BLOOD_TRACE="lifecycle", BLOOD_WORKERS="2") as port:
            start = time.monotonic()
            with socket.create_connection((HOST, port), timeout=1) as sock:
                sock.sendall(b"GET /api/books/42 HTTP/1.1\r\nHost: localhost\r\n\r\n")
                wait_for_dispatch(log)
            fast_start = time.monotonic()
            client = http.client.HTTPConnection(HOST, port, timeout=2)
            client.request("GET", "/api/books/7")
            response = client.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["id"] == 7
            client.close()
            finished = time.monotonic()
            elapsed, fast = finished - start, finished - fast_start
        events = read_events(log)
        assert [e["status"] for e in events] == [200, 504], events
        assert events[1]["request_id"] < events[0]["request_id"], events
        assert events[1]["method"] == "GET" and events[1]["request_bytes"] == 0
        assert events[1]["elapsed_ns"] >= 1_000_000_000 and events[1]["response_bytes"] > 0, events
        print(f"Book 7 took {fast*1000:.1f} ms including connection, finishing "
              f"{elapsed*1000:.1f} ms after starting book 42 and before its timeout.")


def get(port, path, expected):
    with closing(http.client.HTTPConnection(HOST, port, timeout=3)) as client:
        client.request("GET", path)
        response = client.getresponse()
        body = response.read()
        assert response.status == expected, (path, response.status, body)
        return response


def bounded():
    # One job running, one queued. Refuse additional work until a slot
    # becomes available, but keep serving cheap inline health checks.
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log, delay=5000, BLOOD_WORKERS="1", BLOOD_MAX_IN_FLIGHT="2",
                      BLOOD_TIMEOUT_MS="1200", BLOOD_TRACE="lifecycle") as port:
            with closing(http.client.HTTPConnection(HOST, port, timeout=3)) as first, \
                 closing(http.client.HTTPConnection(HOST, port, timeout=3)) as second:
                first.request("GET", "/api/books/42")
                wait_for_dispatch(log)
                second.request("GET", "/api/books/abc")
                time.sleep(0.025)
                busy = get(port, "/books/42", 503)
                assert busy.getheader("Retry-After") == "1"
                get(port, "/health", 200)
                assert first.getresponse().status == 504
                assert second.getresponse().status == 400
                get(port, "/api/books/abc", 400)
        events = read_events(log)
        assert [event["status"] for event in events] == [200, 504, 400, 400], events
        assert [event["request_id"] for event in events] == [2, 1, 3, 4], events


def stale_work(reserve=False):
    # Admit an extra job behind a known running handler. Its age is checked
    # on dequeue. The listener remains free to handle inline work throughout.
    options = dict(BLOOD_WORKERS="1", BLOOD_MAX_IN_FLIGHT="2")
    if reserve:
        options.update(BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="4", BLOOD_HTML_WORKERS="1")
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log, delay=800, BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="2500",
                      BLOOD_TRACE="lifecycle", BLOOD_MAX_WORKER_DELAY_MS="250", **options) as port:
            with closing(http.client.HTTPConnection(HOST, port, timeout=4)) as first, \
                 closing(http.client.HTTPConnection(HOST, port, timeout=4)) as waiting:
                first.request("GET", "/api/books/42")
                wait_for_dispatch(log)
                waiting.request("GET", "/api/books/7")
                get(port, "/health", 200)
                assert first.getresponse().status == 200
                reply = waiting.getresponse()
                assert reply.status == 503 and reply.getheader("Retry-After") == "1"
                assert reply.getheader("Cache-Control") == "no-store"
                assert reply.getheader("X-Request-Id") is None
                reply.read()
                waiting.request("GET", "/api/books/7")
                retry = waiting.getresponse()
                assert retry.status == 200 and retry.getheader("X-Request-Id") == "3"
                assert json.loads(retry.read())["id"] == 7
        events = read_events(log)
        assert len(events) == 3 and all(event["status"] == 200 for event in events)


def inspect_keyed():
    defaults = json.loads(command("config").stdout)
    assert defaults["per_book_workers"] == defaults["per_book_max_in_flight"] == 0
    limits = dict(BLOOD_WORKERS="3", BLOOD_MAX_IN_FLIGHT="7", BLOOD_PER_BOOK_WORKERS="2")
    values = json.loads(command("config", **limits).stdout)
    assert values["per_book_workers"] == 2 and values["per_book_workers_source"] == "BLOOD_PER_BOOK_WORKERS"
    assert values["per_book_max_in_flight"] == 3 and values["per_book_max_in_flight_source"] == "default"
    for change in [dict(BLOOD_PER_BOOK_WORKERS="4"), dict(BLOOD_PER_BOOK_MAX_IN_FLIGHT="1"),
                   dict(BLOOD_PER_BOOK_MAX_IN_FLIGHT="8"), dict(BLOOD_HTML_WORKERS="1"),
                   dict(BLOOD_LISTENERS="2"), dict(BLOOD_INLINE_JSON="on", BLOOD_TRACE="off")]:
        assert command("config", **{**limits, **change}).returncode == 2
    for mode in ("compact", "reference", "serial"):
        assert command(mode, **limits).returncode == 2


def keyed():
    # The same book can be reached by HTML, JSON or a featured alias.
    # Hold a worker, admit one more request and refuse only the excess.
    for first_path, alias, key, free in [
        ("/api/books/42", "/books/42", "42", "/api/books/7"),
        ("/api/books/featured", "/api/books/7", "7", "/books/42"),
    ]:
        with tempfile.TemporaryFile(mode="w+") as log:
            with listener(log, delay=600, BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="4",
                          BLOOD_PER_BOOK_WORKERS="1", BLOOD_DELAY_ID=key, BLOOD_TIMEOUT_MS="2000",
                          BLOOD_TRACE="lifecycle", BLOOD_MAX_WORKER_DELAY_MS="250") as port, ExitStack() as stack:
                clients = [stack.enter_context(closing(http.client.HTTPConnection(HOST, port, timeout=4)))
                           for _ in range(3)]
                for client in clients:
                    client.connect()
                clients[0].request("GET", first_path)
                wait_for_dispatch(log, "/api/books/{id}" if key == "42" else first_path)
                for client in clients[1:]:
                    client.request("GET", alias)
                free_response = get(port, free, 200)
                assert free_response.getheader("X-Request-Id") == "2"
                assert get(port, "/health", 200).getheader("X-Request-Id") == "3"
                first = clients[0].getresponse()
                assert first.status == 200
                first.read()
                errors = [client.getresponse() for client in clients[1:]]
                for response in errors:
                    assert response.status == 503 and response.getheader("Retry-After") == "1"
                    assert response.getheader("X-Request-Id") is None
                    response.read()
                assert sum(response.getheader("Cache-Control") == "no-store" for response in errors) == 1
                get(port, alias, 200)
            events = read_events(log)
            assert [item["request_id"] for item in events] == [2, 3, 1, 4], events


def reserved():
    # Hold the only slot in either class and verify the other remains usable.
    for slow, same, other in [("/api/books/42", "/api/books/7", "/books/7"),
                               ("/books/42", "/books/7", "/api/books/7")]:
        with tempfile.TemporaryFile(mode="w+") as log:
            with listener(log, delay=5000, BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="1200",
                          BLOOD_TRACE="lifecycle", BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="2",
                          BLOOD_HTML_WORKERS="1") as port:
                with closing(http.client.HTTPConnection(HOST, port, timeout=4)) as client:
                    client.request("GET", slow)
                    wait_for_dispatch(log, slow.replace("42", "{id}"))
                    assert get(port, same, 503).getheader("Retry-After") == "1"
                    get(port, other, 200)
                    get(port, "/health", 200)
                    assert client.getresponse().status == 504
                    get(port, same, 200)
            completions = read_events(log)
            assert [e["status"] for e in completions] == [200, 200, 504, 200]
            assert [e["request_id"] for e in completions] == [2, 3, 1, 4]


def concurrent():
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log, BLOOD_WORKERS="4", BLOOD_MAX_IN_FLIGHT="16") as port:
            with ThreadPoolExecutor(max_workers=12) as pool:
                def read(i):
                    path = "/health" if i % 5 == 0 else "/books/7"
                    return int(get(port, path, 200).getheader("X-Request-Id"))
                ids = list(pool.map(read, range(180)))
        events = read_events(log)
        assert sorted(ids) == list(range(1, 181))
        assert sorted(event["request_id"] for event in events) == sorted(ids)


def shared_admission():
    # All listeners feed the same two workers and one waiting slot. Open
    # sockets first so connection setup does not depend on handler timing.
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log, delay=5000, BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="3",
                      BLOOD_TIMEOUT_MS="1000", BLOOD_TRACE="lifecycle") as port, ExitStack() as clients:
            burst = [clients.enter_context(closing(http.client.HTTPConnection(HOST, port, timeout=5)))
                     for _ in range(24)]
            for client in burst:
                client.connect()
            burst[0].request("GET", "/api/books/42")
            wait_for_dispatch(log)
            for client in burst[1:]:
                client.request("GET", "/api/books/42")
            get(port, "/health", 200)
            results = []
            for client in burst:
                response = client.getresponse()
                response.read()
                if response.status == 503:
                    assert response.getheader("Retry-After") == "1"
                    assert response.getheader("X-Request-Id") is None
                results.append(response.status)
            assert results.count(504) == 3 and results.count(503) == 21, results
            get(port, "/health", 200)
        events = read_events(log)
        assert sorted(event["request_id"] for event in events) == list(range(1, 6))


def drain():
    # Leaving listener() sends SIGTERM before the client starts reading.
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener(log, delay=120, BLOOD_TRACE="lifecycle") as port:
            client = http.client.HTTPConnection(HOST, port, timeout=3)
            client.request("GET", "/api/books/42")
            wait_for_dispatch(log)
        with closing(client):
            response = client.getresponse()
            assert response.status == 200 and json.loads(response.read())["id"] == 42
        assert [e["status"] for e in read_events(log)] == [200]


if __name__ == "__main__":
    inspect()
    inspect_keyed()
    keyed()
    reserved()
    stale_work(reserve=True)
    cfg = json.loads(command("config", BLOOD_MAX_WORKER_DELAY_MS="250").stdout)
    assert cfg["max_worker_delay_ms"] == 250 and cfg["max_worker_delay_source"] == "BLOOD_MAX_WORKER_DELAY_MS"
    assert command("config", BLOOD_MAX_WORKER_DELAY_MS="60001").returncode == 2
    configurations = [("serve", 1), ("compact", 1)]
    if sys.platform.startswith("linux"):
        configurations.append(("compact", 3))
    for MODE, count in configurations:
        ENV["BLOOD_LISTENERS"] = str(count)
        requests()
        disconnect()
        bounded()
        stale_work()
        concurrent()
        drain()
        if count > 1:
            shared_admission()
        print(f"{MODE} with {count} HTTP listener(s) passed wire behavior, concurrent traces, overload, stale jobs, disconnect and drain.")
