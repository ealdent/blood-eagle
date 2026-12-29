"""Exercise the file reader pool through an actual HTTP/1 listener."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.client import HTTPResponse, IncompleteRead
from pathlib import Path
import shutil
import socket
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

sys.dont_write_bytecode = True
from listener import SITE, invoke, request, server

DATA = bytes(range(256)) * (17 * 4096) + b"last"
RANGE = {"Range": "bytes=0-7"}


@contextmanager
def paused(port):
    with socket.socket() as client:
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        client.settimeout(8)
        client.connect(("127.0.0.1", port))
        client.sendall(b"GET /archive HTTP/1.1\r\nHost: localhost\r\n\r\n")
        with HTTPResponse(client) as response:
            response.begin()
            assert response.status == 200 and response.chunked
            assert response.read(1) == DATA[:1]
            yield response


def ready(port, timeout=5):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        status, _, body = request(port, "/archive", RANGE)
        if status == 206:
            assert body == DATA[:8]
            return
        assert status == 503, status
        sleep(0.04)
    raise AssertionError("file reader did not become available")


def exercise(port, file):
    assert request(port, "/archive")[0] == 404
    file.write_bytes(b"")
    assert request(port, "/archive")[2] == b""
    file.write_bytes(DATA)
    status, headers, body = request(port, "/archive", timeout=12)
    assert status == 200 and body == DATA
    assert headers["Transfer-Encoding"] == "chunked" and "Content-Length" not in headers
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"].startswith('attachment; filename="archive.bin"')
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Accept-Ranges"] == "bytes" and headers["Cache-Control"] == "private, no-cache"
    etag = headers["ETag"]
    status, head, body = request(port, "/archive", method="HEAD")
    assert status == 200 and int(head["Content-Length"]) == len(DATA) and not body
    assert head["ETag"] == etag and head["Content-Disposition"] == headers["Content-Disposition"]
    assert request(port, "/archive", {"If-None-Match": etag})[0] == 304
    status, headers, body = request(port, "/archive", {"Range": "bytes=3-65539"})
    assert status == 206 and body == DATA[3:65540]
    assert headers["Content-Range"] == f"bytes 3-65539/{len(DATA)}"
    assert headers["ETag"] == etag and headers["Transfer-Encoding"] == "chunked"
    assert request(port, "/archive", {"Range": "bytes=91234567-"})[0] == 416
    # Refuse a selection one byte over budget without reading it.
    with file.open("r+b") as handle:
        handle.truncate(67108865)
        assert request(port, "/archive")[0] == 413
        assert request(port, "/archive", method="HEAD")[0] == 413
        ready(port)
        handle.truncate(len(DATA))

    with paused(port):
        with paused(port):
            status, headers, _ = request(port, "/archive", RANGE)
            assert status == 503 and headers["Retry-After"] == "1"
            assert headers["Cache-Control"] == "no-store"
            assert request(port, "/archive", method="HEAD")[0] == 200
            assert request(port, "/report.csv?rows=1")[0] == 200
            with ThreadPoolExecutor(4) as pool:
                assert all(r[0] == 200 for r in pool.map(request, [port] * 16))
        # The other reader remains stalled while its peer is recycled.
        ready(port)
    ready(port)

    # A premature EOF after headers have been sent must not get a successful terminator.
    with paused(port) as res:
        with file.open("r+b") as handle:
            handle.truncate(0)
        try:
            res.read()
        except IncompleteRead as failure:
            assert len(failure.partial) < len(DATA) - 1
        else:
            raise AssertionError("truncated file appeared to transfer successfully")
    file.write_bytes(DATA)
    ready(port)

    # The client keeps both sockets open. Queued file blocks have an
    # independent shorter idle timer than the socket write deadline.
    with paused(port), paused(port):
        assert request(port, "/archive", RANGE)[0] == 503
        ready(port, 4.8)
    for _ in range(12):
        with paused(port):
            pass
        ready(port)


def main(binary):
    with TemporaryDirectory() as folder:
        root = Path(folder) / "public"
        shutil.copytree(SITE, root)
        invoke(binary, root, "digest")
        # Stop the server while a reader is parked behind a full socket.
        with ExitStack() as stack:
            with server(binary, root) as port:
                exercise(port, root / "archive.bin")
                stack.enter_context(paused(port))
    print("File bytes, ranges, admission, cancellation, early EOF, idle expiry and shutdown passed.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/streaming")
