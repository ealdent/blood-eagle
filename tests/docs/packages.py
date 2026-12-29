"""Check all shipped packages as external Git dependencies of a fresh app."""

import argparse
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
URL = "https://github.com/ealdent/blood-eagle.git"


def manifest(revision, url):
    workspace = (ROOT / "workspace.blood").read_text()
    toolchain = re.search(r'toolchain: "([^"]+)"', workspace)[1]
    members = sorted(re.findall(r'"(pkg/[^"]+)"', workspace))
    actual = sorted(f.parent.relative_to(ROOT).as_posix() for f in (ROOT / "pkg").rglob("package.blood"))
    assert members and actual == members, (members, actual)
    lines = []
    for member in members:
        text = (ROOT / member / "package.blood").read_text()
        name = re.search(r'\bname: "([^"]+)"', text, re.M)[1]
        caps = re.search(r"\bcaps: (\[[^\]]*\])", text, re.M)[1]
        source = f'.Git {{ url: "{url}", rev: "{revision}", path: "{member}" }}'
        lines.append(f'        Dep {{ name: "{name}", source: {source}, caps: {caps} }}')
    packages = "\n".join(lines)
    print(f"Checking {len(members)} external packages at {revision} with Blood {toolchain}.", flush=True)
    return f'''Package {{
    name: "consumer"
    entry: "consumer.main"
    toolchain: "{toolchain}"
    deps: [
{packages}
        Dep {{ name: "html", source: .Blood, caps: [] }}
        Dep {{ name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }}
        Dep {{ name: "tls", source: .Blood, caps: [.Fs] }}
        Dep {{ name: "tls.io", source: .Blood, caps: [.Fs, .Net] }}
        Dep {{ name: "kv", source: .Blood, caps: [.Fs] }}
        Dep {{ name: "sql", source: .Blood, caps: [.Clock] }}
    ]
    grants: [Grant {{ via: ["http", "schedule"], caps: [.Clock] }}]
}}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help="use the GitHub remote instead of local Git")
    parser.add_argument("ref", nargs="?", default="HEAD", help="commit with the current package inventory")
    args = parser.parse_args()
    url = URL if args.published else ROOT.as_uri()
    revision = subprocess.check_output(["git", "rev-parse", "--verify", f"{args.ref}^{{commit}}"],
                                       cwd=ROOT, text=True).strip()
    with TemporaryDirectory(prefix="eagle-consumer-") as tmp:
        app = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=app, check=True)
        (app / "package.blood").write_text(manifest(revision, url))
        (app / "main.blood").write_text('''namespace consumer

pub fn main() -> u8 {
    let translations = gettext.Catalog.new("fr") ?? return 1
    let label = translations.get("Hello %{name}", [("name", "Sam")]) ?? return 1
    if label != "Hello Sam" { return 1 }
    // A downstream app can import both names without a local workspace.
    let meter = vitals.Meter.new(1)
    defer meter.release()
    let report = vitalsview.page(meter.snapshot()) ?? return 1
    if !report.as_str().contains("Request activity") { return 1 }
    let sockets = socketview.page(diagnostics.Snapshot {}) ?? return 1
    if !sockets.as_str().contains("Socket inventory") { return 1 }
    let info = channels.Observation { operation: .Join, transport: .WebSocket }
    if !(socketlog.level(info) is .Some(.Info)) { return 1 }
    // Bind an external validator to an HTML field using the app's own message.
    let fields = changes.cast([("title", "")], ["title"])
    fields.require(["title"])
    let root = views.Path.root("book") ?? return 1
    let path = root.child("title") ?? return 1
    let field = views.Field { path, label: "Title", value: "Original" }
    let bound = formdata.bind_with(move field, fields, { issue => "Title <${issue.code}>" }, "title")
    if !bound.value.is_empty() || bound.errors.len() != 1 { return 1 }
    let control = bound.input(.Text) ?? return 1
    if !control.as_str().contains("Title &lt;required&gt;") { return 1 }
    let frame = pulse.Frame.new()
    let body = html.strict"<p>$label</p>" ?? return 1
    frame.add("title", move body) ?? return 1
    let page = frame.root("inbox", 0) ?? return 1
    if !page.as_str().contains("Hello Sam") || meter.snapshot().active != 0 { return 1 }
    let _ = controller.Document.html(move page)
    if !contentcoding.parse("gzip").prefers_gzip() { return 1 }
    let note = mailer.Message {
        sender: mailer.Mailbox { address: "shop@example.test" },
        to: [mailer.Mailbox { address: "reader@example.test" }],
        subject: "Order received", body: .Text(label.clone()),
    }
    let instant = std.time.parse_rfc3339("2026-10-03T12:30:00Z") ?? return 1
    let prepared = note.prepare("order-42", instant) ?? return 1
    let inbox = mailer.Inbox.new()
    let accepted = inbox.accept(move prepared) ?? return 1
    if accepted != .Accepted || inbox.take("order-42@example.test").is_none() { return 1 }
    let _ = smtp.Relay.new(std.sys.SocketAddr.localhost(465), "relay.example.test", "shop.example.test", 2000)
        ?? return 1
    provide { durable.Volatile } {
        let q = durable.Queue.open(1) ?? return 1
        let id = q.submit(durable.Request { key: "order-42", payload: label }) ?? return 1
        let claim = q.poll(1, 10) ?? return 1
        let .Ready(work) = claim else { return 1 }
        q.begin_effect(work.lease, 2) ?? return 1
        let lost = q.poll(11, 10) ?? return 1
        if !(lost is .Idle) { return 1 }
        let held = q.reviews() ?? return 1
        if held != [durable.Review { id, attempt: 1 }] { return 1 }
        let state = q.resolve(held[0], .Delivered, 12) ?? return 1
        if state != .Completed { return 1 }
    }
    let response = controller.download("example.bin", [1, 2, 3]) ?? return 1
    let message = http2.encode(move response, false, b"", 1024)
    if message.body.len() == 3 { 0 } else { 1 }
}
''')
        env = os.environ.copy()
        if not args.published:
            # Sibling packages in this checkout resolve to the same local Git URL.
            env["BLOOD_PKG_ALLOW_LOCAL"] = "1"
        subprocess.run(["blood", "pkg", "lock"], cwd=app, env=env, check=True)
        subprocess.run(["blood", "pkg", "fetch", "--frozen"], cwd=app, env=env, check=True)
        env.pop("GH_TOKEN", None)
        subprocess.run(["blood", "check", "--frozen", "--all-errors"], cwd=app, env=env, check=True)
        subprocess.run(["blood", "build", "consumer.main", "--dev", "--frozen", "-o", "check"],
                       cwd=app, env=env, check=True)
        subprocess.run([app / "check"], cwd=app, env=env, check=True)


if __name__ == "__main__":
    main()
