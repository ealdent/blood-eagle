"""Exercise session revision checks and revocation using real independent listeners."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Barrier
from time import monotonic, sleep

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))
from cluster import postgres

BINARY = Path(sys.argv[1]).resolve()
HOST = "127.0.0.1"
SECRET = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def call(port, path, cookie=None, token=None, text=None, expected=(200,)):
    client = HTTPConnection(HOST, port, timeout=7)
    headers = {"Origin": f"http://{HOST}:{port}"}
    if cookie:
        headers["Cookie"] = cookie
    if token:
        headers["X-CSRF-Token"] = token
    try:
        client.request("GET" if text is None else "POST", path,
                       None if text is None else text.encode(), headers)
        res = client.getresponse()
        data = res.read()
        assert res.status in expected, (path, res.status, expected)
        if res.status == 302:
            assert path == "/settings" and res.getheader("Location") == "/preferences"
        if res.status in (200, 204, 302) and path != "/health":
            assert res.getheader("Cache-Control") == "private, no-store"
        line = res.getheader("Set-Cookie")
        if line:
            assert len(line) < 512 and "HttpOnly" in line and res.status < 400
        payload = json.loads(data) if data and path == "/preferences" and res.status == 200 else None
        return res.status, line.split(";", 1)[0] if line else None, payload
    finally:
        client.close()


@contextmanager
def running(mode, settings):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_SESSION_")}
    env.update(BLOOD_PORT=str(port), BLOOD_SESSION_KEY=SECRET, BLOOD_SESSION_STORE=mode,
               BLOOD_PREFERENCE_DELAY_MS="320", **settings)
    with TemporaryFile(mode="w+") as log:
        with subprocess.Popen([BINARY], env=env, stdout=log, stderr=log) as proc:
            try:
                until = monotonic() + 10
                while proc.poll() is None and monotonic() < until:
                    try:
                        call(port, "/health")
                        break
                    except OSError:
                        sleep(0.02)
                else:
                    raise AssertionError(f"{mode} listener failed to start")
                yield port
            finally:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
                log.seek(0)
                output = log.read()
                assert SECRET not in output
                if "BLOOD_SESSION_POSTGRES" in settings:
                    assert settings["BLOOD_SESSION_POSTGRES"] not in output
                assert proc.returncode == 0, (mode, proc.returncode)


def exercise(mode, **settings):
    persistent = mode != "memory"
    with running(mode, settings) as a:
        _, initial, view = call(a, "/preferences")
        assert initial and view["preference"] == "" and view["notice"] is None
        csrf = view["csrf"]
        call(a, "/preferences", initial, text="unconfirmed", expected=(403,))
        _, saved, _ = call(a, "/preferences", initial, csrf, "read " * 1100, (204,))
        assert saved
        _, redirected, _ = call(a, "/settings", saved, expected=(302,))
        assert redirected
        _, clean, current = call(a, "/preferences", redirected)
        assert clean and current["notice"] == "saved" and current["preference"] == "read " * 1100
        _, none, current = call(a, "/preferences", clean)
        assert none is None and current["notice"] is None and current["csrf"] == csrf
        with running(mode, settings) if persistent else nullcontext(a) as b:
            gate = Barrier(3, timeout=4)

            def save(port, value):
                gate.wait()
                status, cookie, _ = call(port, "/preferences", clean, csrf, value, (204, 409))
                return status, cookie, value

            with ThreadPoolExecutor(2) as pool:
                jobs = [pool.submit(save, a, "compact"), pool.submit(save, b, "wide")]
                gate.wait()
                call(a, "/health")
                results = sorted(job.result() for job in jobs)
            assert [status for status, _, _ in results] == [204, 409]
            assert results[1][1] is None
            _, cookie, value = results[0]
    with running(mode, settings) as c:
        _, next_cookie, current = call(c, "/preferences", cookie)
        if not persistent:
            assert current["preference"] == "" and current["csrf"] != csrf
            print("Passed in-memory CAS, one-use flash, storage over cookie size and process loss.")
            return
        assert current["preference"] == value and current["notice"] == "saved"
        _, renewed, _ = call(c, "/renew", next_cookie, csrf, "", (204,))
        _, _, state = call(c, "/preferences", renewed)
        assert state["preference"] == value and state["csrf"] != csrf
        _, reset, _ = call(c, "/reset", renewed, state["csrf"], "", (204,))
        _, _, cleared = call(c, "/preferences", reset)
        assert not cleared["preference"] and cleared["csrf"] != state["csrf"]
        _, gone, _ = call(c, "/discard", reset, cleared["csrf"], "", (204,))
        assert gone == "_preferences="
    with running(mode, settings) as d:
        _, _, anonymous = call(d, "/preferences", reset)
        assert anonymous["preference"] == "" and anonymous["csrf"] != cleared["csrf"]
    print(f"Passed {mode} cross-process CAS, large data, flash through a redirect, restart, renewal, reset and durable discard.")


if __name__ == "__main__":
    exercise("memory")
    with TemporaryDirectory() as work:
        exercise("sqlite", BLOOD_SESSION_PATH=str(Path(work) / "sessions.sqlite3"))
    if "--postgres" in sys.argv:
        with postgres() as cluster:
            exercise("postgres", BLOOD_SESSION_POSTGRES=cluster.url)
            assert cluster.sql("SELECT COUNT(*) FROM eagle_sessions") == "1"
            assert cluster.sql("SELECT total_rows FROM eagle_session_usage") == "1"
