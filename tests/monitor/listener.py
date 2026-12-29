"""Check application timings and listener admission as independent counts."""

from contextlib import contextmanager, closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic, sleep

HOST = "127.0.0.1"
BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/monitor").resolve()
PRIVATE = "not-a-route-label"


@contextmanager
def running(admission=2, *, activity="on", failures="off", delay=0, log=None):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_MAX_IN_FLIGHT=str(admission), BLOOD_ROUTE_ACTIVITY=activity,
               BLOOD_FAILURES=failures, BLOOD_MAX_WORKER_DELAY_MS=str(delay), BLOOD_LOG="on" if log else "off")
    with subprocess.Popen([BINARY], env=env, stderr=log, stdout=subprocess.DEVNULL) as process:
        try:
            deadline = monotonic() + 15
            while process.poll() is None and monotonic() < deadline:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(0.025)
            else:
                raise AssertionError(f"monitor failed to start ({process.returncode})")
            yield port
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    assert process.wait(timeout=15) == 0
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise


def check(port):
    def request(path, status=200):
        with closing(HTTPConnection(HOST, port, timeout=5)) as conn:
            conn.request("GET", path, headers={"X-Private": PRIVATE})
            response = conn.getresponse()
            body = response.read().decode()
            assert response.status == status, (response.status, status, body[:200])
            if status == 503:
                assert response.getheader("Retry-After") == "1"
            return body

    assert request("/health") == "ok"
    request("/" + PRIVATE, 404)
    request(f"/wait/{PRIVATE}?q={PRIVATE}", 400)
    request("/wait/10", 303)
    with closing(HTTPConnection(HOST, port, timeout=5)) as a, closing(HTTPConnection(HOST, port, timeout=5)) as b:
        for conn in (a, b):
            conn.request("GET", "/wait/500")
        sleep(.03)
        assert request("/health") == "ok"
        request(f"/metrics?q={PRIVATE}", 503)
        for conn in (a, b):
            res = conn.getresponse()
            assert res.status == 303
            res.read()
    raw = request("/metrics.json")
    state = json.loads(raw)
    assert PRIVATE not in raw
    assert state["active"] == 1 and state["peak"] >= 2
    assert state["total"]["requests"] == sum(state["duration"]) == 7, state
    assert state["total"]["client_errors"] == 2 and state["total"]["server_errors"] == 0
    assert state["transport"]["overflow"] == 1 and "expiry" not in state
    assert state["total"]["failures"] == {"routing": 1, "rejected": 0, "fallback": 0}
    assert state["unlabelled_failures"] == state["total"]["failures"]
    assert not any(any(row["counts"]["failures"].values()) for row in state["routes"])
    assert state["admission"] == {
        "refused": 1, "unlabelled": 0,
        "last": {"in_flight": 2, "max_in_flight": 2, "retry_after_secs": 1},
    }, state
    denied = next(item for item in state["routes"] if item["route"] == "/metrics")
    assert denied["refused"] == 1 and denied["counts"]["requests"] == 0
    assert denied["activity"] == {"active": 0, "peak": 0}
    waits = next(item for item in state["routes"] if item["route"] == "/wait/{ms}")
    assert waits["counts"]["max_ns"] >= 450_000_000 and waits["counts"]["requests"] == 4
    assert waits["activity"] == {"active": 0, "peak": 2}
    metrics = request("/metrics")
    assert 'blood_eagle_route_active{method="GET",route="/metrics"} 1\n' in metrics
    assert 'blood_eagle_route_peak_active{method="GET",route="/wait/{ms}"} 2\n' in metrics
    assert PRIVATE not in metrics
    assert "blood_eagle_requests_total 8\n" in metrics
    assert 'blood_eagle_failures_total{source="routing"} 1\n' in metrics
    assert 'blood_eagle_failures_unlabelled_total{source="routing"} 1\n' in metrics
    assert 'blood_eagle_route_failures_total{method="GET",route="/wait/{ms}",source="rejected"} 0\n' in metrics
    assert "blood_eagle_worker_refusals_total 1\n" in metrics
    assert 'blood_eagle_route_worker_refusals_total{method="GET",route="/metrics"} 1\n' in metrics
    assert 'blood_eagle_transport_closures_total{reason="overflow"} 1\n' in metrics
    assert 'blood_eagle_dispatch_duration_seconds_bucket{le="+Inf"} 8\n' in metrics
    page = request("/")
    assert PRIVATE not in page and "Request activity" in page and "/wait/{ms}" in page
    assert "Worker refusals 1" in page and "2 of 2 slots in use" in page
    assert "Reported failures" in page and "Routing 1 · Rejected 0 · Fallback 0" in page
    assert 'data-label="Refused">1</td>' in page
    assert 'data-label="Active / peak">0 / 2</td>' in page
    assert "<progress" in page and "<script" not in page


def check_pages(port):
    for method, path, status, accept in (
        ("GET", "/wait/" + PRIVATE, 400, "text/html"),
        ("GET", "/" + PRIVATE, 404, "text/html"),
        ("PUT", "/", 405, "text/html"),
        ("HEAD", "/" + PRIVATE, 404, "text/html"),
        ("GET", "/" + PRIVATE, 404, "application/json"),
        ("GET", "/" + PRIVATE, 404, "text/plain"),
    ):
        with closing(HTTPConnection(HOST, port, timeout=5)) as conn:
            conn.request(method, path, headers={"X-Private": PRIVATE, "Accept": accept})
            response = conn.getresponse()
            body = response.read().decode()
            assert response.status == status
            assert response.getheader("Content-Type").split(";")[0] == accept
            assert response.getheader("Cache-Control") == "no-store"
            assert response.getheader("Vary") == "Accept"
            if status == 405:
                assert response.getheader("Allow") == "GET, HEAD"
            assert PRIVATE not in body
            if method == "HEAD":
                assert not body
            elif accept == "text/html":
                assert 'class="be-eagle"' in body and 'class="be-voyage"' in body
                assert "<script" not in body and f"{status} · " in body and 'href="/"' in body
            elif accept == "application/json":
                assert json.loads(body)["code"] == "not_found"
            else:
                assert body == "Not Found\n"


def check_activity(port):
    # Start the slow route for the first time. A distinct worker must be
    # able to inspect it before a completion can register the route.
    with closing(HTTPConnection(HOST, port, timeout=5)) as slow, \
            closing(HTTPConnection(HOST, port, timeout=5)) as probe:
        slow.request("GET", f"/wait/500?q={PRIVATE}")
        deadline = monotonic() + 3
        while True:
            probe.request("GET", "/metrics.json")
            raw = probe.getresponse().read()
            assert PRIVATE.encode() not in raw
            sample = json.loads(raw)
            rows = {row["route"]: row for row in sample["routes"]}
            if "/wait/{ms}" in rows:
                break
            assert monotonic() < deadline, sample
            sleep(.005)
        wait = rows["/wait/{ms}"]
        assert wait["activity"] == {"active": 1, "peak": 1} and wait["counts"]["requests"] == 0, sample
        assert rows["/metrics.json"]["activity"]["active"] == 1
        assert sample["active"] == 2 and sample["unlabelled_activity"]["active"] == 0
        response = slow.getresponse()
        assert response.status == 303
        response.read()
        probe.request("GET", "/metrics.json")
        after = json.loads(probe.getresponse().read())
        wait = next(row for row in after["routes"] if row["route"] == "/wait/{ms}")
        assert wait["activity"] == {"active": 0, "peak": 1} and wait["counts"]["requests"] == 1


def check_delay(port):
    with closing(HTTPConnection(HOST, port, timeout=5)) as first, \
            closing(HTTPConnection(HOST, port, timeout=5)) as second, \
            closing(HTTPConnection(HOST, port, timeout=5)) as probe:
        for conn in (first, second):
            conn.request("GET", "/wait/500")
        sleep(.05)
        # Health finishes inline while a third ordinary request queues.
        probe.request("GET", "/health")
        assert probe.getresponse().read() == b"ok"
        probe.request("GET", "/metrics.json")
        for conn in (first, second):
            response = conn.getresponse()
            assert response.status == 303
            response.read()
        response = probe.getresponse()
        assert response.status == 200
        response.read()
        with closing(HTTPConnection(HOST, port, timeout=5)) as inspect:
            inspect.request("GET", "/metrics.json")
            state = json.loads(inspect.getresponse().read())
            assert state["total"]["requests"] == 4
            assert state["total"]["worker_samples"] == sum(state["worker_delay"]) == 3, state
            counts = {item["route"]: item["counts"] for item in state["routes"]}
            assert counts["/health"]["worker_samples"] == 0
            assert counts["/metrics.json"]["max_worker_delay_ms"] >= 200, counts
            assert state["transport"]["overflow"] == 0
            assert state["admission"]["refused"] == 0
            assert state["admission"].get("last") is None
            inspect.request("GET", "/metrics")
            text = inspect.getresponse().read().decode()
            assert "blood_eagle_worker_delay_seconds_count 4\n" in text


def check_expiry(port):
    # The queue can admit a third request, but both workers stay busy
    # beyond its age limit. The first two jobs have already begun.
    with closing(HTTPConnection(HOST, port, timeout=5)) as a, \
            closing(HTTPConnection(HOST, port, timeout=5)) as b, \
            closing(HTTPConnection(HOST, port, timeout=5)) as probe:
        for conn in (a, b):
            conn.request("GET", "/wait/500")
        sleep(.05)
        probe.request("GET", f"/metrics?q={PRIVATE}")
        for conn in (a, b):
            response = conn.getresponse()
            assert response.status == 303
            response.read()
        skipped = probe.getresponse()
        assert skipped.status == 503 and skipped.getheader("Retry-After") == "1"
        assert skipped.getheader("Cache-Control") == "no-store" and skipped.getheader("X-Request-Id") is None
        body = skipped.read()
        assert body == b"Service Unavailable\n", body
        probe.request("GET", "/metrics.json")
        raw = probe.getresponse().read()
        assert PRIVATE.encode() not in raw
        sample = json.loads(raw)
        assert sample["total"]["requests"] == sum(sample["duration"]) == sum(sample["worker_delay"]) == 2
        assert sample["total"]["server_errors"] == sample["transport"]["overflow"] == 0
        assert sample["admission"]["refused"] == 0
        expiry = sample["expiry"]
        assert expiry["count"] == 1 and expiry["unlabelled"] == 0 and expiry["last"]["limit_ms"] == 150
        assert expiry["last"]["delay_ms"] >= 150 and expiry["last"]["retry_after_secs"] == 1
        row = next(item for item in sample["routes"] if item["route"] == "/metrics")
        assert row["expired"] == 1 and row["counts"]["requests"] == 0
        assert row["activity"] == {"active": 0, "peak": 0}
        probe.request("GET", "/metrics")
        text = probe.getresponse().read().decode()
        assert "blood_eagle_worker_expired_total 1\n" in text
        assert 'blood_eagle_route_worker_expired_total{method="GET",route="/metrics"} 1\n' in text
        assert "blood_eagle_worker_refusals_total 0\n" in text
        probe.request("GET", "/")
        page = probe.getresponse().read().decode()
        assert "Expired before dispatch 1" in page and "150 ms limit" in page
        assert 'data-label="Expired">1</td>' in page and PRIVATE not in page
        return expiry["last"]


def check_log():
    with TemporaryFile() as log:
        with running(4, delay=150, log=log) as port:
            age = check_expiry(port)
        log.seek(0)
        lines = log.read()
    assert PRIVATE.encode() not in lines
    records = [json.loads(line) for line in lines.splitlines()]
    assert not any(row["msg"] == "endpoint.refused" for row in records)
    events = [row for row in records if row["msg"] == "endpoint.expired"]
    assert len(events) == 1 and events[0]["level"] == "warn", events
    assert events[0]["fields"] == {
        "method": "GET", "route": "/metrics", "status": 503,
        "worker_delay_ms": age["delay_ms"], "limit_ms": 150, "retry_after_secs": 1,
    }
    stops = [row["fields"] for row in records if row["msg"] == "endpoint.stop"]
    assert len(stops) == 5 and all(event["status"] != 503 for event in stops)
    assert sorted(event["request_id"] for event in stops) == [1, 2, 3, 4, 5]


def check_refusal():
    with TemporaryFile() as log:
        with running(failures="on", log=log) as port:
            check(port)
            check_pages(port)
        log.seek(0)
        lines = log.read()
    assert PRIVATE.encode() not in lines
    records = [json.loads(line) for line in lines.splitlines()]
    events = [row for row in records if row["msg"] == "endpoint.refused"]
    assert len(events) == 1 and events[0]["level"] == "warn", events
    assert events[0]["fields"] == {
        "method": "GET", "route": "/metrics", "status": 503,
        "in_flight": 2, "max_in_flight": 2, "retry_after_secs": 1,
    }
    assert not any(row["msg"] == "endpoint.expired" for row in records)
    stops = [row["fields"] for row in records if row["msg"] == "endpoint.stop"]
    assert len(stops) == 16 and all(event["status"] != 503 for event in stops)
    assert sorted(event["request_id"] for event in stops) == list(range(1, 17))


if __name__ == "__main__":
    check_refusal()
    with running() as port:
        check_activity(port)
    with running(4) as port:
        check_delay(port)
    check_log()
    print("Passed worker delay and expiry, active and finished counts, latency, refusal budgets, transport overflow, route privacy and dashboard.")
