"""Follow mounted account forms, proof URLs, session rotations and private API calls."""

from html.parser import HTMLParser
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit

from fields import User
from fresh import command, describe, eagle, listener
from resources import Inputs
from mailer import read_preview


PREFIX = "/staff/sign_in"
ACCOUNT = PREFIX + "/users/"


class Targets(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.paths = set()
        self.feed(page.decode())

    def handle_starttag(self, tag, attrs):
        key = {"a": "href", "form": "action"}.get(tag)
        if key:
            self.paths.add(dict(attrs)[key])


def generate(root, revision=None):
    args = ["--rev", revision] if revision else []
    if "--mailer" in sys.argv:
        eagle(root, "new", "archive", "--workspace", "--library", *args)
        app = root / "archive"
        auth = ["new.web", "office", "--mailer", "--auth"]
    else:
        eagle(root, "new", "office", "--workspace", *args)
        app = root / "office"
        eagle(app, "gen.assets")
        auth = ["gen.auth"]
    auth.extend(["Accounts", "User", "users", "--persistent", "--default-scope"])
    manifest = app / "eagle.json"
    before = manifest.read_bytes()
    invalid = [["--web", "/../../admin"], ["--web", "Admin", "--web", "Admin"]]
    if auth[0] == "gen.auth":
        invalid.extend([["--web", "/assets/office"], ["--api-prefix", "/v1"]])
    else:
        invalid.append(["--mailer"])
    for options in invalid:
        eagle(app, *auth, *options, code=2)
        assert manifest.read_bytes() == before
    eagle(app, *auth, "--web", "Staff.SignIn")
    before = manifest.read_bytes()
    eagle(app, "gen.html", "Library", "Preference", "settings", "name", "--web", ACCOUNT.rstrip("/"), code=2)
    assert manifest.read_bytes() == before
    eagle(app, "gen.json", "Library", "Book", "books", "title")
    eagle(app, "gen.json", "News", "Notice", "notices", "message", "--no-scope")
    before = manifest.read_bytes()
    eagle(app, "gen.html", "Library", "Book", "books", "--no-scope", code=2)
    eagle(app, "gen.html", "News", "Notice", "notices", code=2)
    assert manifest.read_bytes() == before
    schemas = {f["model"]: f["options"] for f in json.loads(before)["features"] if f["kind"] == "schema"}
    assert "scope" in schemas["Book"] and "scope" not in schemas["Notice"]
    mounted = [f for f in json.loads(manifest.read_bytes())["features"] if f.get("web_prefix")]
    assert len(mounted) == 1 and mounted[0]["kind"] == "auth" and mounted[0]["web_prefix"] == PREFIX
    sources = app / "apps" / "office"
    assert f'prefix: "{ACCOUNT.rstrip("/")}"' in (sources / "user_auth.blood").read_text()
    assert f'pattern: "{ACCOUNT}scope"' in (sources / "registry.blood").read_text()
    if "--mailer" in sys.argv:
        guide = (sources / "README.md").read_text()
        assert ACCOUNT + "log-in" in guide and "writes MIME messages" in guide
        assert "pkg/mailer" in (sources / "package.blood").read_text()
        assert "pkg/mailer" not in (app / "pkg/archive/package.blood").read_text()
    return app


def exercise(app, binary):
    opts = ["--app", binary]
    report = describe(app, "routes", "--check", *opts)
    assert report["verified"] == report["checked"] and not report["errors"] and not report["warnings"]
    confirm = describe(app, "inspect", "GET", ACCOUNT + "confirm", *opts)
    assert confirm["handler"] == "users.confirm_form"
    root = app / "build" / "private"
    mail = root / "mail"
    root.mkdir(parents=True, exist_ok=True)
    env = {"BLOOD_AUTH_PATH": str(root / "accounts"), "BLOOD_MAIL_PATH": str(mail),
           "BLOOD_DB_PATH": str(root / "books.sqlite3"), "BLOOD_SESSION_KEY": eagle(app, "gen.secret").strip()}
    with listener(app, binary, **env) as port:
        user = User(port)

        def page(path, *links):
            body, _ = user.issue("GET", ACCOUNT + path)
            assert {ACCOUNT + link for link in links}.issubset(Targets(body).paths)
            return Inputs(body).values

        def submit(path, fields, redirect=None):
            data = urlencode({**fields, "_csrf_token": user.token})
            _, headers = user.issue("POST", ACCOUNT + path, status=303 if redirect else 200, body=data,
                                    headers={"Content-Type": "application/x-www-form-urlencoded"})
            if redirect:
                assert headers["Location"] == ACCOUNT + redirect

        def proof(email, path):
            if "--mailer" in sys.argv:
                deliveries = [read_preview(f) for f in mail.glob("*.eml")]
            else:
                deliveries = [json.loads(f.read_bytes()) for f in mail.glob("*.json")]
            links = [urlsplit(item["body"]) for item in deliveries if item["address"] == email]
            link, = [u for u in links if u.path == ACCOUNT + path]
            assert f"{link.scheme}://{link.netloc}" == user.origin
            values = page(path + "?" + link.query, path)
            assert values["_csrf_token"] == user.token
            submit(path, values, "settings")
            before = user.token
            info = json.loads(user.issue("GET", ACCOUNT + "scope")[0])
            user.token = info["csrf_token"]
            assert user.token and user.token != before
            return info["subject"]

        for target in ("/users/log-in", "/users/scope", "/staff/sign_in/users", "/staff/sign_in/health"):
            user.issue("GET", target, status=404)
        user.call("GET", "books", status=401)
        bulletin, _ = user.call("POST", "notices", {"message": "Public"}, status=201)
        user.token = page("log-in", "log-in", "password/login")["_csrf_token"]
        submit("log-in", {"email": "reader@example.test"})
        subject = proof("reader@example.test", "confirm")
        page("settings", "settings/email", "settings/password", "reauthenticate", "renew", "log-out")
        row, _ = user.call("POST", "books", {"title": "Private"}, status=201)
        page("reauthenticate", "settings", "reauthenticate")
        submit("reauthenticate", {"method": "email"})
        assert proof("reader@example.test", "reauthenticate") == subject
        submit("settings/email", {"email": "editor@example.test"})
        assert proof("editor@example.test", "confirm-email") == subject
        saved, _ = user.call("GET", f"books/{row['id']}")
        assert saved == row
        submit("log-out", {}, "log-in")
        user.issue("GET", ACCOUNT + "scope", status=401)
        user.call("GET", "books", status=401)
        public, _ = user.call("GET", f"notices/{bulletin['id']}")
        assert public == bulletin


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as tmp:
        app = generate(Path(tmp), revision)
        print("Verified namespace roundtrip, collisions and mounted account sources")
        if "--check" in sys.argv:
            eagle(app, "deps")
            command(app, "blood", "check", "--all-errors")
            binary = app / "server"
            command(app, "blood", "build", "office.main", "--dev", "--all-errors", "-o", binary)
            exercise(app, binary)
            eagle(app, "test")
            print("Mounted proof links, redirects, default scope, public opt-out and logout passed")
