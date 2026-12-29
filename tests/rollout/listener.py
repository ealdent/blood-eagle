"""Exercise readiness, live routing and shutdown over real persistent HTTP."""
import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import select
import signal
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


def status(server, name, revision, ready=True, *, local=False):
    assert select.select([server.stdout], [], [], 5)[0], "no server status"
    line = server.stdout.readline()
    assert line, f"listener quit during reload ({server.poll()})"
    snapshot = json.loads(line)
    assert snapshot["listening"] and (snapshot["port"] == 0 if local else snapshot["port"] > 0), snapshot
    assert not snapshot["done"] and not snapshot["stopping"] and not snapshot["changing"], snapshot
    assert snapshot["ready"] == ready and snapshot["profile"] == name, snapshot
    assert snapshot["applied"] == snapshot["requested"] == revision, snapshot
    return snapshot["port"]


def request(connection, path, body=None):
    connection.request("GET" if body is None else "POST", path, body)
    response = connection.getresponse()
    return response.status, response.read(), response.headers


class LocalConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=5)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.path))


def run(server, address=None, context=None):
    def snapshot(name, revision, ready=True):
        return status(server, name, revision, ready, local=address is not None)

    port = snapshot("online", 0)

    def connect():
        if address is not None:
            return LocalConnection(address)
        if context is not None:
            return http.client.HTTPSConnection("localhost", port, context=context, timeout=15)
        return http.client.HTTPConnection("127.0.0.1", port, timeout=5)

    def fresh(path, body=None):
        sock = connect()
        try:
            return request(sock, path, body)
        finally:
            sock.close()

    def report_started():
        until = time.monotonic() + 3
        while time.monotonic() < until:
            if request(client, "/books")[2]["X-Report"] == "active":
                return
            time.sleep(0.005)
        raise AssertionError("report never started")

    client = connect()
    assert request(client, "/ready")[:2] == (200, b"ready")
    original = client.sock
    if context is not None:
        assert original.version() == "TLSv1.3" and original.selected_alpn_protocol() == "http/1.1"
    server.send_signal(signal.SIGUSR1)
    assert snapshot("online", 0, False) == port
    assert request(client, "/ready")[0] == 503
    assert request(client, "/books")[0] == 200
    assert fresh("/books", b"normal body")[0] == 201
    server.send_signal(signal.SIGUSR2)
    snapshot("online", 0)
    assert request(client, "/ready")[0] == 200
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(fresh, "/report")
        report_started()
        # One POST is queued behind the report. The other has to overflow.
        attempts = [pool.submit(fresh, "/books", b"edit") for _ in range(2)]
        done, pending = concurrent.futures.wait(attempts, timeout=3,
                                                return_when=concurrent.futures.FIRST_COMPLETED)
        assert len(done) == len(pending) == 1 and not first.done()
        refused = done.pop().result()
        assert refused[0] == 503 and refused[2]["Retry-After"] == "1", refused
        server.send_signal(signal.SIGHUP)
        snapshot("maintenance", 1)
        paused = request(client, "/books", b"edit")
        assert paused[:2] == (503, b"maintenance") and paused[2]["Retry-After"] == "60"
        assert request(client, "/report")[0] == 404
        assert client.sock is original and not first.done()
        assert fresh("/books", b"normal body")[0] == 413
        assert first.result()[:2] == (200, b"report")
        assert pending.pop().result()[:2] == (201, b"created")
        # Existing connections pick up the next match policy each time.
        for revision in range(2, 9):
            online = revision % 2 == 0
            server.send_signal(signal.SIGHUP)
            snapshot("online" if online else "maintenance", revision)
            assert request(client, "/books", b"x")[0] == (201 if online else 503)
            assert client.sock is original
        assert request(client, "/books", b"normal body")[0] == 201
        last = pool.submit(fresh, "/report")
        report_started()
        server.terminate()
        assert last.result()[:2] == (200, b"report")
    assert server.wait(timeout=5) == 0
    client.close()


def environment():
    env = dict(os.environ, BLOOD_PORT="0")
    for key in ("BLOOD_ROLLOUT_SOCKET", "BLOOD_TLS_CERT", "BLOOD_TLS_KEY"):
        env.pop(key, None)
    return env


def exercise(address=None, pair=None):
    env = environment()
    context = None
    if pair is not None:
        cert, key = pair
        context = ssl.create_default_context(cafile=str(cert))
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.set_alpn_protocols(["http/1.1"])
        env.update(BLOOD_TLS_CERT=str(cert), BLOOD_TLS_KEY=str(key), BLOOD_ROLLOUT_DELAY_MS="1800")
    if address is not None:
        env["BLOOD_ROLLOUT_SOCKET"] = str(address)
    with subprocess.Popen([sys.argv[1]], env=env, stdout=subprocess.PIPE) as service:
        try:
            run(service, address, context)
        finally:
            if service.poll() is None:
                service.kill()
    if address is not None:
        assert address.is_socket(), "the application owns cleanup of the path"


def secure(root):
    cert = root / "localhost.pem"
    key = root / "localhost.key"
    other = root / "wrong.key"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-nodes", "-sha256", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
        "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "keyUsage=critical,digitalSignature",
        "-addext", "extendedKeyUsage=serverAuth",
        "-days", "1", "-keyout", key, "-out", cert,
    ], check=True, timeout=15, stderr=subprocess.PIPE)
    subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                    "-out", other], check=True, timeout=15, stderr=subprocess.PIPE)
    mixed = dict(BLOOD_ROLLOUT_SOCKET=str(root / "unused.sock"), BLOOD_TLS_CERT=str(cert), BLOOD_TLS_KEY=str(key))
    for env in [dict(BLOOD_TLS_CERT=str(cert)), dict(BLOOD_TLS_KEY=str(key)),
                dict(BLOOD_TLS_CERT=str(cert), BLOOD_TLS_KEY=str(other)), mixed]:
        failed = subprocess.run([sys.argv[1]], env={**environment(), **env}, timeout=10, capture_output=True)
        assert failed.returncode == 2 and not failed.stdout, failed.returncode
        assert str(root).encode() not in failed.stderr and b"PRIVATE KEY" not in failed.stderr
    assert not (root / "unused.sock").exists()
    exercise(pair=(cert, key))


if __name__ == "__main__":
    exercise()
    with TemporaryDirectory() as folder:
        local = Path(folder) / "books.sock"
        local.write_text("existing entry")
        refused = subprocess.run([sys.argv[1]], env=dict(environment(), BLOOD_ROLLOUT_SOCKET=str(local)),
                                 capture_output=True, timeout=5)
        assert refused.returncode and local.read_text() == "existing entry"
        local.unlink()
        exercise(local)
        secure(Path(folder))
    print("Checked readiness, overload, queued work, route changes and drain on TCP, Unix and TLS listeners")
