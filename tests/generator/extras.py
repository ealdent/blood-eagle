"""Build an external native release and use HTTP and channel transports."""

import json
import os
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit
from pathlib import Path
from tempfile import TemporaryDirectory

from resources import Inputs
from fresh import command, describe, eagle, listener, request


def create(root):
    eagle(root, "new", "messenger")
    project = root / "messenger"
    eagle(project, "gen.notifier", "Accounts", "User", "welcome", "verify_address")
    eagle(project, "gen.release")
    eagle(project, "gen.auth", "Accounts", "User", "users")
    eagle(project, "gen.socket", "User")
    eagle(project, "gen.channel", "Room")
    eagle(project, "gen.presence", "Room")
    eagle(project, "gen.channel", "Feed")
    eagle(project, "gen.channel", "Room", code=2)
    eagle(project, "deps")
    return project


def poll(port, query, message=None):
    target = "/socket/longpoll?vsn=2.0.0&" + query
    if message is None:
        status, headers, response = request(port, "GET", target)
    else:
        status, headers, response = request(port, "POST", target, json.dumps(message),
                                            {"Content-Type": "application/x-ndjson"})
    assert status == 200 and headers["Cache-Control"] == "no-store"
    reply = json.loads(response)
    return reply["status"], reply["token"], [json.loads(event) for event in reply["messages"]]


def account_flow(port, mailbox, password, *, suffix=".json", parse=lambda p: json.loads(p.read_text())):
    cookies = SimpleCookie()

    def cookie_header():
        return "; ".join(f"{key}={item.value}" for key, item in cookies.items())

    def visit(path, fields=None):
        headers = {"Cookie": cookie_header()}
        body = None
        if fields is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Origin"] = f"http://127.0.0.1:{port}"
            body = urlencode(fields)
        # Keep the configured password work on a shared, unoptimized build.
        timeout = 180 if path in ("/users/password/login", "/users/settings/password") else 5
        status, received, page = request(
            port, "GET" if fields is None else "POST", path, body, headers, timeout=timeout,
        )
        for cookie in received.get_all("Set-Cookie", []):
            cookies.load(cookie)
        assert received["Referrer-Policy"] == "strict-origin"
        return status, page

    def form(path):
        status, page = visit(path)
        assert status == 200
        return Inputs(page).values

    def proof(address):
        files = list(mailbox.glob("*" + suffix))
        if os.name == "posix":
            assert mailbox.stat().st_mode & 0o077 == 0
            assert all(path.stat().st_mode & 0o077 == 0 for path in files)
        records = [parse(p) for p in files]
        messages = [message["body"] for message in records if message["address"] == address]
        assert len(messages) == 1
        url = urlsplit(messages[0])
        assert url.netloc == f"127.0.0.1:{port}" and url.scheme == "http"
        # Following the link does not sign in without a protected form POST.
        return form(url.path + "?" + url.query)

    sign_in = "/users/log-in"
    settings = "/users/settings"
    login = form(sign_in)
    address = "reader@example.test"
    assert visit(sign_in, {"email": address})[0] == 403
    status, page = visit(sign_in, {"email": address, "_csrf_token": login["_csrf_token"]})
    assert status == 200 and address.encode() not in page
    confirmation = proof(address)
    assert visit(settings)[0] == 401
    assert visit("/users/confirm", confirmation)[0] == 303
    before = cookie_header()
    controls = form(settings)
    assert controls["_csrf_token"] != login["_csrf_token"]
    assert visit("/users/renew", {"_csrf_token": login["_csrf_token"]})[0] == 403
    replayed = {"token": confirmation["token"], "_csrf_token": controls["_csrf_token"]}
    assert visit("/users/confirm", replayed)[0] == 401
    assert visit("/users/renew", {"_csrf_token": controls["_csrf_token"]})[0] == 303
    assert request(port, "GET", settings, headers={"Cookie": before})[0] == 401
    controls = form(settings)
    updated = "new@example.test"
    assert visit(settings + "/email", {"_csrf_token": controls["_csrf_token"], "email": updated})[0] == 200
    confirmation = proof(updated)
    assert visit("/users/confirm-email", confirmation)[0] == 303
    assert updated.encode() in visit(settings)[1]
    token = form(settings)["_csrf_token"]
    assert visit(settings + "/password", {
        "_csrf_token": token, "password": password, "password_confirmation": password,
    })[0] == 303
    before = cookie_header()
    assert visit("/users/log-out", {"_csrf_token": form(settings)["_csrf_token"]})[0] == 303
    assert request(port, "GET", settings, headers={"Cookie": before})[0] == 401
    assert visit(settings)[0] == 401
    assert visit("/users/password/login", {
        "_csrf_token": form(sign_in)["_csrf_token"], "email": updated, "password": password,
    })[0] == 303
    before = cookie_header()
    assert visit("/users/log-out-all", {"_csrf_token": form(settings)["_csrf_token"]})[0] == 303
    assert request(port, "GET", settings, headers={"Cookie": before})[0] == 401
    if os.name == "posix":
        # Recheck a directory that became readable after startup.
        prior = set(mailbox.iterdir())
        mode = mailbox.stat().st_mode & 0o777
        mailbox.chmod(0o750)
        try:
            token = form(sign_in)["_csrf_token"]
            status, page = visit(sign_in, {"email": "private@example.test", "_csrf_token": token})
            assert status == 503 and b"Mail unavailable" in page and set(mailbox.iterdir()) == prior
        finally:
            mailbox.chmod(mode)


def exercise(project, binary):
    app = ["--app", binary]
    secret = eagle(project, "gen.secret").strip()
    eagle(project, "release.check", *app, BLOOD_PUBLIC_ORIGIN="", BLOOD_SESSION_KEY="", code=2)
    eagle(project, "release.check", *app, BLOOD_PUBLIC_ORIGIN="https://example.test",
          BLOOD_SESSION_KEY=secret, BLOOD_DB_PATH="store.sqlite3")
    topics = describe(project, "channels", *app)
    assert {item["topic"]: item["presence"] for item in topics} == {"room:*": True, "feed:*": False}
    mailbox = project / "mail"
    password = eagle(project, "gen.secret").strip()
    with listener(project, binary, BLOOD_MAIL_PATH=str(mailbox), BLOOD_SESSION_KEY=secret) as port:
        account_flow(port, mailbox, password)
        assert request(port, "GET", "/health")[2] == b"ok"
        status, token, messages = poll(port, "name=reader&token=null")
        assert status == 410 and token and not messages
        session = "token=" + token
        assert poll(port, session, ["1", "1", "room:books", "phx_join", {}])[0] == 200
        _, _, frames = poll(port, session)
        assert frames[0][4]["status"] == "ok"
        assert frames[1][3] == "presence_state" and "reader" in frames[1][4]
        assert poll(port, session, ["1", "2", "room:books", "message", {"body": "new"}])[0] == 200
        _, _, frames = poll(port, session)
        assert any(f[3] == "message" and f[4] == {"author": "reader", "body": "new"} for f in frames)
        assert poll(port, session, ["1", "3", "room:books", "status", {"status": "away"}])[0] == 200
        _, _, frames = poll(port, session)
        assert any(f[3] == "presence_diff" for f in frames)
        assert request(port, "GET", "/")[0] == 200


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp))
        command(project, "blood", "check", "--all-errors")
        eagle(project, "test")
        eagle(project, "release")
        bundle = project / "build/release"
        for filename in ("package.lock", "eagle.json", "RELEASE.md"):
            assert (bundle / filename).read_bytes() == (project / filename).read_bytes()
        exercise(bundle, bundle / "messenger")
        print("Channel, presence, notifier, native release and listener checks passed")
