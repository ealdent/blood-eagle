"""Kill a disposable server with an active lease and prove recovery over HTTP."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/jobs").resolve()
HOST = "127.0.0.1"
BOOK = {"title": "A good book & ☕", "copies": 42}


def request(port, method, path, *, body=None, want=200):
    conn = HTTPConnection(HOST, port, timeout=5)
    try:
        conn.request(method, path, json.dumps(body) if body is not None else None,
                     {"Content-Type": "application/json"})
        res = conn.getresponse()
        data = res.read()
        assert res.status == want, (path, want, res.status, data[:150])
        if want == 202:
            assert res.headers["Location"] == path
        if data and res.headers.get_content_type() == "application/json" and want < 300:
            return json.loads(data)
        return data
    finally:
        conn.close()


def state(port, path, expected, seconds=8):
    deadline = monotonic() + seconds
    while True:
        data = request(port, "GET", path)
        if data["state"] == expected:
            return data
        assert monotonic() < deadline, (path, expected, data)
        sleep(0.01)


@contextmanager
def server(root, duration=50, lease=1500):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    env = dict(os.environ, BLOOD_JOB_DIR=str(root), BLOOD_PORT=str(port), BLOOD_JOB_WORKERS="2",
               BLOOD_EXPORT_MS=str(duration), BLOOD_LEASE_MS=str(lease))
    with subprocess.Popen([BINARY], env=env) as proc:
        try:
            deadline = monotonic() + 12
            while proc.poll() is None and monotonic() < deadline:
                try:
                    assert request(port, "GET", "/health") == b"ok"
                    break
                except ConnectionRefusedError:
                    sleep(0.01)
            else:
                raise RuntimeError("jobs server unavailable")
            yield port, proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    code = proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
                assert code == 0, code


def exercise(root):
    env = dict(os.environ, BLOOD_JOB_DIR=str(root), BLOOD_JOB_WORKERS="3",
               BLOOD_EXPORT_MS="100", BLOOD_LEASE_MS="100")
    bad = subprocess.run([BINARY, "config"], env=env, capture_output=True, timeout=10)
    assert bad.returncode == 2 and b"lease_ms" in bad.stderr, bad
    assert not (root / "queue").exists()
    env.update(BLOOD_LEASE_MS="5000")
    cfg = json.loads(subprocess.check_output([BINARY, "config"], env=env, timeout=10))
    fields = {field["key"]: field for field in cfg}
    assert fields["workers"]["value"] == "3"
    assert fields["workers"]["origin"] == "environment"
    assert not (root / "queue").exists()
    path = "/exports/42"

    with server(root, duration=1600, lease=2400) as (port, proc):
        request(port, "GET", path, want=404)
        request(port, "POST", "/exports/01", body=BOOK, want=400)
        request(port, "POST", path, body={"title": "", "copies": 1}, want=422)
        with ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(pool.map(lambda _: request(port, "POST", path, body=BOOK, want=202), range(6)))
        assert {r["id"] for r in replies} == {1}
        data = state(port, path, "running")
        assert data["attempts"] == 1
        request(port, "GET", path + "/file", want=409)
        request(port, "POST", path, body={**BOOK, "copies": 10}, want=409)
        proc.kill()
        assert proc.wait(timeout=5) == -signal.SIGKILL
    with server(root, duration=400) as (port, _):
        result = state(port, path, "completed")
        assert result == {"state": "completed", "attempts": 2, "id": 1}
        assert request(port, "GET", path + "/file") == BOOK
        assert request(port, "POST", path, body=BOOK, want=202) == result
        # Two independent handlers should both have claimed a task before
        # the first handler's bounded wait finishes.
        for i in (43, 44):
            request(port, "POST", f"/exports/{i}", body=BOOK, want=202)
        for i in (43, 44):
            state(port, f"/exports/{i}", "running", 1)
        assert request(port, "GET", "/exports/43")["state"] == "running"
        request(port, "DELETE", "/exports/43", want=204)
        state(port, "/exports/44", "completed")
        assert request(port, "GET", "/exports/43")["state"] == "cancelled"
        request(port, "GET", "/exports/43/file", want=409)

    with server(root) as (port, _):
        assert request(port, "GET", path + "/file") == BOOK
        assert request(port, "GET", path) == result
        request(port, "DELETE", path, want=409)
        assert request(port, "GET", "/exports/43")["state"] == "cancelled"
        assert request(port, "GET", "/exports/44/file") == BOOK


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("Durable exports passed concurrent submission, forced restart, recovery, cancellation and replay")
