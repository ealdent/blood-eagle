"""Exercise a published framework from an independent generated project."""

import base64
from contextlib import contextmanager
from http.client import HTTPConnection
import gzip
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


EAGLE = Path(sys.argv[1] if len(sys.argv) > 1 else "build/eagle").resolve()
HOST = "127.0.0.1"


def command(cwd, *args, code=0, combined=False, **env):
    # Compiling an entire app (including native tests) can take over 20 min on shared CPUs.
    timeout = 3600 if len(args) > 1 and args[1] in ("build", "release", "test") else 1200
    with subprocess.Popen(
        args, cwd=cwd, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if combined else subprocess.PIPE,
        env={**os.environ, **env}, start_new_session=True,
    ) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # The CLI may have launched a compiler that still owns our output pipes.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise
    if proc.returncode != code:
        # Never write a secret value to the test log.
        if "gen.secret" in args:
            raise AssertionError("secret generator exited unexpectedly")
        raise AssertionError(f"{args!r} returned {proc.returncode}\n{out}\n{err or ''}")
    return out


def eagle(cwd, *args, **options):
    return command(cwd, EAGLE, *args, **options)


def describe(cwd, *args, **options):
    return json.loads(eagle(cwd, *args, **options))


@contextmanager
def listener(cwd, binary, *, via_cli=False, **env):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    settings = {**os.environ, "BLOOD_PORT": str(port), **env}
    args = [EAGLE, "server", "--app", binary] if via_cli else [binary, "serve"]
    with subprocess.Popen(args, cwd=cwd, env=settings) as proc:
        try:
            until = monotonic() + 10
            while proc.poll() is None and monotonic() < until:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(0.01)
            else:
                raise RuntimeError("generated server did not start")
            yield port
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                assert proc.wait(timeout=10) == 0
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def request(port, method, path, body=None, headers=None, *, timeout=5):
    conn = HTTPConnection(HOST, port, timeout=timeout)
    try:
        conn.request(method, path, body, headers or {})
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    finally:
        conn.close()


def cli(root):
    assert "eagle new" in eagle(root, "help")
    eagle(root, "new", "../outside", code=2)
    eagle(root, "new", "bad", "--rev", "main", code=2)
    eagle(root, "new", "bad", "--member", "--workspace", code=2)
    eagle(root, "new", "bad", "--library", "--no-welcome", code=2)
    eagle(root, "new", "bad", "--no-welcome", "--no-welcome", code=2)
    eagle(root, "new", "bare", "--no-welcome")
    bare = root / "bare"
    assert "welcome" not in json.loads((bare / "eagle.json").read_text())
    assert "views" not in (bare / "package.blood").read_text()
    assert "views." not in (bare / "app.blood").read_text()
    eagle(root, "gen.secret", "31", code=2)
    first = eagle(root, "gen.secret")
    second = eagle(root, "gen.secret")
    assert re.fullmatch(r"[-A-Za-z0-9_]{64}\n", first) and first != second
    for size in (32, 33, 34, 43, 64, 4096):
        text = eagle(root, "gen.secret", str(size)).strip()
        assert len(text) == size
        if size % 4 != 1:
            result = base64.urlsafe_b64decode(text + "=" * (-size % 4))
            assert base64.urlsafe_b64encode(result).decode().rstrip("=") == text
    listing = eagle(root, "new", "desk", "--workspace", "--dry-run")
    assert "desk/apps/desk/registry.blood" in listing and not (root / "desk").exists()
    eagle(root, "new", "desk", "--member")
    assert ".Git" not in (root / "desk/package.blood").read_text()
    (root / "desk/main.blood").write_text("custom content\n")
    eagle(root, "new", "desk", code=2)
    assert (root / "desk/main.blood").read_text() == "custom content\n"


def retrofit_links(root):
    for version, flags in [(1, []), (2, ["--typed"])]:
        name = f"archive_v{version}"
        eagle(root, "new", name, "--no-welcome", *flags)
        project = root / name
        eagle(project, "gen.resource", "Library", "Book", "books", "title")
        # Model an older manifest, keeping the reference output separately.
        manifest = project / "eagle.json"
        original = json.loads(manifest.read_bytes())
        assert original["format"] == version
        original.pop("runtime")
        before = json.loads(json.dumps(original))
        for feature in before["features"]:
            if feature["kind"] in ("json", "html"):
                feature["options"] = []
        manifest.write_text(json.dumps(before, indent=2) + "\n")
        saved = root / f"reference_{version}"
        saved.mkdir()
        for source in sorted(project.glob("*_links*.blood")):
            source.rename(saved / source.name)
        assert len(list(saved.iterdir())) == 4
        (project / "books_html.blood").write_text("// application customizations\n")
        unchanged = {file: file.read_bytes() for file in project.iterdir() if file.is_file() and file != manifest}
        collision = project / "books_html_links_tests.blood"
        collision.write_text("// existing file\n")
        eagle(project, "gen.links", "Book", code=2)
        assert collision.read_text() == "// existing file\n"
        assert not (project / "books_json_links.blood").exists() and json.loads(manifest.read_bytes()) == before
        collision.rename(saved / "collision.saved")
        preview = eagle(project, "gen.links", "Book", "--dry-run")
        assert "books_json_links.blood" in preview and "books_html_links.blood" in preview
        assert not collision.exists() and json.loads(manifest.read_bytes()) == before
        eagle(project, "gen.links", "Book")
        assert json.loads(manifest.read_bytes()) == original
        assert all(file.read_bytes() == content for file, content in unchanged.items())
        for source in saved.glob("*.blood"):
            assert source.read_bytes() == (project / source.name).read_bytes()
        eagle(project, "gen.links", "Book", code=2)


def welcome(port, name, source):
    browser = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    status, headers, body = request(port, "GET", "/", headers=browser)
    assert status == 200
    assert set(headers.get_all("Vary")) == {"Accept", "Accept-Encoding"}
    assert headers["Content-Type"].startswith("text/html") and headers["X-Content-Type-Options"] == "nosniff"
    assert source.encode() in body and name.encode() in body and b'<svg class="be-voyage"' in body
    assert b'<svg class="be-eagle"' in body and b"<script" not in body
    original_tag = headers["ETag"]
    assert original_tag and headers["Cache-Control"] == "no-cache"
    status, headers, head = request(port, "HEAD", "/", headers=browser)
    assert status == 200 and not head and headers["Content-Type"].startswith("text/html")
    assert int(headers["Content-Length"]) == len(body) and headers["ETag"] == original_tag

    compressed = {**browser, "Accept-Encoding": "br, gzip"}
    status, headers, smaller = request(port, "GET", "/", headers={**compressed, "If-None-Match": original_tag})
    assert status == 200 and headers["Content-Encoding"] == "gzip"
    assert len(smaller) < len(body) and gzip.decompress(smaller) == body
    tag = headers["ETag"]
    assert tag and tag != original_tag
    status, headers, head = request(port, "HEAD", "/", headers=compressed)
    assert status == 200 and not head and int(headers["Content-Length"]) == len(smaller)
    assert headers["Content-Encoding"] == "gzip" and headers["ETag"] == tag
    for sent, etag in ((browser, original_tag), (compressed, tag)):
        status, headers, unchanged = request(port, "GET", "/", headers={**sent, "If-None-Match": etag})
        assert status == 304 and not unchanged and headers["ETag"] == etag
        assert set(headers.get_all("Vary")) == {"Accept", "Accept-Encoding"}
    assert request(port, "GET", "/", headers={**browser, "Accept-Encoding": "*;q=0"})[0] == 406
    for method, path, expected in (("GET", "/secret-name", 404), ("POST", "/health", 405)):
        status, headers, body = request(port, method, path, headers=browser)
        assert status == expected and headers["Vary"] == "Accept"
        assert headers["Cache-Control"] == "no-store" and b"secret-name" not in body
        assert b"be-voyage" in body and b'<script' not in body
        if status == 405:
            assert headers["Allow"] == "GET, HEAD"
    status, _, body = request(port, "GET", "/missing", headers={"Accept": "application/json"})
    assert status == 404 and json.loads(body)["code"] == "not_found"
    if os.environ.get("EAGLE_BROWSER") == "1":
        subprocess.run(["node", Path(__file__).with_name("welcome.mjs"), str(port), name, source],
                       check=True, timeout=120)


def check_budget(report, cfg):
    """Reconcile the reported HTTP capacity with the application's validated settings."""
    def pair(workers, slots):
        return {"workers": workers, "max_in_flight": slots}

    total = pair(cfg["workers"], cfg["max_in_flight"])
    reserved = pair(cfg["vitals_workers"], cfg["vitals_max_in_flight"]) if "vitals_workers" in cfg else None
    ordinary = {k: total[k] - (reserved[k] if reserved else 0) for k in total}
    per_key = pair(cfg["route_workers"], cfg["route_max_in_flight"]) if "route_workers" in cfg else None
    outside = {k: ordinary[k] - per_key[k] for k in ordinary} if per_key else None
    assert report["http_budget"] == {
        "total": total, "application": ordinary, "vitals": reserved,
        "per_key": per_key, "outside_one_key": outside,
        **({"max_worker_delay_ms": cfg["max_worker_delay_ms"]} if "max_worker_delay_ms" in cfg else {}),
    }
    return report["http_budget"]


def smoke(root, workspace=False):
    layout = ["--workspace"] if workspace else []
    name = "workspace_app" if workspace else "bookshelf"
    project = root / name
    eagle(root, "new", name, *layout)
    pin = re.compile(r'(?m)^\s*toolchain:\s*"([0-9]+\.[0-9]+\.[0-9]+)"')
    expected = pin.findall((Path(__file__).resolve().parents[2] / "workspace.blood").read_text())
    manifest = project / ("workspace.blood" if workspace else "package.blood")
    assert len(expected) == 1 and pin.findall(manifest.read_text()) == expected
    eagle(project, "deps")
    lock = (project / "package.lock").read_text()
    revision = json.loads((project / "eagle.json").read_text())["revision"]
    assert json.loads((project / "eagle.json").read_text())["welcome"] is True
    assert 'path: "pkg/views"' in lock and 'path: "pkg/endpoint/errorview"' in lock
    assert f'commit: "{revision}"' in lock and 'path: "pkg/flow"' in lock
    assert f'ref: "refs/tags/v{expected[0]}"' in lock
    assert 'path: "pkg/http"' in lock and 'path: "pkg/tls/io"' in lock
    eagle(project, "test")
    inventory = describe(project, "routes")
    assert [row["pattern"] for row in inventory] == ["/", "/health"]
    binary = project / "build" / name
    app = ["--app", binary]
    cfg = describe(project, "config", *app, BLOOD_PORT="4182", BLOOD_WORKERS="2")
    assert cfg["port"] == 4182 and cfg["workers"] == 2 and cfg["max_in_flight"] >= 2
    assert cfg["response_ms"] is None
    eagle(project, "config", *app, BLOOD_PORT="0", code=2)
    explained = describe(project, "config", "--explain", *app, BLOOD_PORT="4182", BLOOD_WORKERS="2",
                         BLOOD_TLS_KEY="irrelevant", BLOOD_SESSION_KEY="private-test-value")
    values = {row["key"]: row for row in explained["inputs"]}
    assert explained["application"] == name and explained["protocols"] == ["http/1.1"]
    check_budget(explained, cfg)
    assert not explained["tls"] and not explained["channels"] and explained["database"] == "none"
    assert set(values) == {"BLOOD_PORT", "BLOOD_WORKERS", "BLOOD_MAX_IN_FLIGHT"}
    for key, field in [("BLOOD_PORT", "port"), ("BLOOD_WORKERS", "workers"),
                       ("BLOOD_MAX_IN_FLIGHT", "max_in_flight")]:
        assert values[key]["value"] == cfg[field] and not values[key]["redacted"]
        assert values[key]["source"] == ("environment" if key in os.environ or key != "BLOOD_MAX_IN_FLIGHT" else "default")
    eagle(project, "config", *app, "--explain", BLOOD_PORT="0", code=2)
    assert "/" in describe(project, "openapi", *app)["paths"]
    info = describe(project, "inspect", "GET", "/health?secret=private", *app)
    assert info["inline_handler"] and "private" not in repr(info)
    assert describe(project, "inspect", "GET", "/unknown", *app)["status"] == 404
    assert describe(project, "inspect", "POST", "/health", *app)["status"] == 405
    checks = describe(project, "routes", "--check", *app)
    assert checks["checked"] == checks["verified"] == 2 and not checks["errors"]
    assert "2 verified links" in eagle(project, "routes", "--table", "--check", *app)
    eagle(project, "routes", "--check", "--info", "/", *app, code=2)
    table = eagle(project, "routes", "--table", *app)
    assert table.startswith("METHOD") and "health" in table and "inline" in table and "worker" in table
    url = "https://example.invalid/health?detail=private#ignored"
    assert describe(project, "routes", *app, "--info", url) == info
    assert describe(project, "inspect", "get", url, *app) == info
    assert describe(project, "routes", "--info", url, "--method", "post", *app)["status"] == 405
    assert "405" in eagle(project, "inspect", "post", "/health", "--table", *app)
    assert "404" in eagle(project, "routes", "--info", "/not-found", *app, "--table")
    assert describe(project, "test", "--route", "GET", "/", *app, "--dry-run") == ["blood", "test", "-k", "welcome"]
    eagle(project, "test", "--route", "GET", "/not-found", *app, code=2)
    eagle(project, "routes", "--method", "get", *app, code=2)
    eagle(project, "routes", "--info", "https://user@example.invalid/", "--table", *app, code=2)
    if not workspace:
        result = eagle(project, "test", "--route", "GET", "/", *app, combined=True)
        assert "passed=1 " in result, result
    with listener(project, binary, via_cli=workspace) as port:
        status, headers, body = request(port, "GET", "/")
        assert status == 200 and body == f"Welcome to {name}!\n".encode()
        assert headers["X-Content-Type-Options"] == "nosniff" and headers["Vary"] == "Accept"
        assert request(port, "GET", "/", headers={"Accept": "*/*"})[2] == body
        welcome(port, name, f"apps/{name}/app.blood" if workspace else "app.blood")
        assert request(port, "GET", "/health")[2] == b"ok"
        assert request(port, "POST", "/health")[0] == 405
    print(f"{name} passed fresh install, test, build, route inspection and HTTP checks")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        root = Path(temp)
        cli(root)
        retrofit_links(root)
        smoke(root)
        smoke(root, workspace=True)
