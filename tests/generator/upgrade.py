"""Upgrade old compiler pins without touching application-owned code."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fresh import EAGLE, command, describe, eagle, listener, request

LEGACY = "0.0.23"
PREVIOUS = "0.0.24"
NEW = "0.0.25"
PRIOR = {
    LEGACY: "b50f424a21577d9f838adfba6f861550ff2be46d",
    PREVIOUS: "26ae59b9355383d648003ab72d9ed7c3403c4240",
}
DRIVER = ', Dep { name: "bsqlite", source: .Blood, caps: [.Clock, .Fs, .Stdio] }'
GRANT = """    grants: [
        Grant { via: ["sql.sqlite", "bsqlite"], caps: [.Clock, .Fs, .Stdio] }
    ]
"""


def snapshot(root):
    return {f.relative_to(root): f.read_bytes() for f in root.rglob("*") if f.is_file()}


def previous(root, name, flags, modules, version):
    # A real old CLI and compiler are optional. The one-compiler CI job can
    # reproduce the old pin locally because the declaration format is stable.
    suffix = version.split(".")[-1]
    old = os.environ.get(f"EAGLE_{suffix}")
    cli = Path(old).resolve() if old else EAGLE
    project = root / name
    # Earlier web starters shipped a text-only home page.
    starter = [] if old or "--library" in flags else ["--no-welcome"]
    command(root, cli, "new", name, *flags, *starter, "--rev", PRIOR[version])
    options = {}
    if old:
        compiler = os.environ.get(f"BLOOD_{suffix}")
        options = {"BLOOD_TOOLCHAIN": version}
        if compiler:
            options = {
                "BLOOD_TOOLCHAIN": "local",
                "PATH": str(Path(compiler).parent) + os.pathsep + os.environ["PATH"],
            }
    library = flags == ["--library"]
    if library:
        # All three compilers emit the same empty lock before the
        # first module. Keep it to exercise the backup of a stale lock.
        command(project, cli, "deps", **options)
    for args in modules:
        command(project, cli, *args)
    if old and not library:
        command(project, cli, "deps", **options)
        lock = (project / "package.lock").read_text()
        assert f'ref: "refs/tags/v{version}"' in lock
    if not old:
        for path in ("workspace.blood", "package.blood", "README.md"):
            file = project / path
            if not file.exists():
                continue
            text = file.read_text().replace(NEW, version)
            if version == LEGACY and library and path == "package.blood":
                assert text.count(DRIVER) == 1 and text.endswith("}\n")
                text = text.replace(DRIVER, "")[:-2] + GRANT + "}\n"
            file.write_text(text)
    return project


def reject(project, *args, **env):
    before = snapshot(project)
    eagle(project, "upgrade", *args, code=2, **env)
    assert snapshot(project) == before


def conflicts(project, version):
    for target in ("workspace.blood", "pkg/desk_data/package.blood",
                   "apps/desk/package.blood", "eagle.json"):
        file = project / target
        original = file.read_bytes()
        file.write_bytes(original + b"\n")
        reject(project, "--dry-run")
        reject(project)
        file.write_bytes(original)

    lock = project / "package.lock"
    existing = lock.read_bytes() if lock.exists() else None
    lock.write_text("review these custom dependencies\n")
    reject(project)
    lock.unlink()
    other = project.parent / "other.lock"
    other.write_text("keep this lock")
    lock.symlink_to(other)
    reject(project)
    assert lock.is_symlink() and other.read_text() == "keep this lock"
    lock.unlink()
    lock.write_text("Lock {\n  deps: []\n}\n")
    backup = project / ("package.lock." + version)
    backup.write_text("earlier backup")
    reject(project)
    backup.unlink()
    if existing is None:
        lock.unlink()
    else:
        lock.write_bytes(existing)
    reject(project, "--rev", "branch")
    reject(project, "--force")


def isolated(project, version):
    # If this child sees user files, runs during preview, or is skipped
    # when resolving dependencies, the marker assertions below fail.
    root = project.parent
    compiler = root / "blood"
    compiler.write_text("""#!/bin/sh
if [ "$1" = '--version' ]; then
    echo "blood $MOCK_VERSION"
    exit 0
fi
[ "$1 $2" = "pkg lock" ] || exit 20
[ -f workspace.blood ] && [ -f apps/desk/package.blood ] && [ -f pkg/desk_data/package.blood ] || exit 21
[ ! -e apps/desk/main.blood ] && [ ! -e README.md ] && [ ! -e package.lock ] && [ ! -e eagle.json ] || exit 22
echo "$PWD" >"$MARKER"
if [ -n "$EAGLE_INVALID_LOCK" ]; then
    echo 'unexpected contents' >package.lock
    exit 0
fi
if [ -n "$EAGLE_CHANGE_FILE" ]; then
    echo 'handwritten edit' >"$EAGLE_CHANGE_FILE"
    echo 'Lock {
  deps: []
}' >package.lock
    exit 0
fi
exit 23
""")
    compiler.chmod(0o700)
    marker = root / "marker"
    env = dict(
        PATH=str(root), MARKER=str(marker), TMPDIR=str(root), MOCK_VERSION=NEW,
        EAGLE_INVALID_LOCK="", EAGLE_CHANGE_FILE="",
    )
    before = snapshot(project)
    assert "resolve package.lock" in eagle(project, "upgrade", "--dry-run", **env)
    assert not marker.exists() and snapshot(project) == before
    reject(project, **{**env, "MOCK_VERSION": version})
    assert not marker.exists()
    for invalid in ("", "yes"):
        reject(project, **{**env, "EAGLE_INVALID_LOCK": invalid})
        assert not Path(marker.read_text().strip()).exists()
        marker.unlink()

    # The manifest and every package file must still match on return
    # from a long fetch, even if another process edited one of them.
    target = Path("pkg/desk_data/package.blood")
    eagle(project, "upgrade", code=2, **{**env, "EAGLE_CHANGE_FILE": str(project / target)})
    assert snapshot(project) == {**before, target: b"handwritten edit\n"}
    assert not Path(marker.read_text().strip()).exists()
    (project / target).write_bytes(before[target])
    compiler.unlink()


def migrate(project, version, custom=False, legacy=False):
    pin = project / ("workspace.blood" if (project / "workspace.blood").exists() else "package.blood")
    assert f'toolchain: "{version}"' in pin.read_text()
    manifest = project / "eagle.json"
    if legacy:
        source = manifest.read_text()
        runtime = json.loads(source)["runtime"]
        # A real prior CLI emits its own startup version. The
        # one-compiler fixture uses the current template with the old pin.
        if os.environ.get(f"EAGLE_{version.split('.')[-1]}"):
            assert runtime in (1, 2)
        else:
            assert runtime == 3
        manifest.write_text(source.replace(f',\n  "runtime": {runtime}', ""))
    if custom:
        (project / "README.md").write_text("# Custom application\n")
        app, = project.rglob("app.blood")
        app.write_text(app.read_text() + "\n// local application routes\n")
    before = snapshot(project)
    state = json.loads(manifest.read_bytes())
    revision = eagle(project, "version").strip().split()[1]
    preview = eagle(project, "upgrade", "--dry-run")
    assert f"Blood {version} to {NEW}" in preview and "resolve package.lock" in preview
    assert snapshot(project) == before
    options = ["--rev", revision] if custom else []
    eagle(project, "upgrade", *options)
    assert json.loads(manifest.read_bytes()) == {**state, "revision": revision}
    assert f'toolchain: "{NEW}"' in pin.read_text()
    lock = (project / "package.lock").read_text()
    assert f'commit: "{revision}"' in lock and f'commit: "{PRIOR[version]}"' not in lock
    if 'name: "http"' in lock or 'name: "sql"' in lock:
        assert f'ref: "refs/tags/v{NEW}"' in lock
        assert all(f'ref: "refs/tags/v{v}"' not in lock for v in PRIOR)
    if Path("package.lock") in before:
        assert (project / ("package.lock." + version)).read_bytes() == before[Path("package.lock")]
    else:
        assert not (project / ("package.lock." + version)).exists()
    for path, content in before.items():
        if path.name in ("package.blood", "workspace.blood"):
            expected = content.replace(PRIOR[version].encode(), revision.encode()).replace(version.encode(), NEW.encode())
            if version == LEGACY and state["layout"] == "library":
                # The old package-level grant exceeded the library's
                # runtime caps. Only tests should be able to use SQLite.
                assert b'Grant { via: ["sql.sqlite", "bsqlite"]' in expected
                expected = expected.replace(GRANT.encode(), b"")
                expected = expected.replace(b".Stdio] }]", b".Stdio] }" + DRIVER.encode() + b"]")
            assert (project / path).read_bytes() == expected
        elif path.name == "README.md" and len(path.parts) == 1 and not custom:
            assert (project / path).read_bytes() == content.replace(version.encode(), NEW.encode())
        elif path.name not in ("eagle.json", "package.lock"):
            assert (project / path).read_bytes() == content
    reject(project)


def exercise(root, version):
    book = ("gen.context", "Library", "Book", "books", "title:unique", "year:integer")
    # An archived CLI can predate configurable route namespaces.
    old = version == LEGACY and bool(os.environ.get("EAGLE_23"))
    prefix = [] if old else ["--api-prefix", "/v2"]
    web = [] if old else ["--web", "Staff"]
    path = "/api/books" if old else "/v2/staff/books"
    flags = ["--split", "--typed", *prefix]
    if version == PREVIOUS:
        flags.append("--binary-id")
    desk = previous(root, "desk", flags, [
        ("gen.auth", "Accounts", "User", "users", "--persistent"),
        (*book, "--scope"),
        ("gen.resource", "Library", "Book", "books", *web),
    ], version)
    conflicts(desk, version)
    isolated(desk, version)
    migrate(desk, version, custom=True)
    eagle(desk, "gen.embedded", "Address", "street", "city")
    binary = desk / "server"
    command(desk, "blood", "build", "desk.main", "--dev", "--all-errors", "-o", binary)
    report = describe(desk, "routes", "--check", "--app", binary)
    assert report["checked"] == report["verified"] and not report["errors"]
    assert path in describe(desk, "openapi", "--app", binary)["paths"]
    with listener(desk, binary) as port:
        assert request(port, "GET", "/health")[2] == b"ok"
        assert request(port, "GET", path)[0] == 401

    for name, options in [
        ("simple", []), ("portal", ["--workspace"]), ("shelf", ["--library"]),
        ("catalog", ["--library", "--workspace"]),
    ]:
        app = previous(root, name, options, [book], version)
        migrate(app, version, legacy=version == LEGACY and name == "simple")
        eagle(app, "gen.embedded", "Note", "body")

    if version == PREVIOUS:
        pg = previous(root, "warehouse", [
            "--database", "postgres", "--db-workers", "2", "--db-wait-ms", "700",
        ], [("gen.json", "Stock", "Bin", "bins", "tags:array:string", "--only", "index,show")], version)
        migrate(pg, version)
        command(pg, "blood", "check", "--frozen")

    eagle(root, "new", "member", "--member")
    reject(root / "member")


if __name__ == "__main__":
    for version in PRIOR:
        with TemporaryDirectory() as temp:
            exercise(Path(temp), version)
            print(f"Blood {version} to {NEW} upgrade, isolated locking and application preservation passed")
