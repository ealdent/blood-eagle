"""Exercise the CLI's asset adapter, including browser reload over SSE."""

import gzip
import zlib
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fresh import EAGLE, HOST, eagle, request


def separate_output(root):
    source = root / "original"
    (source / "css").mkdir(parents=True)
    style = source / "css" / "app.css"
    style.write_text("body{background:url('../icon.svg')}")
    icon = source / "icon.svg"
    icon.write_text("<svg/>")
    (source / "manual.gz").write_bytes(b"external")
    out = root / "stage" / "site"
    state = out / "cache_manifest.json"

    def contents():
        return {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}

    initial = contents()
    eagle(root, "digest", source, "--output", out, "--deflate")
    assert contents() == initial
    first = json.loads(state.read_text())
    target = out / first["latest"]["css/app.css"]
    assert set(first["copies"]) == {"css/app.css", "icon.svg"}
    assert (out / "css" / "app.css").read_bytes() == style.read_bytes()
    assert first["latest"]["icon.svg"] in target.read_text()
    assert zlib.decompress(Path(str(target) + ".eagle-deflate").read_bytes()) == target.read_bytes()
    assert not (out / "manual.gz").exists()
    icon.write_text('<svg id="revision"/>')
    eagle(root, "digest", "-o", out, source, "--deflate")
    second = json.loads(state.read_text())
    assert second["latest"] != first["latest"] and target.exists()
    eagle(root, "digest.clean", "--output=stage/site", "--keep", "0")
    assert not target.exists()
    assert (out / second["latest"]["css/app.css"]).is_file()
    assert (out / "icon.svg").read_bytes() == icon.read_bytes()

    foreign = root / "foreign"
    foreign.mkdir()
    (root / "link").symlink_to(source, target_is_directory=True)
    eagle(root, "digest", source, "-o", "link/stage", code=2)
    assert not (source / "stage").exists()
    (foreign / "css").symlink_to(source / "css", target_is_directory=True)
    eagle(root, "digest", source, "-o", foreign, code=2)
    assert not (foreign / "icon.svg").exists()
    assert sorted(p.name for p in (source / "css").iterdir()) == ["app.css"]
    (out / "icon.svg").write_text("manual edit")
    prior = state.read_bytes()
    eagle(root, "digest", source, "-o", out, code=2)
    assert state.read_bytes() == prior
    eagle(root, "digest.clean", "-o", out, "--all")
    assert not state.exists() and (out / "icon.svg").read_text() == "manual edit"
    assert (source / "manual.gz").read_bytes() == b"external"


def digest(root):
    public = root / "priv/static"
    public.mkdir(parents=True)
    source = public / "example.css"
    source.write_text("body {color: navy}")
    eagle(root, "digest", "--all", code=2)
    eagle(root, "digest.clean", "--keep", "2", "--all", code=2)
    eagle(root, "dev", "priv/static", "0", code=2)
    eagle(root, "dev", "--origin", "https://example.test/path", code=2)
    eagle(root, "dev", "--poll-ms", "1", code=2)
    event = eagle(root, "digest")
    assert "Digested 1" in event
    manifest = public / "cache_manifest.json"
    first = public / json.loads(manifest.read_text())["latest"]["example.css"]
    assert first.read_bytes() == source.read_bytes()
    assert gzip.decompress(Path(str(first) + ".gz").read_bytes()) == source.read_bytes()
    source.write_text("body {color: black}")
    eagle(root, "digest", "priv/static", "--no-gzip", "--no-vsn", "--zstd", "--deflate")
    second = public / json.loads(manifest.read_text())["latest"]["example.css"]
    assert second != first and second.read_bytes() == source.read_bytes()
    configured = json.loads(manifest.read_text())
    assert [v["coding"] for v in configured["variants"]] == ["zstd", "deflate"]
    assert not configured["gzip"] and len(configured["retired"]) == 2
    assert zlib.decompress(Path(str(second) + ".eagle-deflate").read_bytes()) == second.read_bytes()
    assert Path(str(second) + ".eagle-zstd").read_bytes().startswith(b"\x28\xb5\x2f\xfd")
    eagle(root, "digest.clean", "--keep", "0")
    assert not first.exists() and second.exists()
    eagle(root, "digest.clean", "--all")
    assert not second.exists() and source.is_file()
    image = public / "mark.svg"
    image.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    source.write_text('body {background-image: url("./mark.svg")}')
    eagle(root, "digest", "--no-gzip", "--no-vsn")
    names = json.loads(manifest.read_text())["latest"]
    revised = public / names["example.css"]
    assert names["mark.svg"] in revised.read_text() and "?vsn" not in revised.read_text()
    assert not Path(str(revised) + ".gz").exists()
    eagle(root, "digest", "--no-rewrite")
    plain = public / json.loads(manifest.read_text())["latest"]["example.css"]
    assert plain.read_bytes() == source.read_bytes()
    eagle(root, "digest.clean", "--all")
    assert set(public.iterdir()) == {source, image}
    return public


def event(response):
    lines = []
    while True:
        line = response.readline()
        if not line:
            raise AssertionError("SSE connection closed early")
        if not line.strip() and lines:
            return b"".join(lines)
        if line.strip() and not line.startswith(b":"):
            lines.append(line)


def dev(root, public):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    origin = "http://localhost:4101"
    args = [EAGLE, "dev", "priv/static", str(port), "--poll-ms", "40", "--origin", origin]
    with subprocess.Popen(args, cwd=root) as proc:
        stream = HTTPConnection(HOST, port, timeout=6)
        try:
            until = monotonic() + 10
            while proc.poll() is None and monotonic() < until:
                try:
                    status, _, css = request(port, "GET", "/example.css")
                    assert status == 200 and css == (public / "example.css").read_bytes()
                    break
                except ConnectionRefusedError:
                    sleep(0.01)
            else:
                raise AssertionError("development server did not start")
            denied = request(port, "GET", "/__eagle/reload", headers={"Origin": "http://localhost:4000"})
            assert denied[0] == 403
            stream.request("GET", "/__eagle/reload", headers={"Origin": origin})
            response = stream.getresponse()
            assert response.status == 200 and b"ready" in event(response)
            assert response.getheader("Access-Control-Allow-Origin") == origin
            (public / "page.html").write_text("<p>Updated</p>")
            frame = event(response)
            assert b"reload" in frame and b"page.html" in frame
            assert request(port, "GET", "/page.html")[2] == b"<p>Updated</p>"
        finally:
            stream.close()
            if proc.poll() is None:
                proc.terminate()
            try:
                assert proc.wait(timeout=8) == 0
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        separate_output(root)
        dev(root, digest(root))
        print("Digest, cleanup, file serving and event stream passed")
