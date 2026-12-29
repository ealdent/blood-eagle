"""Verify live settings, in-flight snapshots and route changes on a real listener."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

sys.dont_write_bytecode = True
from listener import request, status


BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/rollout").resolve()
HOST = "127.0.0.1"
SECRET = b"unprinted-diagnostic-marker"
INVALID = [b"", b"title=Two\ntitle=Titles\n", b"\xff", b"title=\n", b"report=a\x00b", b"x" * 4097,
           b"missing delimiter", b"unexpected=" + SECRET, b"profile=other", b"title=" + b"x" * 121]


def publish(path, data):
    path.with_suffix(".tmp").write_bytes(data)
    path.with_suffix(".tmp").replace(path)


def report(port):
    with closing(HTTPConnection(HOST, port, timeout=5)) as client:
        return request(client, "/report")


def visible(client, expected, generation):
    for _ in range(2):
        code, body, headers = request(client, "/about")
        assert code == 200 and "application/json" in headers["Content-Type"]
        assert json.loads(body) == expected
        assert headers["Cache-Control"] == "no-store"
    code, body, headers = request(client, "/books")
    assert code == 200 and body.decode() == expected["title"]
    assert headers["X-Settings-Generation"] == str(generation)


def exercise(path, env):
    previous = {"title": "Old", "report": "First", "delay_ms": 1400}
    updated = {"title": "New", "report": "Second", "delay_ms": 1400}
    publish(path, b"title=Old\nreport=First\ndelay_ms=25\n")
    with subprocess.Popen([BINARY], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        try:
            port = status(server, "online", 0)
            with closing(HTTPConnection(HOST, port, timeout=5)) as client, ThreadPoolExecutor(1) as pool:
                visible(client, previous, 1)
                original = client.sock
                first = pool.submit(report, port)
                until = monotonic() + 4
                while request(client, "/books")[2]["X-Report"] != "active":
                    assert monotonic() < until, "report never entered its handler"
                    sleep(.005)
                publish(path, b"title=New\nreport=Second\nprofile=maintenance\n")
                server.send_signal(signal.SIGHUP)
                assert status(server, "maintenance", 1) == port
                visible(client, updated, 2)
                assert request(client, "/report")[0] == 404
                assert request(client, "/books", b"x")[0] == 503
                assert not first.done()
                code, body, headers = first.result(timeout=5)
                assert (code, body, headers["X-Settings-Generation"]) == (200, b"First", "1")
                for bad in [None, *INVALID]:
                    if bad is None:
                        path.rename(path.with_suffix(".old"))
                    else:
                        publish(path, bad)
                    server.send_signal(signal.SIGHUP)
                    assert status(server, "maintenance", 1) == port
                    visible(client, updated, 2)
                # Removed keys return to defaults. Explicit process settings still win.
                publish(path, "title=North = 北\ndelay_ms=10\n".encode())
                server.send_signal(signal.SIGHUP)
                assert status(server, "online", 2) == port
                visible(client, {"title": "North = 北", "report": "report", "delay_ms": 1400}, 3)
                assert client.sock is original
                assert request(client, "/books", b"x")[0] == 201
            server.terminate()
            assert server.wait(timeout=6) == 0
            output = server.stderr.read()
            assert SECRET not in output and output.count(b"Invalid rollout") == len(INVALID) + 1
            assert output.count(b"Published display generation") == 2
        finally:
            if server.poll() is None:
                server.kill()


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        path = Path(root) / "settings.txt"
        env = dict(os.environ, BLOOD_PORT="0", BLOOD_ROLLOUT_FILE=str(path))
        env.pop("BLOOD_ROLLOUT_DELAY_MS", None)
        for bad in [*INVALID, b"delay_ms=0", b"delay_ms=2001"]:
            publish(path, bad)
            result = subprocess.run([BINARY], env=env, timeout=5, capture_output=True)
            assert result.returncode == 2 and SECRET not in result.stderr + result.stdout
        publish(path, b"profile=maintenance\n")
        with subprocess.Popen([BINARY], env=env, stdout=subprocess.PIPE) as server:
            try:
                port = status(server, "maintenance", 0)
                with closing(HTTPConnection(HOST, port, timeout=5)) as client:
                    visible(client, {"title": "books", "report": "report", "delay_ms": 900}, 1)
                    assert request(client, "/books", b"x")[0] == 503
                server.terminate()
                assert server.wait(timeout=6) == 0
            finally:
                if server.poll() is None:
                    server.kill()
        exercise(path, dict(env, BLOOD_ROLLOUT_DELAY_MS="1400"))
    print("Existing sockets, in-flight snapshots, precedence, rejected files and cache invalidation passed.")
