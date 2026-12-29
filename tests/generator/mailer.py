"""Receive generated sign-in and change-of-address links from private RFC 5322 previews."""
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from extras import account_flow
from fresh import command, eagle, listener


def read_preview(path):
    data = path.read_bytes()
    assert b"\n" not in data.replace(b"\r\n", b"")
    mail = BytesParser(policy=policy.default).parsebytes(data)
    assert not mail.defects and mail.get_content_type() == "text/plain"
    assert mail["From"].addresses[0].addr_spec == "noreply@example.test"
    assert mail["Message-ID"].endswith("@example.test>")
    assert mail["Date"].datetime.utcoffset().total_seconds() == 0
    assert mail["Bcc"] is None and mail["Cc"] is None and mail["Subject"]
    to, = mail["To"].addresses
    return dict(address=to.addr_spec, body=mail.get_content())


def create(root):
    # Start with a valid 0.0.25 project from before the mailer package existed.
    previous = "97b0a86a5bd428cf675d05b4b5e4bb7099b5b0e7"
    eagle(root, "new", "receipts", "--no-welcome", "--rev", previous)
    app = root / "receipts"
    package = app / "package.blood"
    assert previous in package.read_text()
    customized = app / "app.blood"
    source = customized.read_bytes() + b"\n// User-owned application change.\n"
    customized.write_bytes(source)
    eagle(app, "pin", "--dry-run")
    assert previous in package.read_text()
    eagle(app, "pin")
    before = package.read_text()
    assert previous not in before and 'toolchain: "0.0.25"' in before
    assert customized.read_bytes() == source
    assert "pkg/mailer" not in before
    actions = ("gen.notifier", "Shop", "Order", "shipped", "--mailer")
    eagle(app, *actions, "--dry-run")
    assert not (app / "shop_order_notifier.blood").exists() and package.read_text() == before
    eagle(app, *actions)
    auth = ("gen.auth", "Accounts", "User", "users", "--mailer")
    eagle(app, *auth)
    config = json.loads((app / "eagle.json").read_text())
    assert [f["kind"] for f in config["features"] if f.get("delivery") == "mailer"] == [
        "notifier", "notifier", "auth"]
    assert package.read_text().count('path: "pkg/mailer"') == 1
    assert "smtp" not in package.read_text()
    return app


def exercise(app):
    eagle(app, "deps")
    command(app, "blood", "check", "--frozen", "--all-errors")
    eagle(app, "test", "--frozen")
    eagle(app, "build")
    secret = eagle(app, "gen.secret").strip()
    password = eagle(app, "gen.secret").strip()
    mailbox = app / "mail"
    with listener(app, app / "build" / "receipts", BLOOD_MAIL_PATH=str(mailbox),
                  BLOOD_SESSION_KEY=secret) as port:
        account_flow(port, mailbox, password, suffix=".eml", parse=read_preview)
    previews = list(mailbox.iterdir())
    assert len(previews) == 2 and all(p.suffix == ".eml" for p in previews)
    print("Read two local MIME previews and completed the generated account flow")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        exercise(create(Path(folder)))
