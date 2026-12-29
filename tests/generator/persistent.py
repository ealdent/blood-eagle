"""Drive the generated account journal across abrupt process exits and recovery."""

import os
from pathlib import Path
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fresh import HOST, command, describe, eagle, request


def create(root):
    eagle(root, "new", "membership")
    app = root / "membership"
    eagle(app, "gen.auth", "Accounts", "User", "users", "--persistent")
    eagle(app, "gen.release")
    eagle(app, "gen.assets")
    eagle(app, "deps")
    return app


def launch(app, binary, root, env, *steps, crash):
    port = int(env["BLOOD_PORT"])
    with subprocess.Popen([binary, "serve"], cwd=app, env={**os.environ, **env}) as process:
        try:
            until = monotonic() + 10
            while process.poll() is None and monotonic() < until:
                try:
                    assert request(port, "GET", "/health")[2] == b"ok"
                    break
                except ConnectionRefusedError:
                    sleep(.025)
            else:
                raise RuntimeError("journal app failed to listen")
            browser = Path(__file__).with_name("account.mjs")
            subprocess.run(
                ["node", str(browser), *steps],
                env=dict(os.environ, BLOOD_PORT=str(port), AUTH_TEST_DIR=str(root)),
                timeout=75, check=True,
            )
            # Abruptly stop only this disposable process after the browser
            # received acknowledgement. Recovery must retain the committed work.
            if crash:
                process.kill()
                status = process.wait(timeout=8)
                if os.name == "posix":
                    assert status == -signal.SIGKILL
            else:
                process.terminate()
                assert process.wait(timeout=8) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=8)


def exercise(app, binary):
    with TemporaryDirectory() as private, socket.socket() as probe:
        root = Path(private)
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
        probe.close()
        journal = root / "accounts"
        args = ["--app", binary]
        env = {
            "BLOOD_MAIL_PATH": str(root / "mail"),
            "BLOOD_SESSION_KEY": eagle(app, "gen.secret").strip(),
            "BLOOD_PORT": str(port),
            "BLOOD_AUTH_PATH": str(journal),
            "BLOOD_PUBLIC_ORIGIN": f"http://{HOST}:{port}",
        }
        assert describe(app, "inspect", "GET", "/users/settings", *args, **env)["handler"] == "users.settings"
        eagle(app, "routes", *args, **env)
        release = dict(env, BLOOD_PUBLIC_ORIGIN="https://example.test")
        eagle(app, "release.check", *args, **release)
        eagle(app, "release.check", *args, **dict(release, BLOOD_AUTH_PATH=""), code=2)
        for unsafe in ("priv/static/kv", str(root / "mail"), str(root / "mail/db")):
            eagle(app, "release.check", *args, **dict(release, BLOOD_AUTH_PATH=unsafe), code=2)
        if os.name == "posix":
            shared = root / "shared"
            shared.mkdir()
            shared.chmod(0o755)
            eagle(app, "release.check", *args, **dict(release, BLOOD_AUTH_PATH=str(shared)), code=2)
        assert not journal.exists() and not (root / "mail").exists()
        launch(app, binary, root, env, "request", crash=True)
        assert journal.is_dir()
        if os.name == "posix":
            assert journal.stat().st_mode & 0o077 == 0
            assert (root / "mail").stat().st_mode & 0o077 == 0
        launch(app, binary, root, env, "confirm", crash=True)
        launch(app, binary, root, env, "resume", "replay", "logout", crash=True)
        launch(app, binary, root, env, "revoked", crash=False)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp))
        binary = app / "server"
        command(app, "blood", "build", "membership.main", "--dev", "-o", binary)
        exercise(app, binary)
        eagle(app, "test")
        print("Persistent browser proofs, sessions and logout passed three abrupt restarts")
