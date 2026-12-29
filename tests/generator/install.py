"""Exercise explicit fresh lock installation, planning and failure isolation."""

import json
import re
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from fresh import EAGLE, describe, eagle


def reject(root, *args, **env):
    eagle(root, *args, code=2, **env)


def batch_file(root, actions):
    source = root / "features.json"
    source.write_text(json.dumps(actions))
    return source


def preview(root):
    empty = root / "empty"
    empty.mkdir()
    scratch = root / "private"
    scratch.mkdir()
    env = {"PATH": str(empty), "TMPDIR": str(scratch)}
    for flags, expected in [
        ([], ["lock"]), (["--offline"], ["lock", "--offline"]),
        (["--frozen"], ["lock", "--frozen"]), (["--fetch"], ["fetch"]),
        (["--fetch", "--offline"], ["fetch", "--offline"]),
    ]:
        assert describe(root, "deps", *flags, "--dry-run", **env) == ["blood", "pkg", *expected]
    reject(root, "deps", "--fetch", "--frozen", **env)
    reject(root, "deps", "--offline", "--offline", **env)
    destination = root / "custom folder"
    create = ["new", "portal", "--dir", destination, "--split"]
    install = [*create, "--install", "--offline"]
    ordinary = describe(root, "plan", "--source", *create, **env)
    chosen = describe(root, "plan", "--source", *install, **env)
    assert "resolution" not in ordinary
    assert chosen.pop("resolution") == {
        "path": "package.lock", "command": ["blood", "pkg", "lock", "--offline"],
    }
    assert chosen == ordinary and ordinary["needs_lock"]
    assert not any(row["path"] == "package.lock" for row in ordinary["files"])
    assert "resolve package.lock" in eagle(root, *install, "--dry-run", **env)
    assert not destination.exists()
    for tail in (["--offline"], ["--install", "--install"], ["--no-install", "--install"]):
        reject(root, *create, *tail, **env)
    reject(root, "new", "portal", "--member", "--install", **env)
    reject(root, "new", "portal", "--library", "--member", "--install", **env)
    assert not (root / "portal").exists()
    fresh = ["new", "desk", "--workspace"]
    feature = ["gen.json", "Library", "Book", "books", "title"]
    for untrusted in ([[*fresh, "--install"], feature], [fresh, [*feature, "--install"]]):
        reject(root, "batch", batch_file(root, untrusted), **env)
    source = batch_file(root, [fresh, feature])
    plan = describe(root, "plan", "batch", source, "--install", **env)
    assert plan["root"] == "desk" and plan["resolution"]["command"] == ["blood", "pkg", "lock"]
    assert not (root / "desk").exists()
    assert "resolve package.lock" in eagle(root, "batch", source, "--install", "--dry-run", **env)
    # The compiler is absent from PATH. A failed fetch must leave no
    # visible project and must remove the private staging directory.
    eagle(root, *install, code=1, **env)
    assert not destination.exists() and not list(scratch.iterdir())
    eagle(root, "batch", source, "--install", code=1, **env)
    assert not (root / "desk").exists() and not list(scratch.iterdir())
    destination.mkdir()
    for name in ["package.lock", "package.blood", "workspace.blood", "README.md"]:
        owned = destination / name
        owned.write_text("user-owned")
        reject(root, *install, **env)
        assert list(destination.iterdir()) == [owned] and owned.read_text() == "user-owned"
        owned.unlink()
    eagle(root, *create, "--no-install", **env)
    assert not (destination / "package.lock").exists()
    addition = batch_file(root, [feature])
    reject(destination, "batch", addition, "--install", **env)
    assert not (destination / "apps/portal/books_json.blood").exists()
    assert not json.loads((destination / "eagle.json").read_bytes())["features"]


def race(root):
    tool_dir = root / "tools"
    tool_dir.mkdir()
    stage = root / "stage"
    stage.mkdir()
    app = root / "target"
    app.mkdir()
    args = ["new", "archive", "--dir", app, "--library", "--workspace", "--install", "--offline"]
    preview = describe(root, "plan", "--source", *args)
    manifest = next(item["source"] for item in preview["files"] if item["path"] == "workspace.blood")
    toolchain = re.search(r'toolchain: "([^"]+)"', manifest).group(1)
    compiler = tool_dir / "blood"
    compiler.write_text("""#!/bin/sh
if [ "$*" = '--version --offline' ]; then
    echo "blood $TOOLCHAIN"
    exit 0
fi
[ "$*" = 'pkg lock --offline' ] || exit 22
[ -f workspace.blood ] && [ -f pkg/archive/package.blood ] || exit 23
[ ! -e eagle.json ] && [ ! -e pkg/archive/registry.blood ] && [ ! -e package.lock ] || exit 24
echo 'concurrent edit' >"$OTHER"
echo 'Lock {
  deps: []
}' >package.lock
""")
    compiler.chmod(0o700)
    # A concurrent standalone project may create the other manifest
    # while this workspace's installer waits on package resolution.
    for basename in ["package.blood", "workspace.blood", "package.lock", "README.md"]:
        other = app / basename
        reject(root, *args, TMPDIR=str(stage), PATH=str(tool_dir), TOOLCHAIN=toolchain, OTHER=str(other))
        assert other.read_text() == "concurrent edit\n"
        assert list(app.iterdir()) == [other] and not list(stage.iterdir())
        other.unlink()


def dependencies(root, revision):
    flags = ["--rev", revision] if revision else []
    temp = root / "parent workspace"
    temp.mkdir()
    outer = temp / "workspace.blood"
    outer.write_text("Workspace { members: invalid }")
    lock = temp / "package.lock"
    lock.write_text("keep parent lock")
    for name, layout in (("archive", ["--library"]), ("branch", ["--library", "--workspace"]),
                         ("shelf", []), ("portal", ["--workspace"])):
        path = root / ("public " + name)
        result = eagle(root, "new", name, *layout, "--dir", path, "--install", *flags, TMPDIR=str(temp))
        assert lock.read_text() == "keep parent lock" and set(temp.iterdir()) == {outer, lock}
        assert "package.lock" in result
        actual = (path / "package.lock").read_bytes()
        assert actual.startswith(b"Lock {")
        eagle(path, "deps")
        assert (path / "package.lock").read_bytes() == actual
    commands = [
        ["new", "press", "--typed", "--split", *flags],
        ["gen.resource", "Library", "Book", "books", "title", "--conditional"],
    ]
    recipe = batch_file(root, commands)
    source = root / "ordinary"
    source.mkdir()
    eagle(source, "batch", recipe)
    eagle(source / "press", "deps")
    expected = (source / "press" / "package.lock").read_bytes()
    # The first resolution populated the package cache. The isolated
    # installer must get the same graph without fetching anything.
    eagle(root, "batch", recipe, "--install", "--offline")
    project = root / "press"
    assert (project / "package.lock").read_bytes() == expected
    assert describe(project, "doctor", "--json")["ok"]
    for option in ["--fetch", "--frozen", "--offline"]:
        eagle(project, "deps", option)
        assert (project / "package.lock").read_bytes() == expected
    eagle(project, "check", "--frozen")
    eagle(project, "gen.assets")
    result = subprocess.run([EAGLE, "deps", "--frozen"], cwd=project, capture_output=True, timeout=120)
    assert result.returncode != 0
    assert (project / "package.lock").read_bytes() == expected


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    with TemporaryDirectory() as tmp:
        preview(Path(tmp))
        race(Path(tmp))
        print("Verified fresh installation preflight, process isolation and failure cleanup")
    if "--check" in sys.argv:
        with TemporaryDirectory() as tmp:
            dependencies(Path(tmp), revision)
            print("Standalone, workspace, library and offline split locks matched normal resolution")
