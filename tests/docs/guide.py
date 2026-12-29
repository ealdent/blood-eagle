"""Execute the Markdown tutorial outside the framework workspace."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import os
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep


ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"


def write_example(app):
    guide = (ROOT / "docs/using-blood-eagle.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", guide, re.M | re.S)
    for name, block in zip(("package.blood", "main.blood", "main_tests.blood"), blocks, strict=True):
        (app / name).write_text(block)
    revisions = re.findall(r'rev: "([a-f0-9]{40})"', blocks[0])
    assert len(revisions) == 2 and len(set(revisions)) == 1
    generator = (ROOT / "pkg/generator/model.blood").read_text()
    assert f'REVISION: str = "{revisions[0]}"' in generator, "the tutorial and generator pin different packages"
    workspace = (ROOT / "workspace.blood").read_text()
    compiler = re.search(r'toolchain: "([^"]+)"', workspace)[1]
    assert f'toolchain: "{compiler}"' in blocks[0], "the tutorial and workspace target different compilers"
    return revisions[0]


def serve(app):
    with socket.socket() as free:
        free.bind((HOST, 0))
        port = free.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port))

    def check(index):
        with closing(HTTPConnection(HOST, port, timeout=10)) as conn:
            method, path, expected = (
                ("GET", "/hello/Ada", 200),
                ("GET", "/missing", 404),
                ("POST", "/hello/Ada", 405),
                ("HEAD", "/hello/Ada", 200),
            )[index % 4]
            conn.request(method, path)
            response = conn.getresponse()
            body = response.read()
            assert response.status == expected, (method, path, response.status, body[:150])
            assert response.getheader("X-Wrapper") == ("greeting" if expected == 200 else None)
            if expected == 200:
                assert body == (b"" if method == "HEAD" else b"Hello, Ada!\n")
                assert int(response.getheader("Content-Length")) == len(b"Hello, Ada!\n")
            return int(response.getheader("X-Request-Id"))

    with subprocess.Popen([app / "hello"], cwd=app, env=env) as server:
        try:
            deadline = monotonic() + 15
            while monotonic() < deadline and server.poll() is None:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(.025)
            else:
                raise AssertionError("guide application failed to start")
            with ThreadPoolExecutor(max_workers=8) as workers:
                assert len(set(workers.map(check, range(64)))) == 64
            server.terminate()
            assert server.wait(timeout=10) == 0
        finally:
            if server.poll() is None:
                server.kill()


def main():
    with TemporaryDirectory() as tmp:
        app = Path(tmp)
        revision = write_example(app)
        subprocess.run(["git", "init", "--quiet"], cwd=app, check=True)
        for command in (["pkg", "lock"], ["check"], ["test"], ["build", "hello.main", "-o", "./hello"]):
            subprocess.run(["blood", *command], cwd=app, timeout=900, check=True)
        assert revision in (app / "package.lock").read_text()
        serve(app)
    print("Guide passed at", revision, "with 64 independent requests and a clean shutdown")


if __name__ == "__main__":
    main()
