"""Kill the native example at two committed checkpoints, then verify recovery."""

import json
import selectors
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT = 10
BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/worker").resolve()


def run(*args):
    return subprocess.run(
        [BINARY, *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
        timeout=TIMEOUT,
        check=True,
    ).stdout.splitlines()


def interrupt(marker, *args):
    # The worker writes one line, then blocks on stdin before any further
    # mutations. Use a pipe held open by this process instead of timing sleeps.
    with subprocess.Popen(
        [BINARY, *args, "--hold"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as child:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                if not selector.select(TIMEOUT):
                    raise TimeoutError(f"no {marker!r} from worker")
            line = child.stdout.read1(1024).decode()
            assert line == marker + "\n", (line, marker)
        finally:
            child.kill()
            child.wait(timeout=TIMEOUT)
        assert child.returncode == -signal.SIGKILL, child.returncode


def check(directory):
    interrupt("accepted 41", "enqueue", directory, "41")
    assert run("list", directory) == []
    assert run("enqueue", directory, "41") == ["duplicate 41"]
    assert run("drain", directory) == ["written 41", "completed 41"]
    assert run("enqueue", directory, "42") == ["accepted 42"]
    interrupt("written 42", "drain", directory)
    visible = run("list", directory)
    books = [
        {"id": 42, "title": "The Wind & the Willows <River Edition>"},
        {"id": 7, "title": "The Secret Garden"},
    ]
    assert [json.loads(line) for line in visible] == [
        {"id": 41, "books": books},
        {"id": 42, "books": books},
    ]
    assert run("drain", directory) == ["replayed 42", "completed 42"]
    assert run("enqueue", directory, "42") == ["duplicate 42"]
    assert run("drain", directory) == []
    assert run("list", directory) == visible


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder) / "catalog")
    print("Recovered both process kills with one export per ID and no pending jobs.")
