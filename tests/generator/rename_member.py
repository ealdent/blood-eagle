"""An explicit member upgrade has no authority over the enclosing workspace."""

import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from fresh import command, describe, eagle
from rename_ui import CASES, NEW, PREVIOUS, exercise_server, previous
from upgrade import snapshot


def migrate(root, version):
    members = root / "apps"
    members.mkdir()
    app, _ = previous(members, version, member=True)
    # If this operation consulted a lock or a compiler, these inputs would
    # prevent the upgrade. The workspace owner can update them separately.
    (root / "workspace.blood").write_text("// owner is preparing a workspace update\n")
    (root / "package.lock").write_text("owner's lock\n")
    (root / "eagle.json").write_text("a different project\n")
    (app / "package.lock").write_text("stale local lock from a prototype\n")
    (app / "package.lock.pre-pulse").write_text("unrelated backup\n")
    (app / "README.md").write_text("This guide is specific to the enclosing workspace.\n")
    compiler = root / "blood"
    compiler.write_text('#!/bin/sh\necho called >"$MARKER"\nexit 1\n')
    compiler.chmod(0o700)
    env = {"PATH": str(root), "MARKER": str(root / "invoked")}
    if version == PREVIOUS:
        source = app / "books_live_tests.blood"
        text = source.read_text().replace("live.Session", "pulse.Session")
        source.write_text(text.replace("live.Transition", "pulse.Transition"))
    before = snapshot(root)
    ledger = json.loads((app / "eagle.json").read_text())
    assert ledger["layout"] == "member"
    revision = ledger["revision"]
    for args in ([], ["--member", "--member"], ["--member", "--rev", revision],
                 ["--rev", revision, "--member"], ["--member", "--dry-run", "--dry-run"]):
        eagle(app, "upgrade", *args, code=2, **env)
        assert snapshot(root) == before
    for name, change in [("package.blood", b"\n"), ("registry.blood", b"\nlet live = 7\n")]:
        path = app / name
        data = path.read_bytes()
        path.write_bytes(data + change)
        edited = snapshot(root)
        eagle(app, "upgrade", "--member", code=2, **env)
        assert snapshot(root) == edited
        path.write_bytes(data)
    preview = eagle(app, "upgrade", "--dry-run", "--member", **env)
    assert snapshot(root) == before
    output = eagle(app, "upgrade", "--member", **env)
    assert preview == output and "The enclosing workspace owns" in output
    assert "package.lock" not in output and "workspace.blood" not in output and revision not in output
    changed = {"package.blood", "eagle.json", "registry.blood", "books_live.blood"}
    if version != PREVIOUS:
        changed.add("books_live_tests.blood")
    if version == NEW:
        changed.add("books_live_forms.blood")
    after = snapshot(root)
    assert before.keys() == after.keys()
    assert {path for path in after if after[path] != before[path]} == {Path("apps/portal") / path for path in changed}
    assert {row.removeprefix("update ./") for row in output.splitlines() if row.startswith("update ./")} == changed
    package = (app / "package.blood").read_bytes()
    expected = before[Path("apps/portal/package.blood")].replace(b'name: "live"', b'name: "pulse"')
    assert package == expected and b".Git" not in package and b"toolchain:" not in package
    ledger["legacy_ui"] = True
    for feature in ledger["features"]:
        if feature["kind"] == "live":
            feature["kind"] = "pulse"
    assert json.loads((app / "eagle.json").read_text()) == ledger
    assert describe(app, "doctor", "--modules", "--json", **env)["ok"]
    eagle(app, "upgrade", "--member", code=2, **env)
    assert snapshot(root) == after
    return app


def verify_workspace(root, member, version):
    # The workspace owner supplies the local Pulse package, grant list and
    # the actual resolver invocation in a separate disposable workspace.
    app = root / "apps/portal"
    shutil.copytree(member, app, ignore=shutil.ignore_patterns("package.lock*"))
    packages = ["routes", "flow", "endpoint", "contentcoding", "controller", "views", "endpoint/errorview",
                "repo", "changes", "token", "session", "pulse"]
    source = Path(__file__).resolve().parents[2]
    for name in packages:
        dest = root / "pkg" / name
        dest.mkdir(parents=True)
        for path in (source / "pkg" / name).glob("*.blood"):
            shutil.copyfile(path, dest / path.name)
    paths = [f"pkg/{name}" for name in packages] + ["apps/portal"]
    (root / "workspace.blood").write_text(f"""Workspace {{
    toolchain: "{NEW}"
    members: {json.dumps(paths)}
    grants: [
        Grant {{ via: ["sql.sqlite", "bsqlite"], caps: [.Clock, .Fs, .Stdio] }}
        Grant {{ via: ["http", "schedule"], caps: [.Clock] }}
        Grant {{ via: ["http", "tls"], caps: [.Fs] }}
        Grant {{ via: ["http", "tls.io"], caps: [.Fs, .Net] }}
    ]
}}
""")
    command(root, "blood", "pkg", "lock")
    lock = (root / "package.lock").read_bytes()
    binary = root / "server"
    command(root, "blood", "build", "portal.main", "--dev", "--frozen", "--all-errors", "-o", binary)
    exercise_server(app, version, binary)
    assert (root / "package.lock").read_bytes() == lock and not (app / "package.lock").exists()


if __name__ == "__main__":
    for version, (name, _, _) in CASES.items():
        with TemporaryDirectory() as fixture:
            app = migrate(Path(fixture), version)
            if version == NEW or os.environ.get(name):
                with TemporaryDirectory() as workspace:
                    verify_workspace(Path(workspace), app, version)
            print(f"Blood {version} member edits preserved enclosing workspace and lock")
