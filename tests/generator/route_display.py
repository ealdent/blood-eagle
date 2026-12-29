"""Compare route output on real pseudo-terminals, pipes and redirects.

A stub application supplies the inventory, so this needs only the built CLI.
"""

import fcntl
import json
import os
from pathlib import Path
import pty
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import termios


EAGLE = Path(sys.argv[1] if len(sys.argv) > 1 else "build/eagle").resolve()
ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
LONG = "/libraries/{library}/collections/{collection}/volumes/{volume}/chapters/{chapter}/notes"


def route(id, method, pattern, handler, **fields):
    return {"status": 200, "method": method, "id": id, "host_pattern": "", "pattern": pattern,
            "handler": handler, "source": "app.blood", "sources": [], "inline_handler": False,
            "focused_test": "", "allow": "", "middleware": [], "services": [], "max_body": None, "weight": 0, **fields}


SHORT = [route(1, "GET", "/", "home", inline_handler=True), route(2, "DELETE", "/books/{id}", "books.delete")]
ROUTES = SHORT + [
    route(3, "GET", LONG, "notes.index", sources=[{"stage": "dispatch", "file": "app.blood", "symbol": "answer"}]),
    route(4, "GET", "/книги/東京/é", "unicode", middleware=["headers", "session"]),
    # A raw C1 control, a bidirectional override, an escaped ESC and quoted text.
    route(5, "GET", "/odd", "danger\x9b31m\u202eend", summary='say "hi" \\ \x1b[2J\n"method": "GET"'),
]

STUB = """#!{python}
import pathlib, sys
here = pathlib.Path(__file__).parent
name = sys.argv[1]
sys.stdout.buffer.write((here / name).read_bytes())
sys.stdout.flush()
code = here / "code"
sys.exit(int(code.read_text()) if code.exists() else 0)
"""


def environment(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "COLORTERM", "TERM")}
    return {**env, "TERM": "xterm-256color", **extra}


def terminal(cwd, *args, columns=120, code=0, **env):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, columns, 0, 0))
    proc = subprocess.Popen([EAGLE, *args], cwd=cwd, stdin=subprocess.DEVNULL, stdout=slave,
                            stderr=subprocess.PIPE, env=environment(**env))
    os.close(slave)
    chunks = []
    while True:
        try:
            chunk = os.read(master, 65536)
        except OSError:  # Linux reports EIO once the child closes its side.
            break
        if not chunk:
            break
        chunks.append(chunk)
    os.close(master)
    err = proc.stderr.read().decode()
    assert proc.wait(timeout=30) == code, (args, proc.returncode, err)
    return b"".join(chunks).decode().replace("\r\n", "\n")


def piped(cwd, *args, code=0, **env):
    done = subprocess.run([EAGLE, *args], cwd=cwd, capture_output=True, env=environment(**env), timeout=30)
    assert done.returncode == code, (args, done.returncode, done.stderr)
    return done.stdout


def document(text):
    """Return the heading and the parsed JSON, which must begin on its own line."""
    plain = ESCAPE.sub("", text)
    start = re.search(r"^[\[{]", plain, re.M).start()
    return plain[:start], json.loads(plain[start:]), plain[start:]


def safe(text):
    rest = ESCAPE.sub("", text)
    assert not re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]", rest), repr(rest)


def main():
    with TemporaryDirectory(prefix="eagle-route-display-") as temp:
        root = Path(temp)
        app = root / "app"
        app.write_text(STUB.format(python=sys.executable))
        app.chmod(0o755)
        cli = ("routes", "--app", "./app")

        def inventory(rows):
            # Uneven spacing, a non-canonical number and a missing newline must survive a pipe.
            raw = json.dumps(rows, ensure_ascii=False, separators=(" ,", ":  ")).encode()
            raw = raw.replace(b'"weight":  0', b'"weight":  1.50e3', 1)
            (root / "routes").write_bytes(raw)
            return raw

        raw = inventory(ROUTES)
        want = json.loads(raw)

        # Pipes and redirects keep the application's bytes, whatever the terminal settings say.
        assert piped(root, *cli) == raw == piped(root, *cli, "--json") == piped(root, *cli, COLORTERM="truecolor")
        with (root / "routes.json").open("wb") as file:
            subprocess.run([EAGLE, *cli], cwd=root, stdout=file, check=True, env=environment(), timeout=30)
        assert (root / "routes.json").read_bytes() == raw
        assert terminal(root, *cli, "--json") == raw.decode()

        pretty = piped(root, *cli, "--pretty").decode()
        assert json.loads(pretty) == want and pretty.startswith("[\n  {\n    \"status\": 200,") and pretty.endswith("]\n")
        assert "1.50e3" in pretty and "↳" not in pretty
        safe(pretty)
        assert "\x1b" not in pretty

        for columns in (40, 120):
            shown = terminal(root, *cli, columns=columns)
            safe(shown)
            head, value, body = document(shown)
            assert value == want and body == pretty
            assert "5 routes" in head and "↳ handler" in head and "• source" in head
            assert max(map(len, head.splitlines())) <= 40
            assert "\x1b[1;38;5;167m\"DELETE\"" in shown and "\x1b[1;38;5;94m\"/books/{id}\"" in shown
        assert "38;2;236;81;65" in terminal(root, *cli, COLORTERM="truecolor")
        assert "\x1b[1;31m" in terminal(root, *cli, TERM="xterm")
        head, value, _ = document(terminal(root, *cli, "--no-icons"))
        assert value == want and "handler" in head and head.isascii()

        for env in ({"NO_COLOR": "1"}, {"TERM": "dumb"}, {"TERM": ""}):
            shown = terminal(root, *cli, **env)
            assert "\x1b" not in shown and document(shown)[1] == want
            table = terminal(root, *cli, "--table", **env)
            assert "\x1b" not in table and "handler" in table
            assert ("↳" in table) == ("NO_COLOR" in env)
        assert "\x1b[" in terminal(root, *cli, NO_COLOR="")

        # The piped table is unchanged. A terminal table labels every long value in full.
        assert piped(root, *cli, "--table").startswith(b"METHOD   PATH")
        for columns in (40, 100):
            table = ESCAPE.sub("", terminal(root, *cli, "--table", columns=columns))
            safe(table)
            assert f"GET  {LONG}\n" in table and "GET  /книги/東京/é\n" in table
            assert "↳ handler     notes.index\n" in table and "• source      app.blood\n" in table
            assert "danger\\u009b31m\\u202eend" in table
        plain = terminal(root, *cli, "--table", "--no-icons", NO_COLOR="1")
        assert "↳" not in plain and "•" not in plain and "handler     notes.index" in plain

        inventory(SHORT + [route(4, "GET", "/東京", "unicode")])
        lines = ESCAPE.sub("", terminal(root, *cli, "--table", columns=80)).splitlines()
        assert lines[0].split() == ["METHOD", "PATH", "HANDLER", "LANE", "SOURCE"] and len(lines) == 4
        # The two wide characters in the last row occupy one more cell each.
        assert lines[1].index("↳") == lines[2].index("↳") == lines[3].index("↳") + 2
        assert "↳" not in lines[0] and lines[0].index("HANDLER") == lines[1].index("home")

        # One route, a routing miss and the inventory check keep their status codes.
        (root / "inspect").write_text(json.dumps(ROUTES[2]))
        one = (*cli, "--info", "/x")
        assert json.loads(piped(root, *one)) == ROUTES[2] == document(terminal(root, *one))[1]
        detail = ESCAPE.sub("", terminal(root, *one, "--table"))
        assert "• stage       dispatch  app.blood  answer\n" in detail
        located = terminal(root, *one, "--locations")
        assert document(located)[1] == json.loads(piped(root, *one, "--locations"))
        assert "(unreadable_source)" in terminal(root, *one, "--locations", "--table")
        (root / "inspect").write_text(json.dumps({"status": 405, "method": "POST", "allow": "GET"}))
        assert terminal(root, *one, "--table").endswith("405  POST  Allow  GET\n")

        found = json.loads(piped(root, *cli, "--check", code=1))
        assert document(terminal(root, *cli, "--check", code=1))[1] == found
        assert json.loads(piped(root, *cli, "--check", "--pretty", code=1)) == found
        text = terminal(root, *cli, "--check", "--table", code=1)
        assert text.encode() == piped(root, *cli, "--check", "--table", code=1)

        for flags in (("--json", "--pretty"), ("--table", "--json"), ("--table", "--pretty"), ("--json", "--json")):
            piped(root, *cli, *flags, code=2)
        piped(root, "inspect", "GET", "/", "--pretty", "--app", "./app", code=2)

        (root / "routes").write_text("not json\x1b[2J\n")
        terminal(root, *cli, code=2)
        assert piped(root, *cli) == b"not json\x1b[2J\n"
        (root / "code").write_text("7")
        assert terminal(root, *cli, code=7) == "not json\\u001b[2J\n"
        piped(root, *cli, code=7)
    print("Route output matches on terminals, pipes and redirects.")


if __name__ == "__main__":
    main()
