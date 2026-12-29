"""Export the real application inventory, merge translations and verify a read-only check."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys

EAGLE = Path(sys.argv[1] if len(sys.argv) > 1 else "build/eagle").resolve()
LANGUAGES = Path(sys.argv[2] if len(sys.argv) > 2 else "build/languages").resolve()
LOCALES = Path(__file__).resolve().parents[2] / "examples/languages/locales"


def command(cwd, *args, code=0):
    proc = subprocess.run([EAGLE, *args], cwd=cwd, timeout=10, capture_output=True)
    assert proc.returncode == code, (args, code, proc.returncode, proc.stderr[:512])
    if code == 2:
        assert not proc.stdout and proc.stderr.startswith(b"eagle: ")
    elif code == 1 and not proc.stdout:
        assert proc.stderr.startswith(b"eagle: ")
    else:
        assert not proc.stderr
    return proc.stdout


def exercise(root):
    focused, = json.loads(command(root, "help", "gettext.merge", "--json"))
    assert focused["name"] == "gettext.merge" and "--retire-unlisted" in focused["usage"][0]
    for domain in ("default", "errors"):
        pot = root / f"{domain}.pot"
        pot.write_bytes(subprocess.check_output([LANGUAGES, "template", domain], cwd=root, timeout=5))
        for locale in ("en", "fr", "pl"):
            input_po = LOCALES / locale / "LC_MESSAGES" / f"{domain}.po"
            args = ("gettext.merge", pot, locale, "--po", input_po)
            assert command(root, *args) == input_po.read_bytes()
            check = json.loads(command(root, *args, "--check"))
            assert check["translated"] == (2 if domain == "default" else 1)
            assert sum(check.values()) == check["translated"]
    pot = root / "default.pot"
    target = root / "reading.po"
    base = ("gettext.merge", pot, "fr")
    initial = command(root, *base)
    assert b"Language: fr" in initial and b'msgstr[1] ""' in initial
    ja = command(root, "gettext.merge", pot, "ja", "--plural-forms", "nplurals=1; plural=0;")
    assert b'msgstr[0] ""' in ja and b"msgstr[1]" not in ja
    note = b'# Keep this note\r\nmsgid "Welcome, %{name}"\r\nmsgstr "Bonjour %{name}"'
    custom = b'\r\n\r\n#, fuzzy\r\nmsgid "Manual"\r\nmsgstr "Manuel"'
    target.write_bytes(note + custom)
    edit = (*base, "--po", target)
    report = json.loads(command(root, *edit, "--check", code=1))
    assert report["translated"] == report["added"] == report["unlisted"] == 1
    assert command(root, *edit).startswith(note + custom)
    updated = command(root, *edit, "--retire-unlisted")
    assert updated.startswith(note) and b'#~ msgstr "Manuel"' in updated
    assert target.read_bytes() == note + custom
    target.write_bytes(updated)
    assert command(root, *edit, "--retire-unlisted") == updated
    assert json.loads(command(root, *edit, "--check", code=1))["incomplete"] == 1
    supplied = (LOCALES / "fr/LC_MESSAGES/default.po").read_bytes()
    target.write_bytes(supplied.replace(b'%{count} books', b'books'))
    changed = json.loads(command(root, *edit, "--check", code=1))
    assert changed["changed"] == changed["retired"] == 1
    assert b'#~ msgid_plural "books"' in command(root, *edit)
    target.write_bytes(supplied)
    original = {p: p.read_bytes() for p in root.iterdir()}
    for args in (
        ("gettext.merge",), (*base, "--check"), (*base, "--po"),
        (*base, "--plural-forms", "unknown"), (*base, "--retire-unlisted"),
        (*edit, "--plural-forms", "nplurals=2; plural=n!=1;"),
        (*edit, "--po", target), (*edit, "--check", "--check"),
        ("gettext.merge", target, "fr"), ("gettext.merge", pot, "en", "--po", target),
    ):
        command(root, *args, code=2)
    assert {p: p.read_bytes() for p in root.iterdir()} == original
    for invalid in [b'msgid "missing"', b'msgid "bad"\nmsgstr "\xff"', b"not PO"]:
        target.write_bytes(invalid)
        command(root, *edit, code=2)
        assert target.read_bytes() == invalid
    target.write_bytes(b"x" * (1048576 + 1))
    assert command(root, *edit, code=1) == b""


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("Checked six application catalogs, two plural rules, translator edits and incomplete translations")
