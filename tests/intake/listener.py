"""Exercise bounded multipart and opaque uploads against a compiled listener."""

from contextlib import contextmanager
from http.client import HTTPConnection
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic, sleep

HOST = "127.0.0.1"
TOKEN = secrets.token_urlsafe()
AUTH = "Bearer " + TOKEN
FORM_TYPE = 'multipart/form-data; boundary="files"'
START = (
    b"--files\r\nContent-Disposition: form-data; name=title\r\n\r\nDraft\r\n"
    b'--files\r\nContent-Disposition: form-data; name=doc; filename="../part;one"\r\n'
    b"Content-Type: application/octet-stream\r\n\r\n"
)
END = (
    b"\r\n--files\r\nContent-Disposition: form-data; name=doc; filename=empty\r\n"
    b"\r\n\r\n--files--\r\n"
)
HEALTH = b"GET /health HTTP/1.1\r\nHost: local\r\nConnection: close\r\n\r\n"


def request(port, method, path, body=None, *, form=False, expected=200, **options):
    conn = HTTPConnection(HOST, port, timeout=10)
    headers = {"Authorization": AUTH, **options}
    if form:
        headers["Content-Type"] = FORM_TYPE
    try:
        conn.request(method, path, body, headers)
        res = conn.getresponse()
        data = res.read()
        assert res.status == expected, (method, path, res.status, data[:256])
        return data, res.headers
    finally:
        conn.close()


def health(port):
    data, headers = request(port, "GET", "/health")
    assert data == b"ok" and int(headers["X-Cleanup-Errors"]) == 0
    return headers


def until(condition, seconds=5):
    stop = monotonic() + seconds
    while not condition():
        if monotonic() >= stop:
            raise AssertionError("condition timed out")
        sleep(.005)


@contextmanager
def running(binary, *, threads=4, writers=2, timeout=5000, response=5000, delay=0, compare=False, read=65536):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    with TemporaryDirectory() as d, TemporaryFile(mode="w+") as log:
        root = Path(d)
        env = dict(os.environ, BLOOD_BUFFERED_COMPARE="1" if compare else "0", BLOOD_UPLOAD_READ_BYTES=str(read),
                   BLOOD_UPLOAD_DIR=d, BLOOD_UPLOAD_TOKEN=TOKEN,
                   BLOOD_PORT=str(port), BLOOD_WRITERS=str(writers), BLOOD_THREADS=str(threads),
                   BLOOD_BODY_MS=str(timeout), BLOOD_RESPONSE_MS=str(response), BLOOD_DELAY_MS=str(delay))
        proc = subprocess.Popen([binary], env=env, stdout=log, stderr=log)
        try:
            def ready():
                assert proc.poll() is None, proc.returncode
                try:
                    health(port)
                    return True
                except ConnectionRefusedError:
                    return False

            until(ready, 10)
            yield port, proc, root
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            if proc.returncode:
                log.seek(0)
                raise AssertionError((proc.returncode, log.read()[-3000:]))
            assert not list(root.iterdir()), list(root.iterdir())


class Wire:
    def __init__(self, port):
        self.sock = socket.create_connection((HOST, port), timeout=8)
        self.stream = self.sock.makefile("rb")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stream.close()
        self.sock.close()

    def head(self, size, *, path="/forms/inbox", auth=AUTH, form=True, more="", expect=True):
        method = "POST" if path.startswith(("/forms/", "/buffered/")) else "PUT"
        host = f"{method} {path} HTTP/1.1\r\nHost: local\r\nAuthorization: {auth}\r\n"
        measure = "Transfer-Encoding: chunked" if size is None else f"Content-Length: {size}"
        media = f"Content-Type: {FORM_TYPE}\r\n" if form else ""
        wait = "Expect: 100-continue\r\n" if expect else ""
        self.sock.sendall(f"{host}{wait}{media}{measure}\r\n{more}\r\n".encode())

    def read(self, code):
        status = self.stream.readline(8192)
        assert status.startswith(f"HTTP/1.1 {code} ".encode()), (code, status)
        headers = {}
        while (line := self.stream.readline(8192)) != b"\r\n":
            name, sep, value = line.partition(b":")
            assert sep, line
            headers[name.lower()] = value.strip()
        size = int(headers.get(b"content-length", 0))
        assert 0 <= size <= 4096
        data = self.stream.read(size)
        assert len(data) == size
        return data, headers


def chunk(data):
    return f"{len(data):x};test=value\r\n".encode() + data + b"\r\n"


def check_forms(port, root):
    value = b"\x00\xff\r\n--files--x\xaa\xbb"
    form = START + value + END
    expected = f"inbox/Draft/2/{len(value)}".encode()
    assert request(port, "POST", "/forms/inbox", form, form=True, expected=201)[0] == expected
    for data in (b"", b"\x00\xffabc\r\n", bytes(range(32))):
        assert request(port, "PUT", "/small", data)[0] == data
    assert request(port, "POST", "/buffer", value)[0] == value
    request(port, "POST", "/buffer", b"x" * 4097, expected=413)
    request(port, "POST", "/forms/inbox", form, expected=415)
    request(port, "POST", "/forms/inbox", START + b"unfinished", form=True, expected=400)
    request(port, "POST", "/forms/inbox", form.replace(b"Draft", b"D" * 513), form=True, expected=413)
    with Wire(port) as wire:
        wire.head(None)
        wire.read(100)
        for part in (form[:1], form[1:37], form[37:len(START) + 2], form[len(START) + 2:-1], form[-1:]):
            wire.sock.sendall(chunk(part))
        wire.sock.sendall(b"0\r\nCheck: ok\r\n\r\n" + HEALTH)
        assert wire.read(201)[0] == expected
        assert wire.read(200)[0] == b"ok"
    with Wire(port) as wire:
        wire.head(5, path="/small", form=False)
        wire.read(100)
        wire.sock.sendall(b"first")
        assert wire.read(200)[0] == b"first"
        wire.head(3, path="/small", form=False, expect=False)
        wire.sock.sendall(b"end" + HEALTH)
        assert wire.read(200)[0] == b"end"
    assert not list(root.iterdir())


def check_admission(port, root):
    for size, status, options in [
        (9, 403, dict(auth="Bearer invalid")), (12, 415, dict(form=False)),
        (67_108_865, 413, {}), (33, 413, dict(path="/small")),
    ]:
        with Wire(port) as wire:
            wire.head(size, **options)
            assert wire.read(status)[1].get(b"connection", b"").lower() == b"close"
    for payload, status in [(b"21\r\n", 413), (b"x\r\n", 400),
                            (b"1\r\na\r\n0\r\nBroken\r\n\r\n", 400)]:
        with Wire(port) as wire:
            wire.head(None, path="/small", form=False)
            wire.read(100)
            wire.sock.sendall(payload)
            wire.read(status)
        # A framing refusal cancels the writer asynchronously. Test each
        # malformed body with a free slot. check_pressure covers saturation.
        until(lambda: health(port)["X-Active"] == "0" and not list(root.iterdir()))


def check_pressure(port, root):
    data = bytes(range(256)) * 4096
    with Wire(port) as first:
        first.head(len(START) + len(data) + len(END))
        first.read(100)
        first.sock.sendall(START + data)
        until(lambda: any(p.stat().st_size == len(data) for p in root.iterdir()))
        assert next(root.iterdir()).read_bytes() == data
        with Wire(port) as slow:
            slow.head(None, path="/files/next", form=False)
            slow.read(100)
            slow.sock.sendall(chunk(b"another"))
            with Wire(port) as excess:
                excess.head(12)
                assert excess.read(503)[1][b"retry-after"] == b"1"
            for _ in range(12):
                h = health(port)
                assert h["X-Active"] == h["X-High-Water"] == "2"
            first.sock.sendall(END)
            assert first.read(201)[0] == f"inbox/Draft/2/{len(data)}".encode()
            assert request(port, "PUT", "/small", data[:31])[0] == data[:31]
    until(lambda: not list(root.iterdir()) and health(port)["X-Active"] == "0")
    assert int(health(port)["X-Cancelled"]) >= 1


def check_deadlines(binary):
    # The health probe is an ordinary worker request with the same reply
    # limit. Give it room to run on a busy host while the deliberately
    # delayed writer stays active well beyond its own 504.
    with running(binary, writers=1, timeout=1000, response=1500, delay=3500) as (port, proc, root):
        with Wire(port) as wire:
            wire.head(400)
            wire.read(100)
            wire.sock.sendall(START + b"a")
            wire.read(408)
        until(lambda: health(port)["X-Active"] == "0" and not list(root.iterdir()))
        request(port, "PUT", "/files/delayed", b"x", expected=504, **{"X-Delay": "1"})
        assert health(port)["X-Active"] == "1"
        until(lambda: health(port)["X-Active"] == "0" and not list(root.iterdir()))
        assert request(port, "PUT", "/small", b"another")[0] == b"another"
        with Wire(port) as wire:
            wire.head(10000)
            wire.read(100)
            wire.sock.sendall(START + b"a")
            until(lambda: any(root.iterdir()))
            proc.terminate()
            assert proc.wait(8) == 0
            assert not list(root.iterdir())


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve()
    for threads in (1, 4):
        with running(binary, threads=threads) as (port, _, root):
            check_forms(port, root)
            check_admission(port, root)
            check_pressure(port, root)
            print(f"Upload framing, early storage, isolation, saturation and recovery passed with {threads} thread(s).")
    check_deadlines(binary)
    print("Upload, response and shutdown deadlines reclaimed staged files.")
