"""Exercise live files, HTTP validators, bounded streams and reload over loopback."""

from contextlib import ExitStack, contextmanager
import concurrent.futures
import gzip
import hashlib
from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from base64 import b64encode
from urllib.parse import quote, urljoin, urlsplit

SITE = Path(__file__).resolve().parents[2] / "examples" / "streaming" / "site"
PATH = "/__eagle/reload"


def invoke(executable, root, mode):
    completed = subprocess.run(
        [executable], env=dict(os.environ, BLOOD_ROOT=str(root), BLOOD_MODE=mode),
        capture_output=True, text=True, timeout=30,
    )
    assert completed.returncode == 0, completed
    return json.loads(completed.stdout)


def request(port, path="/", headers=None, method="GET", body=None, timeout=4):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(method, path, headers=headers or {}, body=body)
        result = connection.getresponse()
        return result.status, result.headers, result.read()
    finally:
        connection.close()


def serving_environment(root, mode="serve", **options):
    settings = {"BLOOD_PUBLIC_BASE", "BLOOD_ASSET_BASE", "BLOOD_STYLESHEET", "BLOOD_STYLESHEET_TARGET",
                "BLOOD_ARCHIVE_BASE"}
    env = {k: v for k, v in os.environ.items() if k not in settings}
    env.update(BLOOD_ROOT=str(root), BLOOD_MODE=mode, **options)
    return env


@contextmanager
def server(executable, root, mode="serve", *, with_pid=False, **options):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = serving_environment(root, mode, BLOOD_PORT=str(port), **options)
    process = subprocess.Popen([executable], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and process.poll() is None:
            try:
                status, _, page = request(port)
            except ConnectionRefusedError:
                time.sleep(0.025)
                continue
            assert status == 200 and b"Blood Eagle" in page, (status, page)
            break
        else:
            raise AssertionError("Listener never became ready")
        yield (port, process.pid) if with_pid else port
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            out, err = process.communicate(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        assert process.returncode == 0, (process.returncode, out, err)


@contextmanager
def watch(port, path=PATH, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
    connection.request("GET", path, headers=headers or {})
    response = connection.getresponse()
    try:
        assert response.status == 200, (response.status, response.headers)
        assert response.getheader("Content-Type").startswith("text/event-stream")
        yield response
    finally:
        response.close()
        connection.close()


def event(response):
    packet = {}
    body = []
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        raw = response.readline()
        assert raw, "SSE stream closed prematurely"
        line = raw.decode().rstrip("\r\n")
        if not line:
            if packet or body:
                return {**packet, "data": "\n".join(body)}
            continue
        if line.startswith(":"):
            continue
        key, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if key == "data":
            body.append(value)
        else:
            packet[key] = value
    raise AssertionError("Timed out waiting for an SSE event")


def check_build(executable, root):
    source = (root / "app.css").read_bytes()
    (root / "outside").symlink_to(root.parent / "secret.txt")
    (root.parent / "secret.txt").write_text("outside")
    manifest = invoke(executable, root, "digest")
    assert manifest == json.loads((root / "cache_manifest.json").read_text())
    assert "outside" not in manifest["latest"]
    for name, target in manifest["latest"].items():
        output = (root / target).read_bytes()
        row = manifest["digests"][target]
        assert row["logical_path"] == name
        assert row["size"] == len(output)
        assert row["sha512"] == b64encode(hashlib.sha512(output).digest()).decode()
        assert row["digest"] in target
        if target in manifest["gzip"]:
            assert gzip.decompress((root / (target + ".gz")).read_bytes()) == output
    css = root / manifest["latest"]["app.css"]
    assert manifest["latest"]["mark.svg"] + "?vsn=d" in css.read_text()
    assert (root / "app.css").read_bytes() == source
    assert gzip.decompress((root / "app.css.gz").read_bytes()) == source
    return manifest


class Report(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.links = []
        self.sheets = []
        self.canonical = []
        self.feed(page.decode())
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        assert tag != "script"
        if tag == "a":
            self.links.append(fields["href"])
        elif tag == "link" and fields.get("rel") == "stylesheet":
            self.sheets.append(fields)
        elif tag == "link" and fields.get("rel") == "canonical":
            self.canonical.append(fields["href"])


def check_guides(executable, root, manifest):
    # One child, two parent mounts, and a third address for their shared assets.
    # Act as a reverse proxy. No request leaves loopback.
    manual = "https://read.example/current"
    archive = "https://history.example/library%20archive"
    cdn = "https://files.example/releases/spring"
    branch = "Canal%20%2B%20Lake"
    current = f"/guide/en/org/{branch}"
    previous = f"/archive/en/org/{branch}"
    css = "/" + manifest["latest"]["app.css"] + "?vsn=d"
    injected = {"Host": "internal.invalid", "X-Forwarded-Host": "other.invalid",
                "X-Forwarded-Prefix": "/private"}
    with server(executable, root, "guides") as port:
        local = f"http://127.0.0.1:{port}"
        home = Report(request(port, "/", injected)[2])
        assert home.links[0] == local + current
        assert home.sheets[0]["href"] == local + css
        assert request(port, urlsplit(home.links[0]).path)[0] == 200

    settings = {"BLOOD_PUBLIC_BASE": manual + "/", "BLOOD_ARCHIVE_BASE": archive + "/"}
    with server(executable, root, "guides", **settings,
                BLOOD_STYLESHEET_TARGET="/app.css?theme=a%26b&mode=dark#brand") as port:
        page = Report(request(port, previous + "/chapters/1", injected)[2])
        assert page.canonical == [archive + previous + "/chapters/1"]
        # Selecting a different page origin does not move the endpoint's assets.
        assert page.sheets[0]["href"] == manual + css + "&theme=a%26b&mode=dark#brand"

    with server(executable, root, "guides", **settings, BLOOD_ASSET_BASE=cdn) as port:
        def follow(address, *, head=False):
            for origin in (manual, archive, cdn):
                if address.startswith(origin + "/"):
                    path = address[len(origin):]
                    break
            else:
                raise AssertionError(address)
            status, headers, body = request(port, path, injected, method="HEAD" if head else "GET")
            assert status == 200 and headers.get("X-Request-Id"), (address, status)
            return headers, body

        home = Report(follow(manual + "/")[1])
        assert home.links == [manual + current, manual + "/guide/fr/org/Caf%C3%A9",
                              archive + previous + "/chapters/1"]
        assert home.sheets[0]["href"] == cdn + css
        header, data = follow(home.sheets[0]["href"])
        assert "immutable" in header["Cache-Control"] and data == (root / manifest["latest"]["app.css"]).read_bytes()
        assert home.sheets[0]["integrity"] == "sha512-" + b64encode(hashlib.sha512(data).digest()).decode()

        _, body = follow(home.links[0] + "?token=secret")
        assert b"secret" not in body and b".invalid" not in body
        contents = Report(body)
        assert contents.canonical == [home.links[0]]
        assert contents.sheets == home.sheets
        assert contents.links == ["/current" + current + "/chapters/1", "/current/guide/fr/org/" + branch,
                                  archive + previous]
        chapter = Report(follow(urljoin(home.links[0], contents.links[0]))[1])
        assert chapter.links[2] == home.links[2]
        english = Report(follow(chapter.links[2])[1])
        assert english.sheets == home.sheets
        assert english.links[1] == "/library%20archive/archive/fr/org/" + branch + "/chapters/1"
        translated = urljoin(chapter.links[2], english.links[1])
        _, french = follow(translated)
        assert b"Les rives" in french
        assert Report(french).links[2] == manual + "/guide/fr/org/" + branch + "/chapters/1"
        length, empty = follow(translated, head=True)
        assert not empty and int(length["Content-Length"]) == len(french)
        assert request(port, current + "/chapters/3")[0] == 404
        assert request(port, "/guide/es/org/Caf%C3%A9")[0] == 404
        assert request(port, "/archive/en/org/private")[0] == 404
        assert request(port, current + "/chapters/1", method="POST")[0] == 405

        def simultaneous(address):
            headers, body = follow(address + "?token=secret")
            parsed = Report(body)
            assert parsed.canonical == [address] and parsed.sheets == home.sheets
            assert b"secret" not in body and b".invalid" not in body
            return headers["X-Request-Id"]

        selected = [*home.links, translated] * 12
        with concurrent.futures.ThreadPoolExecutor(6) as clients:
            assert len(set(clients.map(simultaneous, selected))) == len(selected)

    bad = "https://private.invalid/../archive"
    env = serving_environment(root, "guides", BLOOD_ARCHIVE_BASE=bad)
    result = subprocess.run([executable], env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 2 and "BLOOD_ARCHIVE_BASE" in result.stderr and bad not in result.stderr
    # The new setting is local to guides mode. The original application
    # continues serving its regular local links even when it is present.
    with server(executable, root, BLOOD_ARCHIVE_BASE=bad) as port:
        check_page(port, manifest)


def check_page(port, manifest, public="", assets=""):
    status, headers, page = request(port, "/reports", {"Host": "private.invalid",
                                                      "X-Forwarded-Host": "proxy.invalid"})
    assert status == 200 and headers.get_content_type() == "text/html"
    assert b".invalid" not in page
    parsed = Report(page)
    assert parsed.links == [public + "/report.csv?rows=10000", public + "/events"]
    prefix = assets or public
    filename = manifest["latest"]["app.css"]
    assert parsed.sheets == [{"href": prefix + "/" + filename + "?vsn=d", "rel": "stylesheet",
                               "crossorigin": "anonymous",
                               "integrity": "sha512-" + manifest["digests"][filename]["sha512"]}]
    status, headers, body = request(port, "/reports", method="HEAD")
    assert status == 200 and not body and int(headers["Content-Length"]) == len(page)
    if not public:
        status, _, data = request(port, parsed.links[0])
        assert status == 200 and data.endswith(b"10000,100000000\n")


def check_bases(executable, root, manifest):
    app = "https://reports.example:443/browse/first%20floor"
    cdn = "https://static.example/releases/3"
    with server(executable, root, BLOOD_ASSET_BASE=cdn) as port:
        check_page(port, manifest, assets=cdn)
    with server(executable, root, BLOOD_PUBLIC_BASE=app + "/") as port:
        check_page(port, manifest, app)
    with server(executable, root, BLOOD_PUBLIC_BASE=app, BLOOD_ASSET_BASE=cdn + "/") as port:
        check_page(port, manifest, app, cdn)
        assert request(port, "/browse/first%20floor/reports")[0] == 404
    for key in ("BLOOD_PUBLIC_BASE", "BLOOD_ASSET_BASE"):
        bad = "https://invalid.example/../assets"
        result = subprocess.run([executable], env=serving_environment(root, **{key: bad}),
                                capture_output=True, text=True, timeout=5)
        assert result.returncode == 2 and key in result.stderr and bad not in result.stderr


def check_stylesheet(executable, root, manifest, name):
    directory = "/releases/spring%2027"
    cdn = "https://cdn.example" + directory
    filename = manifest["latest"][name]
    with server(executable, root, BLOOD_ASSET_BASE=cdn + "/", BLOOD_STYLESHEET=name) as port:
        status, _, page = request(port, "/reports", {"Host": "private.invalid"})
        assert status == 200
        sheet, = Report(page).sheets
        assert sheet["href"] == cdn + "/" + quote(filename, safe="/") + "?vsn=d", sheet
        assert sheet["crossorigin"] == "anonymous"
        public = urlsplit(sheet["href"])
        # The CDN strips its own deployment directory before the origin request.
        target = public.path.removeprefix(directory) + "?" + public.query
        status, headers, body = request(port, target, {"Host": public.netloc})
        assert status == 200 and headers.get_content_type() == "text/css", (status, headers)
        assert body == (root / filename).read_bytes() and body != (root / name).read_bytes()
        assert b"../mark-" in body and "immutable" in headers["Cache-Control"]
        assert sheet["integrity"] == "sha512-" + b64encode(hashlib.sha512(body).digest()).decode()
        # Each CSS URL must keep its own decoded filename under the same CDN directory.
        for icon in ("icons/icon blue.svg", "icons/icon%20blue.svg", "icons/icon%2Fblue.svg"):
            relative = "../" + quote(manifest["latest"][icon], safe="/") + "?vsn=d"
            assert f"url({relative})".encode() in body, (relative, body)
            asset = urlsplit(urljoin(sheet["href"], relative))
            assert asset.netloc == public.netloc and asset.path.startswith(directory + "/icons/")
            key = asset.path.removeprefix(directory) + "?" + asset.query
            code, response, data = request(port, key, {"Host": asset.netloc})
            assert code == 200 and data == (root / icon).read_bytes()
            assert "immutable" in response["Cache-Control"]
        status, headers, compressed = request(port, target, {"Host": public.netloc, "Accept-Encoding": "gzip"})
        assert status == 200 and headers["Content-Encoding"] == "gzip"
        assert gzip.decompress(compressed) == body
    encoded = "/" + quote(name, safe="/")
    query = "mode=a%2Fb&labels[]=a+b&labels[]=%23chart"
    fragment = "chart?section=1"
    logical = encoded + "?" + query + "#" + fragment
    with server(executable, root, BLOOD_PUBLIC_BASE="https://pages.example/read", BLOOD_ASSET_BASE=cdn,
                BLOOD_STYLESHEET_TARGET=logical) as port:
        status, _, page = request(port, "/reports", {"Host": "private.invalid"})
        assert status == 200 and b".invalid" not in page
        report = Report(page)
        assert report.links == ["https://pages.example/read/report.csv?rows=10000", "https://pages.example/read/events"]
        selected, = report.sheets
        assert selected["href"] == sheet["href"] + "&" + query + "#" + fragment
        assert selected["crossorigin"] == "anonymous"
        public = urlsplit(selected["href"])
        target = public.path.removeprefix(directory) + "?" + public.query
        status, headers, fetched = request(port, target, {"Host": public.netloc})
        assert status == 200 and fetched == body and "immutable" in headers["Cache-Control"]
        assert selected["integrity"] == sheet["integrity"] == "sha512-" + b64encode(hashlib.sha512(fetched).digest()).decode()

    def reject(**settings):
        result = subprocess.run(
            [executable], env=serving_environment(root, **settings), capture_output=True, text=True, timeout=5,
        )
        assert result.returncode == 2
        for key, value in settings.items():
            assert key in result.stderr and value not in result.stderr

    for invalid in ("/" + name, quote(name), "untracked.css"):
        reject(BLOOD_STYLESHEET=invalid)
    for invalid in (name, "//cdn.example/style.css", "/missing.css#untracked", encoded + "?theme=%XX",
                    encoded + "#two#markers", encoded + "?bad=space here"):
        reject(BLOOD_STYLESHEET_TARGET=invalid)
    reject(BLOOD_STYLESHEET=name, BLOOD_STYLESHEET_TARGET=logical)


def check_download(root, port):
    data = (root / "mark.svg").read_bytes()
    path = "/download?name=outside"
    status, headers, body = request(port, path)
    assert status == 200 and body == data
    assert headers["Content-Disposition"].startswith('attachment; filename="Eagle mark.svg"')
    assert headers["Content-Type"] == "image/svg+xml"
    assert headers["Cache-Control"] == "private, no-cache"
    assert headers["X-Content-Type-Options"] == "nosniff"
    status, head, body = request(port, path, method="HEAD")
    assert status == 200 and not body and int(head["Content-Length"]) == len(data)
    assert head["Content-Disposition"] == headers["Content-Disposition"]
    status, partial, body = request(port, path, {"Range": "bytes=2-4"})
    assert status == 206 and body == data[2:5]
    assert partial["Content-Range"] == f"bytes 2-4/{len(data)}"
    assert request(port, path, {"If-None-Match": headers["ETag"]})[0] == 304
    status, bad, _ = request(port, path, {"Range": "bytes=99999-"})
    assert status == 416 and "Content-Disposition" not in bad
    part = "/download/sample?offset=0&length=99999"
    conditions = {"Range": "bytes=70000-", "If-None-Match": headers["ETag"]}
    for method in ("GET", "HEAD"):
        status, sample, payload = request(port, part, conditions, method)
        assert status == 200 and payload == (data[1:9] if method == "GET" else b"")
        assert sample["Content-Length"] == "8" and sample["Content-Type"] == "text/plain"
        assert sample["Content-Disposition"].startswith('attachment; filename="sample.txt"')
        assert sample["Cache-Control"] == "private, no-store" and sample["Accept-Ranges"] == "none"
        assert sample["X-Content-Type-Options"] == "nosniff"
        assert all(key not in sample for key in ("ETag", "Content-Range", "Last-Modified"))
    assert request(port, part, {"Range": "bytes=1-1"})[2] == data[1:9]
    try:
        (root / "mark.svg").write_bytes(b"x" * 262145)
        assert request(port, path)[0] == 413
        assert request(port, part)[2] == b"xxxxxxxx"
        assert request(port, path, {"Range": "bytes=-4"})[2] == b"xxxx"
        (root / "mark.svg").write_bytes(b"short")
        status, missing, _ = request(port, part)
        assert status == 404 and "Content-Disposition" not in missing and "Content-Range" not in missing
    finally:
        (root / "mark.svg").write_bytes(data)


def check_static(root, manifest, port):
    name = manifest["latest"]["app.css"]
    target = "/" + name + "?vsn=d"
    status, headers, data = request(port, target)
    assert status == 200 and data == (root / name).read_bytes()
    assert "immutable" in headers["Cache-Control"]
    assert headers["Content-Type"].startswith("text/css")
    assert headers["Vary"] == "Accept-Encoding"
    assert request(port, target, {"If-None-Match": headers["ETag"]})[0] == 304
    assert request(port, target, {"If-Modified-Since": headers["Last-Modified"]})[0] == 304
    zipped = {"Accept-Encoding": "gzip"}
    status, zhead, compressed = request(port, target, zipped)
    assert status == 200 and gzip.decompress(compressed) == data
    assert zhead["Content-Encoding"] == "gzip" and zhead["ETag"] != headers["ETag"]
    assert zhead["Content-Type"].startswith("text/css")
    assert request(port, target, {**zipped, "If-None-Match": zhead["ETag"]})[0] == 304
    status, head, body = request(port, target, zipped, "HEAD")
    assert status == 200 and not body and int(head["Content-Length"]) == len(compressed)
    status, head, body = request(port, target, {**zipped, "Range": "bytes=2-5"})
    assert status == 206 and body == data[2:6] and head["Content-Range"].startswith("bytes 2-5/")
    assert request(port, target, {"Range": "bytes=0-2", "If-Range": '"other"'})[0] == 200
    assert request(port, target, {"Range": "bytes=30000-"})[0] == 416
    assert request(port, target, {"Accept-Encoding": "identity;q=0, gzip;q=0"})[0] == 406
    for hidden in ["/cache_manifest.json", "/%63ache_manifest.json", "/.hidden", "/outside", "/app.css.gz"]:
        assert request(port, hidden)[0] == 404, hidden
    assert request(port, "/app.css")[1]["Cache-Control"] == "no-cache"


def check_streams(port):
    assert request(port, "/report.csv?rows=1000001")[0] == 400
    status, headers, report = request(port, "/report.csv?rows=1000")
    assert status == 200 and headers["Transfer-Encoding"] == "chunked", (status, headers)
    assert report == ("number,square\n" + "".join(f"{i},{i*i}\n" for i in range(1, 1001))).encode()
    with watch(port, "/events") as a, watch(port, "/events") as b:
        assert event(a)["event"] == event(b)["event"] == "ready"
        # Fill both stream slots without consuming the reports. Ordinary
        # requests and event fan-out must still make progress.
        with ExitStack() as pending:
            for _ in range(2):
                stalled = pending.enter_context(socket.socket())
                stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                stalled.settimeout(5)
                stalled.connect(("127.0.0.1", port))
                stalled.sendall(b"GET /report.csv?rows=1000000 HTTP/1.1\r\nHost: localhost\r\n\r\n")
                assert b"200 OK" in stalled.recv(1024)
            assert request(port, "/report.csv?rows=2")[0] == 503
            text = "one\ntwo"
            status, _, count = request(port, "/publish", method="POST", body=text)
            assert (status, json.loads(count)) == (200, 2)
            assert event(a) == event(b) == {"event": "update", "data": text}
            with concurrent.futures.ThreadPoolExecutor(6) as pool:
                assert all(status == 200 for status, *_ in pool.map(request, [port] * 24))
        assert request(port, "/publish", method="POST", body=b"x" * 4097)[0] == 413
        with socket.create_connection(("127.0.0.1", port), timeout=5) as slow:
            slow.sendall(b"POST /publish HTTP/1.1\r\nHost: localhost\r\nContent-Length: 8\r\n\r\nx")
            assert request(port, "/")[0] == 200
            assert b"408 " in slow.recv(1024)
    assert request(port, "/report.csv?rows=2")[2] == b"number,square\n1,1\n2,4\n"


def check_reload(port, root):
    assert request(port, PATH, {"Origin": "https://outside.invalid"})[0] == 403
    assert request(port, "/", {"Host": "outside.invalid"})[0] == 403
    origin = "http://127.0.0.1:4000"
    with watch(port, headers={"Origin": origin}) as a, watch(port) as b:
        assert a.headers["Access-Control-Allow-Origin"] == origin
        ready = event(a)
        assert ready == event(b) and ready["event"] == "ready"
        assert request(port, "/__eagle/status")[2].decode() == ready["id"]
        (root / ".ignored").write_text("ignored")
        (root / "new.txt").write_text("first")
        change = event(a)
        assert change == event(b) and change["event"] == "reload"
        assert json.loads(change["data"])["paths"] == ["new.txt"]
        assert request(port, "/new.txt")[2] == b"first"
        replacement = root / ".temporary"
        replacement.write_text("other")
        replacement.replace(root / "new.txt")
        edited = event(a)
        assert edited == event(b) and json.loads(edited["data"])["modified"] == 1
        assert request(port, "/new.txt")[2] == b"other"
        (root / "new.txt").unlink()
        deleted = event(a)
        assert deleted == event(b) and json.loads(deleted["data"])["removed"] == 1
        assert request(port, "/new.txt")[0] == 404
    with watch(port, headers={"Last-Event-ID": ready["id"]}) as stale:
        replay = event(stale)
        assert replay["event"] == "reload" and replay["id"] == deleted["id"]
    with watch(port, headers={"Last-Event-ID": deleted["id"]}) as live:
        assert event(live)["event"] == "ready"
        with socket.create_connection(("127.0.0.1", port), timeout=4) as slow:
            slow.sendall(b"GET / HTTP/1.1\r\nHo")
            assert request(port)[0] == 200
            assert b"408 " in slow.recv(1024)


def main(executable):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "public"
        shutil.copytree(SITE, root)
        (root / ".hidden").write_text("hidden")
        name = "styles été/reader + 100%.css"
        (root / name).parent.mkdir()
        (root / "icons").mkdir()
        for index, icon in enumerate(("icon blue.svg", "icon%20blue.svg", "icon%2Fblue.svg")):
            (root / "icons" / icon).write_text(f'<svg id="icon{index}"/>')
        (root / name).write_text(
            "main{background:url(../mark.svg)}.a{mask:url(../icons/icon%20blue.svg)}"
            ".b{mask:url(../icons/icon%2520blue.svg)}.c{mask:url(../icons/icon%252Fblue.svg)}"
        )
        manifest = check_build(executable, root)
        with server(executable, root) as port:
            check_page(port, manifest)
            check_static(root, manifest, port)
            check_download(root, port)
            check_streams(port)
        check_bases(executable, root, manifest)
        check_guides(executable, root, manifest)
        check_stylesheet(executable, root, manifest, name)
        before = sorted(manifest["latest"])
        assert invoke(executable, root, "clean") > 0
        assert not (root / "cache_manifest.json").exists()
        assert all((root / item).exists() for item in before)
        with server(executable, root, "dev") as port:
            check_reload(port, root)
    print("assets, guide mounts, gzip, validators, chunked responses, SSE and file reload passed")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/streaming")
