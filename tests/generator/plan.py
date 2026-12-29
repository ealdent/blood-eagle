"""Check CLI discoverability, read-only preflight and exact plan/install parity."""

from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory

from fresh import EAGLE, describe, eagle


def files(root):
    return {str(item.relative_to(root)): item.read_bytes() for item in root.rglob("*") if item.is_file()}


def install(root, *args):
    old = files(root)
    summary = describe(root, "plan", *args)
    assert summary["format"] == 1 and summary["command"] == args[0]
    assert all("source" not in row for row in summary["files"])
    detailed = describe(root, "plan", "--source", *args)
    assert files(root) == old
    directory = root / detailed["root"]
    assert str(directory.resolve()).startswith(str(root.resolve()))
    expected = old.copy()
    for row in detailed["files"]:
        name = str((directory / row["path"]).relative_to(root))
        assert row["action"] == ("create" if name not in old else "update")
        assert row["previous_bytes"] == (len(old[name]) if name in old else None)
        data = row.pop("source").encode()
        assert len(data) == row["bytes"]
        expected[name] = data
    assert summary == detailed
    eagle(root, *args)
    assert files(root) == expected
    return summary


def rejection(root, *args):
    before = files(root)
    result = subprocess.run([EAGLE, *args], cwd=root, capture_output=True, text=True, timeout=60)
    assert result.returncode == 2 and not result.stdout, result
    assert files(root) == before
    return result.stderr


def hyphenated(root):
    """Run each suggested command exactly as a shell would read it."""
    message = rejection(root, "new", "ealdent-com", "--workspace")
    assert message == (
        "eagle: The project name becomes a Blood namespace. Hyphens aren't allowed in namespace names.\n"
        "Use ealdent_com for the app and --dir to keep the folder name ealdent-com:\n\n"
        "  eagle new ealdent_com --dir ealdent-com --workspace\n"
    )
    cases = [
        (["new", "ealdent-com", "--workspace"], "ealdent-com", "apps/ealdent_com/main.blood"),
        (["new", "my-app", "--typed", "--dir", "it's $HOME"], "it's $HOME", "main.blood"),
    ]
    for args, directory, entry in cases:
        for prefix in ([], ["plan"], ["plan", "--source"]):
            suggested = shlex.split(rejection(root, *prefix, *args).splitlines()[-1])
            assert suggested[:len(prefix) + 1] == ["eagle", *prefix]
            assert suggested.count("--dir") == 1
            if prefix:
                assert describe(root, *suggested[1:])["root"] == directory
            else:
                assert not (root / directory).exists()
                eagle(root, *suggested[1:], "--dry-run")
                assert not (root / directory).exists()
                create = suggested[1:]
        eagle(root, *create)
        assert (root / directory / entry).is_file()
    for name in ("My-App", "2-fast", "my--app", "my-app-"):
        assert rejection(root, "new", name) == "eagle: project name must be a lowercase Blood identifier\n"


def exercise(root):
    all_commands = {entry["name"]: entry for entry in describe(root, "help", "--json")}
    assert all_commands["gen.json"]["plannable"] and not all_commands["gen.cert"]["plannable"]
    assert len(all_commands["server"]["usage"]) == 2
    assert "eagle gen.json" in eagle(root, "help", "gen.json")
    assert "JSON" in eagle(root, "gen")
    assert "Fields use name" in eagle(root, "gen.schema", "--help")
    assert set(row["name"] for row in describe(root, "gen", "--json")) == {
        name for name in all_commands if name.startswith("gen.")
    }
    for name in all_commands:
        focused = describe(root, "help", name, "--json")
        if name != "gen":
            assert focused == [all_commands[name]]
    eagle(root, "help", "bogus", code=2)
    eagle(root, "gen.schema", "--help", "--extra", code=2)
    for forbidden in ("server", "release", "gen.secret", "gen.cert", "gen.bogus", "test", "migrate", "upgrade"):
        eagle(root, "plan", forbidden, code=2)
    assert not list(root.iterdir())
    initial = install(root, "new", "demo", "--dir", "project", "--split", "--typed")
    assert initial["needs_lock"]
    app = root / "project"
    context = install(app, "gen.resource", "Library", "Book", "books", "title", "tags:array:string")
    assert context["needs_lock"]
    install(app, "gen.pulse", "Library", "Book", "books", "--javascript")
    install(app, "gen.release", "--docker")
    pin = install(app, "pin", "1" * 40)
    assert pin["needs_lock"]
    registry = app / "apps" / "demo" / "registry.blood"
    registry.write_text(registry.read_text() + "\n// Local edit\n")
    before = files(app)
    eagle(app, "plan", "--source", "gen.schema", "Owner", "owners", "name", code=2)
    assert files(app) == before


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        exercise(Path(temp))
    with TemporaryDirectory() as temp:
        hyphenated(Path(temp))
        print("Help and read-only preflight match the installed files")
