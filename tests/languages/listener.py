"""Serve the same negotiated pages under overlapping request languages."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode

BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/languages").resolve()
FILES = Path(__file__).resolve().parents[2] / "examples/languages/locales"
HOST = "127.0.0.1"


def request(port, path="/shelf", *headers, method="GET"):
    with closing(HTTPConnection(HOST, port, timeout=5)) as client:
        client.putrequest(method, path)
        for name, value in headers:
            client.putheader(name, value)
        client.endheaders()
        response = client.getresponse()
        body = response.read().decode("utf-8")
        return response.status, response.headers, body


def check_variant(port, target, headers, language, status, fields, vary=True):
    code, head, body = request(port, target, *headers, ("Accept", "application/json"))
    assert code == status, (code, body)
    assert head["Content-Language"] == language, head
    assert head["Vary"] == ("Accept, Accept-Language" if vary else "Accept"), head
    assert head.get_content_type() == "application/json"
    assert json.loads(body) == fields, (body, fields)


def check(port):
    status, head, html = request(port)
    assert status == 200 and head["Content-Language"] == "en"
    assert head.get_content_type() == "text/html" and "1 book" in html
    assert '<html lang="en">' in html and "<script" not in html
    name = "%.2f %{name}<reader> & Sue"
    target = "/shelf?" + urlencode({"name": name, "count": 0})
    prefs = [("Accept-Language", "pl;q=0.4"), ("Accept-Language", "fr-CA;q=0.8")]
    code, head, html = request(port, target, *prefs)
    assert code == 200 and head["Content-Language"] == "fr"
    assert '<html lang="fr">' in html and "<p>0 livre</p>" in html
    assert "&lt;reader&gt; &amp; Sue" in html and "<reader>" not in html
    check_variant(port, target, [*prefs, ("Accept", "text/html;q=0.5")], "fr", 200,
                  {"heading": f"Bienvenue, {name}", "detail": "0 livre"})
    check_variant(port, "/PL/shelf?count=12", prefs, "pl", 200,
                  {"heading": "Witaj, Sam", "detail": "12 książek"}, vary=False)
    check_variant(port, "/fr/shelf?count=oops", [], "fr", 422,
                  {"heading": "Bienvenue, Sam", "detail": "Saisissez un entier positif ou nul."}, vary=False)
    check_variant(port, "/shelf?count=18446744073709551616", [], "en", 422,
                  {"heading": "Welcome, Sam", "detail": "Enter a non-negative whole number."})
    for path, headers, expected in [
        ("/xx/shelf", [], 404),
        ("/shelf", [("Accept-Language", "en;q=0,*;q=0")], 406),
        ("/shelf", [("Accept-Language", "es")], 406),
        ("/shelf", [("Accept", "image/png")], 406),
        ("/shelf", [("Accept-Language", ",".join(["fr"] * 65))], 413),
        ("/shelf?count=2&count=3", [], 400),
        ("/shelf?name=%ff", [], 400),
        ("/shelf?name=", [], 400),
    ]:
        code, head, _ = request(port, path, *headers)
        assert code == expected, (path, code, head)
        assert head["Vary"] == ("Accept" if path.startswith("/xx/") else "Accept, Accept-Language")

    def reader(n):
        lang, heading, detail = [
            ("en", "Welcome", "22 books"),
            ("fr", "Bienvenue", "22 livres"),
            ("pl", "Witaj", "22 książki"),
        ][n % 3]
        check_variant(port, f"/shelf?name=reader{n}&count=22", [("Accept-Language", lang)],
                      lang, 200, {"heading": f"{heading}, reader{n}", "detail": detail})

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(reader, range(300)))

    # Follow each published path directly without repeating the original
    # selection headers. The localized representation must be stable.
    def follow(n):
        language, label = [("en", "22 books"), ("fr", "22 livres"), ("pl", "22 książki")][n % 3]
        html = n % 2 == 0
        fmt = "html" if html else "json"
        media = "text/html" if html else "application/json"
        target = f"/{language}/shelf?count=22&_format={fmt}"
        code, head, body = request(port, "/start?count=22&name=discarded",
                                   ("Accept-Language", language), ("Accept", media))
        assert code == 302 and head["Location"] == target, (code, head, body)
        assert head["Content-Language"] == language and head["Vary"] == "Accept, Accept-Language"
        if html:
            assert head.get_content_type() == "text/html"
            assert f'<html lang="{language}">' in body and "<script" not in body
            assert f'<a href="/{language}/shelf?count=22&amp;_format=html">{label}</a>' in body
        else:
            assert not body
        code, head, body = request(port, target)
        assert code == 200 and head.get_content_type() == media and head["Content-Language"] == language
        assert head["Vary"] == "Accept"
        if html:
            assert f"<p>{label}</p>" in body
        else:
            assert json.loads(body)["detail"] == label

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(follow, range(48)))
    code, head, payload = request(port, "/start?count=2", ("Accept-Language", "fr"), method="HEAD")
    assert code == 302 and head["Location"] == "/fr/shelf?count=2&_format=html" and not payload
    for path, headers, status in [
        ("/start?count=bad", [], 400),
        ("/start?count=1&count=2", [], 400),
        ("/start", [("Accept-Language", "es")], 406),
        ("/start", [("Accept", "image/jpeg")], 406),
    ]:
        code, head, _ = request(port, path, *headers)
        assert code == status and head["Location"] is None


def check_preview(port):
    base = "/fr/shelf"
    variants = [("", "full"), ("/card", "card"), ("/print", "print")]

    mixed = variants + [("/feed", "feed")]

    def reader(n):
        suffix, mode = mixed[n % len(mixed)]
        name = f"A < {n}"
        path = base + suffix + "?" + urlencode({"name": name, "count": 2})
        if mode == "feed":
            path += "&_format=html"
        status, head, page = request(port, path, ("Accept", "text/html"))
        assert status == 200 and head["Content-Language"] == "fr"
        if mode == "feed":
            assert head["Vary"] is None and head.get_content_type() == "application/json"
            assert json.loads(page) == {"heading": f"Bienvenue, {name}", "detail": "2 livres"}
            return
        assert head["Vary"] == "Accept"
        assert head.get_content_type() == "text/html"
        if mode == "card":
            assert page == '<article lang="fr"><p>2 livres</p></article>', page
        else:
            assert '<html lang="fr">' in page and "<p>2 livres</p>" in page
            assert f"<title>Bienvenue, A &lt; {n}</title>" in page and name not in page
            assert ('<article lang="fr">' in page) == (mode == "full"), page

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(reader, range(120)))
    for suffix, _ in variants:
        path = base + suffix
        check_variant(port, path + "?count=2", [("Accept", "text/html;q=0.2")], "fr", 200,
                      {"heading": "Bienvenue, Sam", "detail": "2 livres"}, vary=False)
        code, head, page = request(port, path + "?_format=html", ("Accept", "application/json"))
        assert code == 200 and head.get_content_type() == "text/html" and "<p>1 livre</p>" in page
        assert request(port, path, ("Accept", "image/png"))[0] == 406
    status, head, body = request(port, base + "/card", method="HEAD")
    assert status == 200 and head["Content-Language"] == "fr" and head["Vary"] == "Accept" and not body
    assert request(port, "/unknown/shelf")[0] == 404
    status, head, body = request(port, base + "/feed?_format=html", ("Accept", "image/png"), method="HEAD")
    assert status == 200 and head.get_content_type() == "application/json" and not body
    assert head["Vary"] is None and head["Content-Language"] == "fr"
    status, head, body = request(port, base + "/feed?count=oops", ("Accept", "text/html"))
    assert status == 422 and head["Vary"] is None
    assert json.loads(body)["detail"] == "Saisissez un entier positif ou nul."
    assert request(port, "/unknown/shelf/feed")[0] == 404
    assert request(port, base + "/feed?count=1&count=2")[0] == 400
    code, head, page = request(port, base + "/print?count=oops")
    assert code == 422 and "Saisissez un entier positif ou nul." in page and "<article" not in page


def check_editions(port):
    media = "application/vnd.eagle.shelf+json"

    def reader(n):
        language, greeting, detail = [
            ("en", "Welcome", "22 books"),
            ("fr", "Bienvenue", "22 livres"),
            ("pl", "Witaj", "22 książki"),
        ][n % 3]
        variant = n % 5
        name = f"Alex & <{n}>"
        path = f"/{language}/shelf"
        # Every group of 15 visits all language and format combinations.
        # Alternate which language gets the invalid count in each group.
        invalid = (n // 15 + n) % 3 == 2
        if invalid:
            detail = {
                "en": "Enter a non-negative whole number.",
                "fr": "Saisissez un entier positif ou nul.",
                "pl": "Podaj nieujemną liczbę całkowitą.",
            }[language]
        params = {"count": "oops" if invalid else 22, "name": name}
        headers = [("Accept", "text/html")]
        if variant == 1:
            headers = [("Accept", "application/json")]
        elif variant == 2:
            headers = [("Accept", "application/json;q=0.5"), ("Accept", media)]
        elif variant == 3:
            params["_format"] = "shelf-json"
        elif variant == 4:
            path += "/download"
            params["_format"] = "html"
        status, head, body = request(port, path + "?" + urlencode(params), *headers)
        assert status == (422 if invalid else 200), (status, head, body)
        assert head["Content-Language"] == language, (status, head, body)
        assert head["Vary"] == (None if variant == 4 else "Accept")
        if variant == 4 and not invalid:
            assert f'filename="shelf-{language}.json"' in head["Content-Disposition"]
        else:
            assert head["Content-Disposition"] is None
        if variant == 0:
            assert head.get_content_type() == "text/html" and f'<article lang="{language}">' in body
            assert f"<title>{greeting}, Alex &amp; &lt;{n}&gt;</title>" in body and name not in body
            assert f"<p>{detail}</p>" in body
            return
        expected = {"heading": f"{greeting}, {name}", "detail": detail}
        if variant == 1:
            assert head.get_content_type() == "application/json"
        else:
            assert head.get_content_type() == media
            expected = {"version": 1, "language": language, "message": expected}
        assert json.loads(body) == expected, body

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(reader, range(225)))
    base = "/fr/shelf"
    for suffix, status in [
        ("?_format=transcript", 406),
        ("?_format=json&_format=shelf-json", 400),
        ("?name=%ff", 400),
        ("?count=2&a=b&c=d&e=f&g=h", 413),
    ]:
        result, head, _ = request(port, base + suffix, ("Accept", media))
        assert result == status and head["Vary"] == "Accept", (suffix, result, head)
    assert request(port, base, ("Accept", "image/*"))[0] == 406
    assert request(port, base, ("Accept", "application/*;q=0,text/html;q=0"))[0] == 406
    result, head, body = request(port, base + "/download?_format=html", method="HEAD")
    assert result == 200 and head.get_content_type() == media and not body
    assert head["Vary"] is None and head["Content-Disposition"].startswith("attachment;")
    result, head, body = request(port, base + "/download?count=invalid", ("Accept", "text/html"))
    assert result == 422 and head.get_content_type() == media and head["Content-Disposition"] is None
    assert json.loads(body)["message"]["detail"] == "Saisissez un entier positif ou nul."
    assert request(port, "/zz/shelf/download")[0] == 404

    # The three actions share an identical media list and renderers.
    # Only their handling of ties and a mixed wildcard changes.
    def policy_request(n):
        lang = ("en", "fr", "pl")[(n // 8) % 3]
        mixed = [("Accept", "application/json"), ("Accept", "*/*;q=0.1")]
        tie = [("Accept", "application/json, text/html")]
        suffix, requested, expected = [
            ("", tie, "text/html"),
            ("/reader", tie, "application/json"),
            ("", mixed, "application/json"),
            ("/reader", mixed, "application/json"),
            ("/browser", mixed, "text/html"),
            # HTML is excluded. At equal quality the wildcard for the
            # vendor edition comes before the exact range governing JSON.
            ("/browser", [("Accept", "text/*;q=0,*/*,application/json")], media),
            ("/browser", [("Accept", 'application/json;note="x,*/*"')], "application/json"),
            ("/browser?_format=shelf-json", mixed, media),
        ][n % 8]
        code, head, payload = request(port, f"/{lang}/shelf{suffix}", *requested)
        actual = head.get_content_type()
        assert code == 200 and actual == expected, (suffix, requested, code, expected, actual)
        assert head["Content-Language"] == lang and head["Vary"] == "Accept"
        if expected == "text/html":
            assert f'<article lang="{lang}">' in payload
        elif expected == media:
            assert json.loads(payload)["language"] == lang
        else:
            assert set(json.loads(payload)) == {"heading", "detail"}

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(policy_request, range(72)))


def check_labels(port):
    # Single ranges can split a UTF-8 code point. Read bytes until reassembled.
    def fetch(path, headers=None, method="GET"):
        with closing(HTTPConnection(HOST, port, timeout=5)) as client:
            client.request(method, path, headers=headers or {})
            reply = client.getresponse()
            return reply.status, reply.headers, reply.read()

    sources = {}
    for language, unit in (("en", "22 books"), ("fr", "22 livres"), ("pl", "22 książki")):
        path = f"/{language}/labels.txt"
        status, head, body = fetch(path)
        assert status == 200 and head["Content-Language"] == language
        assert head.get_content_type() == "text/plain" and head.get_content_charset() == "utf-8"
        assert head["Accept-Ranges"] == "bytes" and head["Content-Length"] == str(len(body))
        assert head["Vary"] == "Accept-Encoding" and head["Content-Encoding"] is None
        assert f'filename="labels-{language}.txt"' in head["Content-Disposition"]
        lines = body.decode("utf8").splitlines()
        assert len(lines) == 101 and lines[22] == unit
        tag = head["ETag"]
        assert tag.startswith('"') and tag.endswith('"')
        sources[language] = body, tag
        status, metadata, empty = fetch(path, {"Range": "bytes=40-50"}, "HEAD")
        assert status == 200 and metadata["Content-Length"] == str(len(body)) and not empty
        assert metadata["ETag"] == tag and metadata["Content-Range"] is None
        status, cached, empty = fetch(path, {"Range": "bytes=1-", "If-None-Match": tag})
        assert status == 304 and cached["ETag"] == tag and not empty
        assert cached["Content-Disposition"] is None and cached["Vary"] == "Accept-Encoding"
        status, rejected, empty = fetch(path, {"If-None-Match": tag, "Accept-Encoding": "gzip, identity;q=0"})
        assert status == 406 and rejected["ETag"] is None and rejected["Vary"] == "Accept-Encoding" and not empty
        status, refused, empty = fetch(path, {"Range": f"bytes={len(body)}-"})
        assert status == 416 and refused["Content-Range"] == f"bytes */{len(body)}" and not empty
        assert refused["Content-Disposition"] is None
    assert len({tag for _, tag in sources.values()}) == 3

    def resume(index):
        language = ("en", "fr", "pl")[index % 3]
        path = f"/{language}/labels.txt"
        body, tag = sources[language]
        # In Polish, cut inside the first two-byte ą.
        split = body.index("ą".encode()) + 1 if language == "pl" else 23 + index
        status, initial, first = fetch(path, {"Range": f"bytes=0-{split - 1}"})
        assert status == 206 and initial["ETag"] == tag
        assert initial["Content-Range"] == f"bytes 0-{split - 1}/{len(body)}"
        status, final, second = fetch(path, {"Range": f"bytes={split}-", "If-Range": tag})
        assert status == 206 and final["Content-Range"] == f"bytes {split}-{len(body) - 1}/{len(body)}"
        assert first + second == body and len(first) == split
        # A different edition cannot complete a saved prefix.
        other = sources[("fr", "pl", "en")[index % 3]][1]
        status, reset, whole = fetch(path, {"Range": f"bytes={split}-", "If-Range": other})
        assert status == 200 and whole == body and reset["Content-Range"] is None

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(resume, range(36)))
    assert fetch("/zz/labels.txt")[0] == 404
    assert fetch("/fr/labels.txt", {"Range": "bytes=0-2", "If-Match": '"expired"'})[0] == 412


def unused_port():
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return probe.getsockname()[1]


def exercise(env, scenario, *args):
    port = unused_port()
    with subprocess.Popen([BINARY, *args], env=dict(env, BLOOD_PORT=str(port))) as process:
        try:
            until = time.monotonic() + 10
            while process.poll() is None and time.monotonic() < until:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.01)
            else:
                raise RuntimeError("language example did not start")
            scenario(port)
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
        assert process.returncode == 0, process.returncode


def main():
    env = dict(os.environ, BLOOD_PORT=str(unused_port()), BLOOD_LOCALES=str(FILES))
    # Template export is a read-only operation, independent of existing
    # catalogs and the listener configuration.
    unavailable = dict(env, BLOOD_PORT="invalid", BLOOD_LOCALES=str(FILES / "absent"))
    expected = {
        "default": ["Welcome, %{name}", "%{count} book"],
        "errors": ["Enter a non-negative whole number."],
    }
    for domain, ids in expected.items():
        output = subprocess.check_output([BINARY, "template", domain], env=unavailable, timeout=5)
        lines = output.decode("utf8").splitlines()
        assert [json.loads(s[6:]) for s in lines if s.startswith("msgid ")] == ["", *ids]
        assert ('msgid_plural "%{count} books"' in lines) == (domain == "default")
        assert ('msgstr[1] ""' in lines) == (domain == "default")
    assert subprocess.run([BINARY, "template", "missing"], env=unavailable,
                          capture_output=True, timeout=5).returncode == 2
    exercise(env, check)
    exercise(env, check_preview, "preview")
    exercise(env, check_editions, "edition")
    exercise(env, check_labels, "labels")

    with TemporaryDirectory() as directory:
        dest = shutil.copytree(FILES, Path(directory) / "locales")
        env["BLOOD_LOCALES"] = str(dest)
        errors = dest / "pl/LC_MESSAGES/errors.po"
        errors.write_bytes(subprocess.check_output([BINARY, "template", "errors"], env=unavailable, timeout=5))
        incomplete = subprocess.run([BINARY], env=env, capture_output=True, timeout=5)
        assert incomplete.returncode == 2 and b"Incomplete pl translations" in incomplete.stderr, incomplete
        for contents in (b"msgid \"no translation\"\n", b"\xff", b"x" * 1048577, None):
            if contents is None:
                errors.unlink()
            else:
                errors.write_bytes(contents)
            broken = subprocess.run([BINARY], env=env, capture_output=True, timeout=5)
            assert broken.returncode == 2 and b"pl/LC_MESSAGES/errors.po" in broken.stderr, broken
    print("300 language selections, 48 followed redirects, 120 layout and feed choices, 150 editions, 75 typed fallbacks, 72 Accept policy requests, 36 resumed downloads and startup validation passed")


if __name__ == "__main__":
    main()
