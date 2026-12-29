"""Exercise readiness timeouts and process lifetimes without compiling a project.

The full watch.py test uses a real Blood executable. This one controls the
generated child's process lifetime independently from the checker's lifetime.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def child():
    directory = Path.cwd()
    role = sys.argv[1]
    if role == "build":
        if (directory / "fail-build").exists():
            sys.exit(1)
        target = Path(sys.argv[sys.argv.index("-o") + 1])
        target.write_bytes(Path(__file__).read_bytes())
        target.chmod(0o700)
        return
    assert role in ("serve", "check")
    (directory / (role + ".pid")).write_text(str(os.getpid()))
    if role == "check":
        print("hidden-check-output", file=sys.stderr, flush=True)
        verdict = directory / "verdict"
        if verdict.exists():
            sys.exit(int(verdict.read_text()))
    while True:
        if role == "serve" and (directory / "exit").exists():
            return
        sleep(.01)


def wait(proc, path, marker=b""):
    deadline = monotonic() + 20
    while monotonic() < deadline and proc.poll() is None:
        if path.exists() and path.stat().st_size and marker in path.read_bytes():
            return path.read_bytes()
        sleep(.02)
    raise AssertionError((proc.poll(), path, path.read_bytes() if path.exists() else None))


def verify(eagle, scenario):
    with TemporaryDirectory(prefix="eagle-readiness-") as tmp:
        root = Path(tmp)
        role = root / "blood"
        role.write_text("#!" + sys.executable + "\n" + Path(__file__).read_text())
        role.chmod(0o700)
        subprocess.run([eagle, "new", "sample"], cwd=root, stdout=subprocess.DEVNULL, check=True)
        project = root / "sample"
        if scenario == "rollback":
            (project / "verdict").write_text("0")
        probe = dict(program=str(role), args=["check"], timeout_ms=2500 if scenario == "timeout" else 60000)
        if scenario == "missing":
            probe["program"] = str(root / "missing")
        args = [eagle, "server", "--watch", "--poll-ms", "30", "--drain-ms", "1000",
                "--ready-check", json.dumps(probe)]
        log = root / "watch.log"
        env = {**os.environ, "PATH": str(root) + os.pathsep + os.environ["PATH"]}
        with log.open("wb") as out, subprocess.Popen(args, cwd=project, env=env, stdout=out, stderr=out) as proc:
            try:
                owners = [int(wait(proc, project / "serve.pid"))]
                if scenario != "missing":
                    owners.append(int(wait(proc, project / "check.pid")))
                if scenario == "rollback":
                    wait(proc, log, b"serving with process")
                    (project / "verdict").write_text("1")
                    source = project / "change.blood"
                    source.write_text("first edit")
                    wait(proc, log, b"server down, waiting for a source change")
                    (project / "fail-build").touch()
                    source.write_text("compile error")
                    wait(proc, log, b"build failed, waiting for a source change")
                    (project / "fail-build").unlink()
                    (project / "verdict").write_text("0")
                    source.write_text("repaired")
                    deadline = monotonic() + 20
                    while log.read_bytes().count(b"serving with process") < 2:
                        assert proc.poll() is None and monotonic() < deadline, log.read_text()
                        sleep(.02)
                    owners.append(int((project / "serve.pid").read_text()))
                elif scenario == "exit":
                    (project / "exit").touch()
                    wait(proc, log, b"application exited during readiness check")
                elif scenario == "timeout":
                    wait(proc, log, b"readiness check timed out")
                elif scenario == "missing":
                    wait(proc, log, b"could not start the readiness check")
                if scenario != "signal":
                    wait(proc, log, b"server down, waiting for a source change")
                proc.send_signal(signal.SIGTERM)
                assert proc.wait(timeout=10) == 0
                text = log.read_bytes()
                assert b"hidden-check-output" not in text
                assert text.count(b"serving with process") == (2 if scenario == "rollback" else 0)
                assert text.count(b"restarting previous build") == (1 if scenario == "rollback" else 0)
                if scenario == "rollback":
                    assert text.count(b"readiness check failed") == 2
                    assert b"keeping the running server" not in text
                for owner in owners:
                    try:
                        os.kill(owner, 0)
                    except ProcessLookupError:
                        continue
                    raise AssertionError(f"readiness left process {owner} running")
                assert not list((project / "build").glob(".eagle-watch-*"))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)


if __name__ == "__main__":
    if sys.argv[1] in ("build", "serve", "check"):
        child()
    else:
        binary = Path(sys.argv[1]).resolve()
        for mode in ("signal", "exit", "missing", "timeout", "rollback"):
            verify(binary, mode)
            print(f"Verified readiness check process cleanup on {mode}", flush=True)
