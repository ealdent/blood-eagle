"""Run one Git consumer against its in-process handlers and bounded HTTP server."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CAPS = "[.Clock, .Fs, .Net, .Process, .Random, .Scheduler]"


def manifest():
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    version = re.search(r'toolchain: "([^"]+)"', (ROOT / "workspace.blood").read_text())[1]

    def dep(name, path, caps=CAPS):
        source = f'.Git {{ url: "{ROOT.as_uri()}", rev: "{rev}", path: "pkg/{path}" }}'
        return f'Dep {{ name: "{name}", source: {source}, caps: {caps} }}'

    return f'''Package {{
    name: "postage"
    entry: "postage.main"
    toolchain: "{version}"
    deps: [
        {dep("routes", "routes")}
        {dep("controller", "controller")}
        {dep("endpoint", "endpoint")}
        {dep("session", "session")}
        {dep("views", "views", "[]")}
        {dep("changes", "changes", "[]")}
        {dep("formdata", "views/formdata", "[]")}
        Dep {{ name: "html", source: .Blood, caps: [] }}
        Dep {{ name: "http", source: .Blood, caps: {CAPS} }}
    ]
    test_deps: [
        {dep("testkit", "testkit")}
        {dep("endpointtest", "testkit/endpoint")}
    ]
    grants: [
        Grant {{ via: ["session", "token"], caps: [.Random] }}
        Grant {{ via: ["http", "schedule"], caps: [.Clock] }}
        Grant {{ via: ["http", "tls"], caps: [.Fs] }}
        Grant {{ via: ["http", "tls.io"], caps: [.Fs, .Net] }}
    ]
}}
'''


@contextmanager
def listener(binary, env):
    with socket.socket() as chosen:
        chosen.bind(("127.0.0.1", 0))
        port = chosen.getsockname()[1]
    with subprocess.Popen([binary], cwd=binary.parent,
                          env=dict(env, BLOOD_PORT=str(port), BLOOD_THREADS="4")) as process:
        try:
            end = monotonic() + 15
            while process.poll() is None and monotonic() < end:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(0.02)
            else:
                raise RuntimeError(f"postage listener did not start, exit {process.poll()}")
            yield port
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                assert process.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                raise


def request(port, method, path, status, data=None, *, version=True, worker=False, headers=None, jar=None,
            dispatched=True):
    headers = dict(headers or {})
    if version:
        headers["X-Quote-Version"] = "1"
    if data is not None:
        headers.setdefault("Content-Type", "application/json")
    if jar is not None:
        authority = headers.get("Host", f"127.0.0.1:{port}")
        selection = Request(f"http://{authority}{path}", method=method)
        jar.add_cookie_header(selection)
        if selection.has_header("Cookie"):
            headers["Cookie"] = selection.get_header("Cookie")
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=data, headers=headers)
        res = conn.getresponse()
        if jar is not None:
            jar.extract_cookies(res, selection)
        body = res.read()
        # Editor HTML includes an anti-forgery token. Keep response bytes out of failures.
        assert res.status == status, (method, path, res.status, status)
        assert res.getheader("Vary") == (None if status == 413 and not worker else "X-Quote-Version")
        assert res.getheader("Cache-Control") == ("no-store" if worker else None)
        stamp = res.getheader("X-Request-Id")
        if not dispatched or status == 412 or (status == 413 and not worker):
            assert stamp is None
        else:
            assert stamp and stamp.isdigit()
        return res.headers, body, int(stamp or 0)
    finally:
        conn.close()


def order(port, units):
    jar = CookieJar()
    headers, _, created = request(port, "POST", "/parcels", 303, json.dumps({"units": units}),
                                  worker=True, jar=jar)
    assert headers["Location"] == "/quote"
    cookie = headers["Set-Cookie"]
    assert cookie == f"units={units}; Path=/quote; HttpOnly; SameSite=Lax"
    # Let an independent cookie jar select the wire header, including
    # the nondefault TCP port and the exact Path boundary.
    assert [(c.domain, c.path) for c in jar] == [("127.0.0.1", "/quote")]
    outside = Request(f"http://127.0.0.1:{port}/quote-preview")
    jar.add_cookie_header(outside)
    assert not outside.has_header("Cookie")
    result, body, shown = request(port, "GET", "/quote", 200, jar=jar)
    assert result["Content-Type"].startswith("application/json")
    assert json.loads(body) == {"cents": 200 + units * 12}
    assert created < shown
    return created, shown


def label_proof(port, n):
    path = "/labels/preview?"
    fields = {"tag": "📦", "note": "A\r\nB📦", "copies": str(n)}
    _, reply, stamp = request(port, "GET", path + urlencode(fields), 200, version=False, worker=True)
    assert f"<output>{n} × 📦</output>".encode() in reply
    fields["tag"] = "📦📦📦"
    fields["note"] += "C"
    fields["copies"] = "1e1"
    _, refused, bad = request(port, "GET", path + urlencode(fields), 422, version=False, worker=True)
    assert refused.count(b'aria-invalid="true"') == 3
    assert b'value="1e1"' in refused and b'maxlength="5"' in refused
    assert b"<output>" not in refused and b'type="number"' not in refused
    return stamp, bad


def sorted_rates(port, n):
    jar = CookieJar()
    _, _, created = request(port, "POST", "/parcels", 303, json.dumps({"units": n}), worker=True, jar=jar)
    stamps = [created]
    services = [("service[]", value) for value in ("air", "pickup", "ground")]
    cover = [("insured", "false")]
    extra = 50 if n % 2 else 0
    if extra:
        cover.append(("insured", "true"))
    path = "/quote/delivery?" + urlencode(services + cover)
    for order, names in (("service", ["ground", "air", "pickup"]), ("price", ["pickup", "ground", "air"])):
        _, body, stamp = request(port, "GET", path + "&order=" + order, 200,
                                 version=False, worker=True, jar=jar)
        stamps.append(stamp)
        assert re.findall(r'<tr id="offer-([a-z]+)">', body.decode()) == names
        for cents in (0, 200 + 12 * n + extra, 500 + 40 * n + extra):
            assert f"<output>{cents} cents</output>".encode() in body
        assert body.count(b'<button type="submit" name="service[]"') == len(services)
        assert b'<tbody id="quotes">' in body
    # Reopen the sorted table from an independent client with no cookie jar.
    hrefs = re.findall(r'<a href="(/rates/shared\?[^"]+)"', body.decode())
    assert len(hrefs) == 1
    share = unescape(hrefs[0])
    fields = parse_qs(urlsplit(share).query, strict_parsing=True)
    assert len(fields) == 9
    for i, service in enumerate(("pickup", "ground", "air")):
        assert fields[f"choice[{i}][service]"] == [service]
        assert fields[f"choice[{i}][units]"] == [str(n)]
        assert fields[f"choice[{i}][insured]"] == ["true" if extra else "false"]
    headers, reopened, shared = request(port, "GET", share, 200, version=False, worker=True)
    stamps.append(shared)
    assert headers.get("Set-Cookie") is None
    amounts = [int(value) for value in re.findall(rb"<output>(\d+) cents</output>", reopened)]
    assert amounts == [0, 200 + 12 * n + extra, 500 + 40 * n + extra]

    def changed_query():
        return "/rates/shared?" + urlencode(fields, doseq=True)

    fields["choice[1][units]"] = ["2+5"]
    fields["choice[2][units]"] = ["51"]
    _, refused, stamp = request(port, "GET", changed_query(), 422, version=False, worker=True)
    stamps.append(stamp)
    assert b"<output>" not in refused
    assert b'value="2+5"' in refused and b'value="51"' in refused
    assert refused.count(b'aria-invalid="true"') == 2
    fields["choice[1][units]"] = [str(n + 1)]
    fields["choice[2][units]"] = [str(n + 2)]
    _, updated, stamp = request(port, "GET", changed_query(), 200, version=False, worker=True)
    stamps.append(stamp)
    amounts = [int(value) for value in re.findall(rb"<output>(\d+) cents</output>", updated)]
    assert amounts == [0, 200 + 12 * (n + 1) + extra, 500 + 40 * (n + 2) + extra]
    _, _, bad = request(port, "GET", path + "&order=service&order=price", 400,
                        version=False, worker=True, jar=jar)
    stamps.append(bad)
    return stamps


def price(port, n):
    # Keep all routes on the same handler. Reach the same inputs in
    # different scopes while other requests are being processed.
    target, zone, expected = (
        ("ground/full/3", "ground", 236),
        ("air/full/3", "air", 620),
        ("air/sample/3", "air", None),
        ("air/sample/2", "air", 90),
        ("air/full/51", "air", None),
        ("ground/full/51", "ground", 812),
        ("ground/full/0", "ground", None),
        ("air/full/2", "air", 580),
    )[n % 8]
    path = f"/rates/{target}?max_units=1000&per_unit=0"
    code = 422 if expected is None else 200
    headers, body, stamp = request(port, "GET", path, code, worker=True, headers={"Max-Units": "1000"})
    assert headers["X-Rate-Zone"] == zone
    if expected is None:
        assert body == b""
    else:
        assert json.loads(body) == {"cents": expected}
    return stamp


class QuoteForms(HTMLParser):
    def __init__(self, page, action="/quote"):
        super().__init__()
        self.action = action
        self.meta_token = None
        self.forms = []
        self.current = None
        self.feed(page.decode("utf-8"))
        self.close()
        assert len(self.forms) == 2
        self.edit, self.clear = self.forms
        assert self.edit["_method"] == "patch" and self.clear["_method"] == "delete"
        assert self.edit["_csrf_token"] and self.edit["_csrf_token"] == self.clear["_csrf_token"]

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("name") == "csrf-token":
            assert self.meta_token is None
            self.meta_token = attrs["content"]
        elif tag == "form":
            assert attrs["method"] == "post" and attrs["action"] == self.action
            assert self.current is None
            self.current = {}
        elif tag == "input" and self.current is not None:
            name = attrs["name"]
            assert name not in self.current
            self.current[name] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.forms.append(self.current)
            self.current = None


def edit_quote(port, units, regional=False):
    # Half the editors submit through a POST-only parent. Both routes
    # share the same cookie, pricing, effective middleware and handler IDs.
    office = "/quote/desks/North%20%2B%20West" if regional else ""
    edit = office + "/edit" if office else "/quote/edit"
    target = office + "/quote"
    marker = "North + West" if regional else None
    jar = CookieJar()
    stamps = []

    def editor():
        _, body, stamp = request(port, "GET", edit, 200, jar=jar, version=False, worker=True)
        stamps.append(stamp)
        return QuoteForms(body, target)

    def send(fields, verb, status=303, path=target):
        headers, _, stamp = request(port, "POST", path, status, urlencode(fields), worker=True,
                                    version=False, jar=jar, dispatched=status in (303, 404),
                                    headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert headers["X-Received-Method"] == "POST"
        assert headers.get("X-Quote-Desk") == marker
        if stamp:
            stamps.append(stamp)
            assert headers["X-Quote-Guard"] == "quantity"
        else:
            assert "X-Quote-Guard" not in headers and "Set-Cookie" not in headers
        if status == 303:
            assert headers["Location"] == "/quote/edit"
            assert headers["X-Quote-Action"] == verb
        else:
            assert "X-Quote-Action" not in headers

    forms = editor()
    assert not forms.edit["units"]
    values = dict(forms.edit, units=str(units))
    send(dict(values, _csrf_token="wrong"), None, 403)
    send([*values.items(), ("_csrf_token[]", "compound")], None, 400)
    send([*values.items(), ("_method", "delete")], None, 400)
    send(dict(values, padding="x" * 220), None, 413)
    path = target + "?_method=delete&units=1000"
    assert forms.meta_token == (values["_csrf_token"] if regional else None)
    if regional and units % 4 == 0:
        # Reuse the issued token with the session's cookies. The same POST
        # can return a JSON estimate even though HTML writes redirect.
        body = json.dumps({"_method": "PATCH", "units": units})
        request(port, "POST", path, 403, body, version=False, jar=jar, worker=True, dispatched=False)
        headers, result, stamp = request(port, "POST", path, 200, body,
                                         headers={"X-CSRF-Token": forms.meta_token},
                                         version=False, jar=jar, worker=True)
        assert headers["X-Quote-Desk"] == marker
        assert headers["X-Received-Method"] == "POST" and headers["X-Quote-Action"] == "PATCH"
        assert headers["X-Quote-Guard"] == "quantity" and "Location" not in headers
        assert headers.get_content_type() == "application/json"
        assert json.loads(result) == {"cents": 200 + 12 * units}
        stamps.append(stamp)
        large = json.dumps({"_method": "delete", "padding": "x" * 256})
        request(port, "POST", target, 413, large, headers={"X-CSRF-Token": forms.meta_token},
                version=False, jar=jar, worker=True, dispatched=False)
    else:
        send(values, "PATCH", path=path)
    assert editor().edit["units"] == str(units)
    _, shown, stamp = request(port, "GET", "/quote", 200, jar=jar)
    stamps.append(stamp)
    assert json.loads(shown) == {"cents": 200 + units * 12}

    # The same editor session may request data for an optional dashboard.
    # A direct navigation does not receive the JavaScript representation.
    fetch = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Dest": "empty"}
    xhr = {"X-Requested-With": "XMLHttpRequest", "Origin": f"http://127.0.0.1:{port}"}
    for method, fields, status in (
        ("GET", {}, 403), ("HEAD", {}, 403), ("GET", fetch, 200), ("GET", xhr, 200),
    ):
        head, result, stamp = request(port, method, "/quote/estimate.js", status, version=False,
                                      worker=True, jar=jar, headers=fields)
        stamps.append(stamp)
        assert head["Cross-Origin-Resource-Policy"] == "same-origin"
        assert head["X-Content-Type-Options"] == "nosniff"
        assert "Set-Cookie" not in head
        if status == 200:
            assert head.get_content_type() == "text/javascript"
            assert result == b"const postageEstimate = " + shown + b";"
        else:
            assert not result

    # Native PUT keeps its verb even if the form tries to override it.
    token = values["_csrf_token"]
    headers, _, stamp = request(port, "PUT", "/quote", 303, "_method=delete&units=37",
                                headers={"X-CSRF-Token": token, "Content-Type": "application/x-www-form-urlencoded"},
                                worker=True, jar=jar)
    assert headers["X-Received-Method"] == headers["X-Quote-Action"] == "PUT"
    stamps.append(stamp)

    parts = {"_csrf_token": token, "_method": "put", "units": str(units + 1)}
    data = b"".join(f'--m\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                    for name, value in parts.items()) + b"--m--\r\n"
    headers, _, stamp = request(port, "POST", target, 303, data, worker=True, jar=jar, version=False,
                                headers={"Content-Type": "multipart/form-data; boundary=m"})
    assert headers["X-Quote-Action"] == "PUT" and headers["X-Received-Method"] == "POST"
    assert headers.get("X-Quote-Desk") == marker
    stamps.append(stamp)
    changed = editor()
    assert changed.edit["units"] == str(units + 1)
    send(changed.clear, "DELETE")
    send(changed.clear, None, 404)
    assert not editor().edit["units"]
    assert stamps == sorted(stamps)
    return stamps


def preview_proofs(port, size):
    """Exercise the real multipart worker with an independent session per client."""
    path = "/quote/proofs"
    jar = CookieJar()
    _, page, opened = request(port, "GET", path, 200, version=False, jar=jar, worker=True)
    stamps = [opened]
    matches = re.findall(rb'name="_csrf_token" value="([^"]+)"', page)
    assert len(matches) == 1
    token = matches[0]
    assert b'name="parcel[proofs][]"' in page and b'enctype="multipart/form-data"' in page
    assert b'name="parcel[label]"' in page and b"<script" not in page
    headers = {"Content-Type": "multipart/form-data; boundary=packet"}

    def file(name, payload, field="parcel[proofs][]"):
        return (f'--packet\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
                f'Content-Type: application/octet-stream\r\n\r\n').encode() + payload + b"\r\n"

    def preview(parts, expected, csrf=token):
        data = (b'--packet\r\nContent-Disposition: form-data; name="_csrf_token"\r\n\r\n'
                + csrf + b"\r\n" + b"".join(parts) + b"--packet--\r\n")
        head, content, stamp = request(port, "POST", path, expected, data, version=False, worker=True,
                                       jar=jar, headers=headers)
        stamps.append(stamp)
        assert "Set-Cookie" not in head and b"same.bin" not in content
        return content

    blank = file("", b"")
    proof = file("same.bin", bytes([0xff]) * size)
    assert b'aria-invalid="true"' in preview([blank], 422)
    assert not preview([proof], 403, b"different")
    label = file("slip.txt", b"post", "parcel[label]")
    report = preview([proof, label, file("same.bin", b""), file("last.bin", b"\x00\xff")], 200)
    assert f"<ol><li>{size} bytes</li><li>0 bytes</li><li>2 bytes</li></ol>".encode() in report
    assert f"Total of {size + 6} bytes".encode() in report and b"slip.txt" not in report
    assert not preview([proof, blank], 400)
    assert not preview([file("big", b"x" * 193)], 413)
    assert b"Total of 0 bytes" in preview([file("empty", b"")], 200)
    assert stamps == sorted(stamps)
    return stamps


def preference_saves(port, n):
    """Independent jars submit, clear and edit just one list at a time."""
    path = "/quote/preferences"
    events = "prefs[events][]"
    days = "prefs[days][]"
    jar = CookieJar()
    stamps = []

    def read(updates, groups):
        _, body, stamp = request(port, "GET", path, 200, version=False, worker=True, jar=jar)
        stamps.append(stamp)
        assert f"<output>{updates} of 3 updates, {groups} of 2 day groups</output>".encode() in body
        tokens = re.findall(rb'name="_csrf_token" value="([^"]+)"', body)
        assert len(tokens) == 3 and len(set(tokens)) == 1
        return tokens[0]

    token = read(1, 1)

    def save(field, values, status=303, *, marker=True, csrf=token, intents=()):
        pairs = [("_csrf_token", csrf)]
        if marker:
            pairs.append((field, ""))
        pairs.extend((field, value) for value in values)
        pairs.extend(("intent", action) for action in intents)
        head, body, stamp = request(port, "POST", path, status, urlencode(pairs), version=False,
                                    worker=True, jar=jar, headers={"Content-Type": "application/x-www-form-urlencoded"})
        stamps.append(stamp)
        if status == 303:
            assert head["Location"] == path and "Set-Cookie" in head
            assert b"Review delivery preferences" in body
        else:
            assert "Location" not in head and "Set-Cookie" not in head
            if status == 200:
                assert b"Preview only." in body
                assert f"<output>{len(values)} of 3 updates, 1 of 2 day groups</output>".encode() in body
            elif status == 422:
                assert b'role="alert"' in body and b'aria-invalid="true"' in body
            else:
                assert not body

    chosen = ["sent", "arrived"] if n % 2 else []
    available = ["weekday", "sat"] if n % 3 else []
    save(events, chosen, 200, intents=("preview",))
    save(events, chosen, 400, intents=("preview", "save"))
    read(1, 1)
    save(events, chosen, intents=("save",))
    read(len(chosen), 1)
    save(days, available)
    read(len(chosen), len(available))
    save(events, ["packed", "sent", "arrived"], 422)
    save(events, ["archived"], 422)
    save(days, ["sat", "sat"], 422)
    save(events, ["sent"], 400, marker=False)
    save(days, [], 403, csrf=b"different")
    read(len(chosen), len(available))
    save(events, [])
    read(0, len(available))
    head, _, stamp = request(port, "POST", path + "/reset", 303, urlencode({"_csrf_token": token}),
                             version=False, worker=True, jar=jar,
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert head["Location"] == path and "Set-Cookie" in head
    stamps.append(stamp)
    read(1, 1)
    assert stamps == sorted(stamps)
    return stamps


def exercise(port):
    request(port, "POST", "/parcels", 412, '{"units":5}', version=False)
    request(port, "POST", "/parcels", 413, "1" * 49)
    assert request(port, "POST", "/parcels", 422, '{"units":0}', worker=True)[2] == 1
    assert order(port, 5) == (2, 3)
    assert request(port, "GET", "/quote", 404)[2] == 4
    label = {"name": "A & B / café", "tags": ["z", "a#b", "z"]}
    data = urlencode({"service": "ignored", "label[name]": label["name"], "label[tags][]": label["tags"]},
                     doseq=True, safe="[]")
    service = "next day + evening"
    url = "/labels?label[name]=ignored&" + urlencode({"service": service})
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    _, body, stamp = request(port, "PATCH", url, 200, data, worker=True, headers=form)
    assert stamp == 5 and json.loads(body) == {"service": service, "label": label}
    assert request(port, "PATCH", f"/labels?service=b&{data}", 422, worker=True)[2] == 6
    assert request(port, "PATCH", "/labels", 422, data, worker=True, headers=form)[2] == 7
    with ThreadPoolExecutor(max_workers=6) as pool:
        pairs = pool.map(lambda n: order(port, n), range(1, 25))
        stamps = sorted(i for pair in pairs for i in pair)
    assert stamps == list(range(8, 56)), stamps

    # This URL belongs to the configured public origin, independent of Host.
    # Emulate only the proxy's path rewrite, always connect to the listener.
    publish = {"Host": "other.example", "X-Publish": "1"}
    headers, _, created = request(port, "POST", "/parcels", 303, '{"units":7}', worker=True, headers=publish)
    location = urlsplit(headers["Location"])
    assert created == 56 and "Set-Cookie" not in headers
    assert (location.scheme, location.netloc) == ("https", "postage.example:8443")
    assert location.path == "/edge/shops/A%2BB/quotes/7"
    assert location.query == "tag=app&tag=m%20%23" and location.fragment == "rate%201"
    target = location.path.removeprefix("/edge") + "?" + location.query
    _, body, shown = request(port, "GET", target, 200, worker=True)
    assert shown == 57 and json.loads(body) == {"cents": 284}
    assert request(port, "GET", "/shops/elsewhere/quotes/7", 404, worker=True)[2] == 58

    # Encode an independent multipart message with a same-named text
    # field, ordered tags, UTF-8 punctuation and a non-UTF-8 file.
    parts = [("label[name]", "20% + & café"), ("label[tags][]", "z"),
             ("label[tags][]", "a#b"), ("label[tags][]", "z"), ("proof", "value")]
    text = b"".join(f'--m\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                    for name, value in parts)
    binary = (b'--m\r\nContent-Disposition: form-data; name="proof"; filename="postage.bin"\r\n'
              b'Content-Type: application/octet-stream\r\n\r\n\x00proof\r\n\xff\r\n')
    end = b"--m--\r\n"
    proof = "/proof?" + urlencode({"service": "A + B"})
    multipart = {"Content-Type": "multipart/form-data; boundary=m"}
    _, result, stamp = request(port, "PUT", proof, 200, text + binary + end, worker=True, headers=multipart)
    assert stamp == 59 and json.loads(result) == {
        "preview": {"service": "A + B", "label": {"name": "20% + & café", "tags": ["z", "a#b", "z"]}},
        "bytes": 9,
    }
    assert request(port, "PUT", proof, 422, text + end, worker=True, headers=multipart)[2] == 60

    # Emulate Host values arriving through a reverse proxy. The HTTP
    # connection still uses the same ephemeral port on loopback.
    jar = CookieJar()
    headers, _, created = request(port, "POST", "/parcels", 303, '{"units":8}',
                                  worker=True, headers={"Host": "shop.example.test:80"}, jar=jar)
    assert created == 61 and headers["Location"] == "/quote"
    assert [(c.domain, c.path) for c in jar] == [("shop.example.test", "/quote")]
    for stamp, host in enumerate(("shop.example.test", "shop.example.test:4086"), start=62):
        _, body, shown = request(port, "GET", "/quote", 200, headers={"Host": host}, jar=jar)
        assert shown == stamp and json.loads(body) == {"cents": 296}
    guest = {"Host": "other.example.test"}
    assert request(port, "GET", "/quote", 404, headers=guest, jar=jar)[2] == 64

    with ThreadPoolExecutor(max_workers=6) as pool:
        stamps = sorted(pool.map(lambda n: price(port, n), range(32)))
    assert stamps == list(range(65, 97)), stamps
    with ThreadPoolExecutor(max_workers=6) as pool:
        flows = pool.map(lambda n: edit_quote(port, n, n % 2 == 0), range(1, 13))
        stamps = sorted(stamp for flow in flows for stamp in flow)
    assert stamps == list(range(97, 265)), stamps
    with ThreadPoolExecutor(max_workers=6) as pool:
        flows = pool.map(lambda n: preview_proofs(port, n), range(1, 13))
        stamps = sorted(stamp for flow in flows for stamp in flow)
    assert stamps == list(range(265, 349)), stamps
    with ThreadPoolExecutor(max_workers=6) as pool:
        flows = pool.map(lambda n: preference_saves(port, n), range(12))
        stamps = sorted(stamp for flow in flows for stamp in flow)
    assert stamps == list(range(349, 565)), stamps
    with ThreadPoolExecutor(max_workers=6) as pool:
        flows = pool.map(lambda n: sorted_rates(port, n), range(1, 13))
        stamps = sorted(stamp for flow in flows for stamp in flow)
    assert stamps == list(range(565, 649)), stamps
    with ThreadPoolExecutor(max_workers=6) as pool:
        flows = pool.map(lambda n: label_proof(port, n), range(1, 13))
        stamps = sorted(stamp for flow in flows for stamp in flow)
    assert stamps == list(range(649, 673)), stamps
    # The document preview and the four-row editor have distinct larger
    # envelopes. All three limits still apply before worker dispatch.
    request(port, "POST", "/quote/parcels", 413, b"x" * 1537, version=False,
            headers={"Content-Type": "application/x-www-form-urlencoded"})
    request(port, "POST", "/quote/proofs", 413, b"x" * 2049, version=False, headers=multipart)
    request(port, "PUT", proof, 413, b"x" * 513, headers=multipart)


def browser(port, env):
    # Keep per-action timeouts. Counting the entire suite, sharing one CPU
    # with a compiler can take a Chromium run past four minutes.
    command = ["node", HERE / "browser.mjs", str(port)]
    with subprocess.Popen(command, env=env) as process:
        try:
            status = process.wait(timeout=420)
        finally:
            if process.poll() is None:
                # Let Playwright close its Chromium subprocess on SIGTERM.
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
        if status:
            raise subprocess.CalledProcessError(status, command)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--browser", action="store_true",
                     help="check native forms, same-origin JSON edits and the optional dashboard in Chromium")
    cli.add_argument("--interactive", action="store_true",
                     help="keep the loopback listener open for manual review until Enter")
    options = cli.parse_args()
    with TemporaryDirectory(prefix="eagle-postage-") as directory:
        app = Path(directory)
        subprocess.run(["git", "init", "-q"], cwd=app, check=True)
        (app / "package.blood").write_text(manifest())
        for source in HERE.glob("*.blood"):
            shutil.copy(source, app)
        env = dict(os.environ, BLOOD_PKG_ALLOW_LOCAL="1")
        for args in (("pkg", "lock"), ("pkg", "fetch", "--frozen"),
                     ("test", "--engine", "native", "--frozen", "--all-errors"),
                     ("build", "postage.main", "--dev", "--frozen", "-o", "postage")):
            subprocess.run(["blood", *args], cwd=app, env=env, check=True)
        compare(app / "postage", env, options)


def compare(binary, env, options):
    env.pop("GH_TOKEN", None)
    with listener(binary, env) as port:
        exercise(port)
        if options.browser:
            browser(port, env)
        if options.interactive:
            origin = f"http://127.0.0.1:{port}"
            print(f"Estimate editor at {origin}/quote/edit")
            print(f"Label preview at {origin}/labels/preview", flush=True)
            try:
                input("Press Enter to stop the listener and remove the temporary app.\n")
            except (EOFError, KeyboardInterrupt):
                pass
    print("Postage client and two-worker listener passed, including uploads,"
          " a public redirect, scoped cookies, 24 orders, 32 prices, six mounted editors, three JSON saves,"
          " 12 private dashboard sessions, 12 label proofs,"
          " 12 multipart previews, 12 preference previews and saves,"
          " and 12 sorted comparisons shared without cookies and corrected across six clients.")


if __name__ == "__main__":
    main()
