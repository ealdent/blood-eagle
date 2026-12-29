"""Use OS clients against the same inline and pooled routes on three listeners."""

from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/transports").resolve()


class LocalConnection(http.client.HTTPConnection):
    def __init__(self, address):
        super().__init__("localhost", timeout=10)
        self.address = str(address)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.address)


@contextmanager
def run(transport, *args):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    with subprocess.Popen([BINARY, transport, *args], env=dict(os.environ, BLOOD_PORT=str(port))) as proc:
        try:
            timeout = monotonic() + 15
            while monotonic() < timeout and proc.poll() is None:
                if transport == "unix":
                    if args[0].is_socket():
                        break
                else:
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=1):
                            break
                    except ConnectionRefusedError:
                        pass
                sleep(0.05)
            else:
                raise AssertionError(f"{transport} failed to start, exit {proc.poll()}")
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                assert proc.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def exercise(conn, tls=False):
    try:
        ids = []
        for method, path, status, body in [
            ("GET", "/health", 204, b""),
            ("GET", "/echo/hello", 200, b"hello"),
            ("POST", "/echo/word", 405, None),
            ("GET", "/missing", 404, None),
            ("GET", "/echo/again", 200, b"again"),
        ]:
            conn.request(method, path)
            response = conn.getresponse()
            received = response.read()
            assert response.status == status, (response.status, received[:256])
            if body is not None:
                assert received == body
            ids.append(int(response.getheader("X-Request-Id")))
            if tls and path == "/health":
                assert conn.sock.version() == "TLSv1.3"
                assert conn.sock.selected_alpn_protocol() == "http/1.1"
        assert ids == list(range(1, 6))
    finally:
        conn.close()


def redirects():
    for bad in ("http://example.test", "https://example.test/path"):
        assert subprocess.run([BINARY, "redirect", bad], timeout=10).returncode == 2
    with run("redirect", "https://books.example:4443") as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            for method, path, expected in [
                ("GET", "/echo/hello?tag=a%20b&tag=2", 301), ("HEAD", "/health", 301),
                ("POST", "/echo/word", 307), ("GET", "/missing", 301),
            ]:
                conn.request(method, path, headers={"Host": "other.test", "X-Forwarded-Proto": "https"})
                res = conn.getresponse()
                assert res.read() == b"" and res.status == expected
                assert res.getheader("Location") == "https://books.example:4443" + path
                assert not res.getheader("Strict-Transport-Security")
        finally:
            conn.close()


def error_views():
    with run("errors") as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            for method, path, accept, status in (
                ("GET", "/sensitive?q=private", "text/html", 404),
                ("POST", "/echo/book", "application/json", 405),
                ("HEAD", "/unavailable", "text/html", 503),
                ("GET", "/unavailable", "application/json", 503),
            ):
                conn.request(method, path, headers={"Accept": accept})
                response = conn.getresponse()
                body = response.read()
                assert response.status == status and response.getheader("X-Request-ID")
                assert response.getheader("Content-Type", "").startswith(accept)
                assert response.getheader("Cache-Control") == "no-store"
                assert response.getheader("Vary") == "Accept"
                assert b"sensitive" not in body and b"private" not in body
                if status == 405:
                    assert "GET" in response.getheader("Allow", "")
                if status == 503:
                    assert response.getheader("Retry-After") == "10"
                if method == "HEAD":
                    assert body == b"" and int(response.getheader("Content-Length")) > 0
                elif accept == "application/json":
                    assert json.loads(body)
                else:
                    assert b"404" in body and b"<html" in body
            conn.request("GET", "/echo/healthy")
            assert conn.getresponse().read() == b"healthy"
        finally:
            conn.close()


def uploads():
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "files"
        root.mkdir(mode=0o700)
        boundary = b"eagle-test"

        def file_part(name, value):
            return (b"--" + boundary + b'\r\nContent-Disposition: form-data; name="' + name +
                    b'"; filename="../submitted"\r\n'
                    b'Content-Type: application/octet-stream\r\n\r\n' + value + b"\r\n")

        end = b"--" + boundary + b"--\r\n"
        content_type = "multipart/form-data; boundary=eagle-test"
        valid = file_part(b"file", b"\x00\xffA") + end
        empty = file_part(b"file", b"") + end
        exact = file_part(b"file", b"x" * 32768) + end
        too_large = file_part(b"file", b"x" * 32769) + end
        two = file_part(b"file", b"ABC") + valid
        with run("uploads", root) as port:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                for payload, media, status, size in (
                    (valid, content_type, 200, 3),
                    (valid, "application/json", 415, None),
                    (valid[:-4], content_type, 400, None),
                    (empty, content_type, 200, 0),
                    (two, content_type, 400, None),
                    (file_part(b"extra", b"data") + end, content_type, 400, None),
                    (too_large, content_type, 413, None),
                    (exact, content_type, 200, 32768),
                ):
                    conn.request("POST", "/upload", payload, {"Content-Type": media, "Accept": "application/json"})
                    reply = conn.getresponse()
                    body = reply.read()
                    assert reply.status == status, (reply.status, status, body[:250])
                    assert reply.getheader("Content-Type").startswith("application/json")
                    assert str(root).encode() not in body and b"submitted" not in body
                    if size is not None:
                        assert json.loads(body) == {"size": size}
                    assert not list(root.iterdir()) and not (root.parent / "submitted").exists()
                # A failed disk operation must not publish the internal filename.
                root.rmdir()
                conn.request("POST", "/upload", valid, {"Content-Type": content_type})
                reply = conn.getresponse()
                body = reply.read()
                assert reply.status == 500 and str(root).encode() not in body
                assert not list(root.parent.iterdir())
                assert not (root.parent / "submitted").exists()
                root.mkdir(mode=0o700)
                conn.request("GET", "/health")
                reply = conn.getresponse()
                assert reply.status == 204 and reply.read() == b""
            finally:
                conn.close()


def main():
    uploads()
    error_views()
    redirects()
    with run("http") as port:
        exercise(http.client.HTTPConnection("127.0.0.1", port, timeout=10))
    with TemporaryDirectory() as root:
        sock = Path(root) / "endpoint.sock"
        with run("unix", sock):
            exercise(LocalConnection(sock))
        cert, key = Path(root) / "cert.pem", Path(root) / "key.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-sha256", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
            "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "keyUsage=critical,digitalSignature",
            "-addext", "extendedKeyUsage=serverAuth",
            "-days", "1", "-keyout", key, "-out", cert,
        ], check=True, timeout=15, stderr=subprocess.PIPE)
        invalid = subprocess.run([BINARY, "https", cert, cert], capture_output=True, timeout=10)
        assert invalid.returncode == 2 and b"could not load" in invalid.stderr.lower()
        context = ssl.create_default_context(cafile=str(cert))
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.set_alpn_protocols(["http/1.1"])
        with run("https", cert, key) as port:
            exercise(http.client.HTTPSConnection("localhost", port=port, context=context, timeout=20), tls=True)
        with run("https", cert, key, "--hsts") as port:
            conn = http.client.HTTPSConnection("localhost", port=port, context=context, timeout=20)
            try:
                for path, expected in (("/health", 204), ("/echo/message", 200), ("/missing", 404)):
                    conn.request("GET", path)
                    res = conn.getresponse()
                    res.read()
                    assert res.status == expected
                    assert res.getheader("Strict-Transport-Security") == "max-age=60"
            finally:
                conn.close()
    print("Passed uploads, negotiated errors, TCP, Unix socket, HTTPS redirects and verified TLS 1.3 with optional HSTS.")


if __name__ == "__main__":
    main()
