"""Migrate gen.live through the CLI and serve its existing browser endpoints."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from fresh import EAGLE, command, describe, eagle, listener, request
from resources import Inputs
from upgrade import LEGACY, NEW, PREVIOUS, PRIOR, snapshot


# Archived CLIs only render sources, so all compiler calls use the current release.
CASES = {
    LEGACY: ("EAGLE_23", "c9041d0ba29a54471c5ca740c6aae14ae878cd4c", []),
    PREVIOUS: ("EAGLE_24", "42669e7d44428cc9a92029d86d35b2e6d960a035", ["--workspace"]),
    NEW: ("EAGLE_PRE_PULSE", "a44a42398145e25fb5a3262153b8df8479608d04", ["--split", "--binary-id"]),
}
MEMBERS = ("Registry", "Store", "Frame", "Session", "Transition", "Error", "Limits", "Command", "Patch")
REVISION = os.environ.get("EAGLE_PULSE_REV")
OPTIONS = ["--rev", REVISION] if REVISION else []
CUSTOMIZATION = b"""
// live.Frame and live.Registry are names in documentation.
pub fn preserved_note() -> str { "live.Registry, alive.Session and /live/books" }
pub fn preserved_program() -> str { r#"live.Frame.new(live.Limits {})"# }
"""


def previous(root, version, *, member=False):
    name, revision, flags = CASES[version]
    cli = Path(os.environ[name]).resolve() if os.environ.get(name) else None
    # The archived 0.0.23 fixture predates the startup field. Late 0.0.23
    # projects already used a versioned startup contract.
    if version == LEGACY and not cli:
        revision = PRIOR[LEGACY]
    extra = [] if cli else ["--no-welcome"]
    setup = ["--member", *extra] if member else [*flags, *extra, "--rev", revision]
    command(root, cli or EAGLE, "new", "portal", *setup)
    project = root / "portal"
    web = project / "apps/portal" if flags and not member else project
    opts = ["--forms", "--web", "Staff"] if version == NEW else []
    command(project, cli or EAGLE, "gen.live" if cli else "gen.pulse",
            "Library", "Book", "books", "title", "--javascript", *opts)
    if not cli:
        # The single-compiler CI job can construct a legacy-shaped fixture
        # before any user changes. The migration itself never rewrites client JS.
        for path in list(project.rglob("*.blood")):
            text = path.read_text().replace("Pulse", "Live").replace("pulse", "live")
            if path.name in ("workspace.blood", "package.blood"):
                text = text.replace(NEW, version)
            path.write_text(text)
            if "_pulse" in path.name:
                path.rename(path.with_name(path.name.replace("_pulse", "_live")))
        ledger = project / "eagle.json"
        text = ledger.read_text().replace('"kind": "pulse"', '"kind": "live"')
        if member:
            text = text.replace(json.loads(text)["revision"], revision)
        ledger.write_text(text)
    assert (web / "books_live.blood").is_file()
    assert "controller.Document" not in (web / "app.blood").read_text()
    assert '"kind": "live"' in (project / "eagle.json").read_text()
    if not member:
        (project / "package.lock").write_text("Lock {\n  deps: []\n}\n")
    (project / "README.md").write_text("A customized application guide. See live.Registry.\n")
    (web / "handwritten.blood").write_bytes(b"namespace portal\n\n// live.Registry outside generated files.\n")
    handler = web / "books_live.blood"
    handler.write_bytes(handler.read_bytes() + CUSTOMIZATION)
    return project, web


def conflicts(project, web, backup):
    def reject():
        before = snapshot(project)
        eagle(project, "upgrade", *OPTIONS, "--dry-run", code=2)
        assert snapshot(project) == before

    before = snapshot(project)
    eagle(project, "pin", *([REVISION] if REVISION else []), code=2)
    eagle(project, "upgrade", "--member", code=2)
    assert snapshot(project) == before
    backup.write_text("keep earlier lock")
    reject()
    backup.unlink()
    for name, addition in [
        ("books_live_tests.blood", b"\nlet live = 3\n"),
        ("books_live.blood", b"\nlet x = live.MyCustomAPI.new()\n"),
        ("registry.blood", b'\nlet draft = "unfinished'),
        ("package.blood", b"\n"),
    ]:
        file = web / name
        original = file.read_bytes()
        file.write_bytes(original + addition)
        reject()
        file.write_bytes(original)
    source = web / "books_live_tests.blood"
    saved = project.parent / "tests.blood"
    source.rename(saved)
    reject()
    source.symlink_to(saved)
    reject()
    source.unlink()
    saved.rename(source)
    assert snapshot(project) == before


def isolated(project, web):
    # A revision before the rename may also contain pkg/pulse. Only the
    # HTML-based UI package is suitable here. Resolve in a private workspace.
    root = project.parent
    compiler = root / "blood"
    compiler.write_text("""#!/bin/sh
if [ "$1" = "--version" ]; then
    echo "blood $VERSION"
    exit 0
fi
[ "$1 $2" = "pkg lock" ] || exit 15
[ -f apps/portal/package.blood ] && [ -f workspace.blood ] || exit 16
[ ! -e apps/portal/books_live.blood ] && [ ! -e eagle.json ] || exit 17
echo "$PWD" >"$MARKER"
if [ -n "$CHANGED" ]; then
    echo '// concurrent edit' >>"$CHANGED"
    shape='deps: ["html"]'
else
    shape='deps: ["endpoint", "http"]
      caps: [.Net]'
fi
echo "Lock {
  deps: [
    LockedDep {
      name: \\"pulse\\"
      path: \\"pkg/pulse\\"
      commit: \\"$REVISION\\"
      $shape
    }
    LockedDep {
      name: \\"html\\"
      ref: \\"refs/tags/v$VERSION\\"
    }
  ]
}" >package.lock
""")
    compiler.chmod(0o700)
    marker = root / "marker"
    revision = REVISION or json.loads((project / "eagle.json").read_text())["revision"]
    opts = ["--rev", revision]
    env = dict(PATH=str(root), TMPDIR=str(root), VERSION=NEW, MARKER=str(marker), REVISION=revision)
    before = snapshot(project)
    preview = eagle(project, "upgrade", *opts, "--dry-run", **env)
    assert "books_live_forms.blood" in preview and "resolve package.lock" in preview
    assert not marker.exists() and snapshot(project) == before
    eagle(project, "upgrade", *opts, code=2, CHANGED="", **env)
    assert not Path(marker.read_text().strip()).exists() and snapshot(project) == before
    marker.unlink()
    source = web / "books_live_forms.blood"
    # Also exercise an effectively unchanged source file in the second check.
    original = source.read_bytes()
    source.write_bytes(original.replace(b"live.", b"pulse."))
    remaining = snapshot(project)
    eagle(project, "upgrade", *opts, code=2, CHANGED=str(source), **env)
    assert not Path(marker.read_text().strip()).exists()
    remaining[source.relative_to(project)] += b"// concurrent edit\n"
    assert snapshot(project) == remaining
    source.write_bytes(original)
    assert snapshot(project) == before


def upgrade(project, web, version, backup):
    before = snapshot(project)
    features = describe(project, "guide", "Book", "--json")["features"]
    ui, = [row for row in features if row["kind"] == "pulse"]
    assert ui["root"] == ("/staff/live/books" if version == NEW else "/live/books")
    assert (web / "books_live.blood").relative_to(project).as_posix() in ui["sources"]
    assert (web / "books_live_tests.blood").relative_to(project).as_posix() in ui["tests"]
    preview = eagle(project, "upgrade", *OPTIONS, "--dry-run")
    assert version in preview and "Keep /live URLs" in preview and "books_live.blood" in preview
    assert snapshot(project) == before
    eagle(project, "upgrade", *OPTIONS)
    after = snapshot(project)
    assert set(after) == set(before) | {backup.relative_to(project)}
    assert backup.read_bytes() == before[Path("package.lock")]
    state = json.loads(before[Path("eagle.json")])
    next_state = json.loads(after[Path("eagle.json")])
    state.update(legacy_ui=True, revision=REVISION or next_state["revision"])
    for feature in state["features"]:
        if feature["kind"] == "live":
            feature["kind"] = "pulse"
    assert next_state == state
    assert describe(project, "guide", "Book", "--json")["features"] == features
    assert describe(project, "doctor", "--modules", "--json")["ok"]
    lock = after[Path("package.lock")].decode()
    assert 'path: "pkg/pulse"' in lock and 'path: "pkg/live"' not in lock
    assert f'commit: "{state["revision"]}"' in lock and f'ref: "refs/tags/v{NEW}"' in lock
    for path, text in before.items():
        if path.name in ("package.lock", "eagle.json", "package.blood", "workspace.blood"):
            continue
        # Synthetic archives also contain today's typed route helpers.
        # They name the old routes but never reference the reactive package.
        if path.name in ("books_live_links.blood", "books_live_links_tests.blood"):
            assert after[path] == text, path
        elif path.name.startswith("books_live") or project / path == web / "registry.blood":
            source = text.removesuffix(CUSTOMIZATION)
            for member in MEMBERS:
                source = source.replace(f"live.{member}".encode(), f"pulse.{member}".encode())
            if text.endswith(CUSTOMIZATION):
                source += CUSTOMIZATION
            assert source != text and after[path] == source, path
        else:
            assert after[path] == text, path
    assert 'name: "pulse"' in (web / "package.blood").read_text()
    eagle(project, "upgrade", *OPTIONS, code=2)
    assert snapshot(project) == after
    if version == NEW:
        # Registry checks must still accept a fresh legacy project after upgrade.
        eagle(project, "gen.json", "Library", "Book", "books", "--web", "Staff", "--dry-run")
        for spelling in ("gen.live", "gen.pulse"):
            plan = describe(project, "plan", "--source", spelling, "Catalog", "Album", "albums", "title")
            files = {record["path"]: record["source"] for record in plan["files"]}
            generated = files["apps/portal/albums_live.blood"]
            assert "/live/albums" in generated and "pulse.Registry" in generated
            assert '"kind": "live"' not in files["eagle.json"]
        assert snapshot(project) == after


def serve(project, version):
    # Build and serve every archived source generation when available. The
    # one-compiler job checks both projected layouts and serves the split one.
    if version != NEW and not os.environ.get(CASES[version][0]):
        command(project, "blood", "check", "--frozen", "--all-errors")
        return
    binary = project / "server"
    command(project, "blood", "build", "portal.main", "--dev", "--frozen", "--all-errors", "-o", binary)
    exercise_server(project, version, binary)


def exercise_server(project, version, binary):
    path = "/staff/live/books" if version == NEW else "/live/books"
    info = describe(project, "inspect", "GET", path, "--app", binary)
    ledger = json.loads((project / "eagle.json").read_text())
    nested = ledger["layout"] in ("split", "workspace")
    source = "apps/portal/books_live.blood" if nested else "books_live.blood"
    assert info["id"] == 148 and info["source"] == source
    ui, = [row for row in ledger["features"] if row["kind"] == "pulse"]
    owner = "pulse.Registry" if "concurrent" in ui["options"] else "pulse.Store"
    assert info["focused_test"] == "blood test -k live" and owner in info["services"]
    assert eagle(project, "path", "148", "--app", binary).strip() == path
    with listener(project, binary, BLOOD_DB_PATH="portal.sqlite3") as port:
        assert request(port, "GET", path.replace("/live/", "/pulse/"))[0] == 404
        status, headers, page = request(port, "GET", path)
        assert status == 200 and b'id="book-live"' in page and f"{path}/client.js".encode() in page
        assert request(port, "GET", path + "/client.js")[0] == 200
        fields = Inputs(page).values
        assert fields["version"] == "0" and len(fields["stream"]) == 24
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        sent = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
        target = path + "/events"
        ok, _, result = request(port, "POST", target, urlencode(fields), sent)
        assert ok == 200 and json.loads(result)["version"] == 1
        stale, _, response = request(port, "POST", target, urlencode(fields), sent)
        assert stale == 409 and json.loads(response)["reset"]
        revision = "1"
        if version == NEW:
            new = urlencode({**fields, "version": "1", "event": "new"})
            opened, _, response = request(port, "POST", target, new, sent)
            assert opened == 200 and json.loads(response)["version"] == 2
            create = urlencode({**fields, "event": "create", "version": "2", "book[title]": "Live <show>"})
            created, _, response = request(port, "POST", target, create, sent)
            patch = json.loads(response)
            assert created == 200 and patch["version"] == 3
            assert any("Live &lt;show&gt;" in row["markup"] for row in patch["changes"]["write"])
            revision = "3"
        close = urlencode({**fields, "version": revision, "event": "close"})
        assert request(port, "POST", target, close, sent)[0] == 204


def check_alias(root):
    eagle(root, "new", "starter", "--no-welcome")
    starter = root / "starter"
    eagle(starter, "gen.live", "Library", "Book", "books", "title")
    ledger = json.loads((starter / "eagle.json").read_text())
    assert "legacy_ui" not in ledger and ledger["features"][-1]["kind"] == "pulse"
    generated = (starter / "books_pulse.blood").read_text()
    assert "/pulse/books" in generated and "pulse.Registry" in generated
    assert not (starter / "books_live.blood").exists()


def exercise(root, version):
    project, web = previous(root, version)
    backup = project / ("package.lock.pre-pulse" if version == NEW else f"package.lock.{version}")
    conflicts(project, web, backup)
    if version == NEW:
        check_alias(root)
        isolated(project, web)
    upgrade(project, web, version, backup)
    serve(project, version)


if __name__ == "__main__":
    for version in CASES:
        with TemporaryDirectory() as root:
            exercise(Path(root), version)
            print(f"Blood {version} gen.live sources and existing route names migrated to Pulse")
