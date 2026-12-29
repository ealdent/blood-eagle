"""Build with eagle and verify real HTTP responses using independent decoders."""

import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import zlib

from listener import SITE, request, server


def decompress(coding, data):
    if coding == "gzip":
        return gzip.decompress(data)
    if coding == "deflate":
        return zlib.decompress(data)
    return subprocess.run(
        ["zstd", "--decompress", "--stdout", "--quiet"], input=data,
        check=True, capture_output=True, timeout=10,
    ).stdout


def reply(port, url, accept, method="GET", **headers):
    return request(port, url, {"Accept-Encoding": accept, **headers}, method)


def check(port, root, name, coding):
    url = "/" + name
    expected = (root / name).read_bytes()
    offer = f"{coding},identity;q=0"
    status, headers, data = reply(port, url, offer)
    assert status == 200 and headers["Content-Encoding"] == coding, (status, headers)
    assert headers["Vary"] == "Accept-Encoding" and headers["Content-Type"].startswith("text/css")
    assert bool("immutable" in headers["Cache-Control"]) == (name != "app.css")
    assert decompress(coding, data) == expected
    status, head, body = reply(port, url, offer, "HEAD")
    assert status == 200 and not body and int(head["Content-Length"]) == len(data)
    assert head["Content-Encoding"] == coding
    status, cond, body = reply(port, url, offer, **{"If-None-Match": headers["ETag"]})
    assert status == 304 and not body and cond["Content-Encoding"] == coding
    assert reply(port, url, "identity", **{"If-None-Match": headers["ETag"]})[0] == 200
    status, part, body = reply(port, url, coding, Range="bytes=0-3")
    assert status == 206 and body == expected[:4] and not part["Content-Encoding"]
    status, part, body = reply(port, url, offer, Range="bytes=0-3")
    assert status == 206 and body == data[:4] and part["Content-Encoding"] == coding


def main(eagle, streaming):
    with TemporaryDirectory() as directory:
        root = Path(directory) / "files"
        shutil.copytree(SITE, root)
        # Enough data to cross block and window boundaries in the encoders.
        with (root / "app.css").open("a") as css:
            for n in range(8192):
                css.write(f"\n.rule-{n}{{background:url(mark.svg);padding:{n % 137}px}}")

        def build(*options):
            subprocess.run([eagle, "digest", root, *options], check=True, timeout=60)
            return json.loads((root / "cache_manifest.json").read_text())

        manifest = build("--zstd", "--deflate")
        name = manifest["latest"]["app.css"]
        assert (root / name).read_bytes() != (root / "app.css").read_bytes()
        with server(streaming, root) as port:
            for target in ("app.css", name):
                for coding in ("gzip", "zstd", "deflate"):
                    check(port, root, target, coding)
            for accept, choice in [
                ("gzip,zstd,deflate", "zstd"),
                ("zstd;q=0.8,deflate,gzip;q=0.6", "deflate"),
                ("gzip,zstd;q=0.2", "gzip"),
                ("*;q=0.5,zstd;q=0,deflate;q=0", "gzip"),
                ("identity;q=0.9,zstd;q=0.5", None),
            ]:
                status, headers, _ = reply(port, "/app.css", accept)
                assert status == 200 and headers["Content-Encoding"] == choice, headers
            for path in ("/app.css.eagle-zstd", "/app.css%2Eeagle-deflate", "/app.css.br"):
                assert request(port, path)[0] == 404
            # Even a stale or missing first choice must permit fallback.
            os.utime(root / "app.css.eagle-zstd", (1, 1))
            assert reply(port, "/app.css", "zstd,deflate")[1]["Content-Encoding"] == "deflate"
            (root / "app.css.eagle-deflate").unlink()
            assert reply(port, "/app.css", "zstd,deflate,gzip")[1]["Content-Encoding"] == "gzip"
            assert reply(port, "/app.css", "identity;q=0,zstd,deflate")[0] == 406
        # Rebuild the same bytes to restore a missing sidecar and refresh
        # an older one even though its contents still match its digest.
        repaired = build("--zstd", "--deflate")
        assert repaired["latest"] == manifest["latest"]
        with server(streaming, root) as port:
            for coding in ("zstd", "deflate"):
                check(port, root, "app.css", coding)
        # Leave the sidecars on disk. Only active ownership allows serving.
        plain = build("--no-gzip")
        assert not plain["gzip"] and not plain["variants"] and plain["retired"]
        with server(streaming, root) as port:
            assert reply(port, "/" + name, "identity;q=0,gzip,zstd,deflate")[0] == 406
        subprocess.run([eagle, "digest.clean", root, "--keep", "0"], check=True, timeout=30)
        assert not list(root.rglob("*.eagle-*")) and not list(root.rglob("*.gz"))
        assert (root / name).is_file() and (root / "app.css").is_file()
    print("Verified gzip, zstd and deflate on original and rewritten CSS, negotiation, fallback and retirement")


if __name__ == "__main__":
    main(*sys.argv[1:])
