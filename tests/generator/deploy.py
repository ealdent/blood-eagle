"""Verify explicit container packaging without publishing any ports."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4

from fresh import command, describe, eagle, listener, request


def create(root, kind):
    args = ["--split", "--typed"] if kind != "plain" else []
    eagle(root, "new", "trail", *args)
    app = root / "trail"
    eagle(app, "gen.release", "--docker", "--docker", code=2)
    eagle(app, "gen.assets", "--docker", code=2)
    if kind == "plain":
        eagle(app, "gen.release", "--docker")
    else:
        # Retain a team's local release policy when adding container support.
        eagle(app, "gen.release")
        policy = app / "apps" / "trail" / "release.blood"
        policy.write_text(policy.read_text() + "\n// Local release policy\n")
        saved = policy.read_bytes()
        state = (app / "eagle.json").read_bytes()
        (app / ".dockerignore").write_text("local rules\n")
        eagle(app, "gen.release", "--docker", code=2)
        assert (app / "eagle.json").read_bytes() == state and not (app / "Dockerfile").exists()
        assert (app / ".dockerignore").read_text() == "local rules\n"
        (app / ".dockerignore").unlink()
        eagle(app, "gen.release", "--docker", "--dry-run")
        assert (app / "eagle.json").read_bytes() == state and not (app / "Dockerfile").exists()
        eagle(app, "gen.release", "--docker")
        assert policy.read_bytes() == saved
        eagle(app, "gen.auth", "Accounts", "User", "users", "--persistent")
        eagle(app, "gen.json", "Library", "Book", "books", "title", "--scope")
        if kind == "socket":
            eagle(app, "gen.channel", "Room", "--scope", "--worker")
    eagle(app, "gen.release", "--docker", code=2)
    assert (app / ".dockerignore").read_text().startswith("**\n")
    recipe = (app / "Dockerfile").read_text()
    assert "USER 65532:65532" in recipe and 'ENTRYPOINT ["./trail"]' in recipe
    assert "BLOOD_BIND=" not in recipe and "COPY ." not in recipe
    assert "build/release/trail /srv/eagle/trail" in recipe
    return app


def exercise(app, binary, kind):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = dict(BLOOD_DB_PATH=str(root / "state.sqlite3"), BLOOD_PUBLIC_ORIGIN="https://trail.example",
                   BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(),
                   BLOOD_AUTH_PATH=str(root / "journal"), BLOOD_MAIL_PATH=str(root / "mail"))
        for address in ("127.0.0.1", "0.0.0.0"):
            eagle(app, "release.check", "--app", binary, BLOOD_BIND=address, **env)
        for address in ("localhost", "127.0.0.1:4000", "0", ""):
            eagle(app, "release.check", "--app", binary, code=2, BLOOD_BIND=address, **env)
            result = subprocess.run(
                [binary, "serve"], cwd=app, text=True, capture_output=True, timeout=15,
                env=dict(os.environ, **env, BLOOD_BIND=address),
            )
            assert result.returncode == 1 and "BLOOD_BIND" in result.stderr
        assert not any(root.iterdir())
        assert describe(app, "config", "--app", binary)["port"] == 4000
        with listener(app, binary, BLOOD_BIND="127.0.0.1", **env) as port:
            assert request(port, "GET", "/health")[0] == 200
            assert request(port, "GET", "/")[0] == 200
            if kind != "plain":
                assert request(port, "GET", "/api/books")[0] == 401


def run_container(app):
    # Use a unique image tag, no mounts and no host networking. The probe
    # runs inside the isolated container on its own loopback device.
    image = "eagle-trail-test:" + uuid4().hex
    bundle = app / "build" / "release"
    assert (bundle / "priv" / "static").is_dir()
    (bundle / "private-canary").write_text("fixture\n")
    (app / ".env").write_text("fixture\n")
    command(app, "docker", "build", "--network=none", "--tag", image, ".")
    container = ""
    try:
        opts = ["docker", "run", "--network=none", "--read-only"]
        config = command(app, *opts, "--rm", image, "config")
        assert json.loads(config)["port"] == 4000
        command(app, *opts, "--rm", image, "release.check")
        command(app, *opts, "--rm", "--env", "BLOOD_BIND=bad", image, "release.check", code=2)
        container = command(app, *opts, "--detach", "--env", "BLOOD_BIND=0.0.0.0", image, "serve").strip()
        assert command(app, "docker", "exec", container, "id", "-u").strip() == "65532"
        for name in ("private-canary", ".env", "package.lock", "eagle.json"):
            command(app, "docker", "exec", container, "test", "!", "-e", name)
        probe = r"""exec 3<>/dev/tcp/127.0.0.1/4000
printf 'GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n' >&3
read -r status <&3
printf '%s' "$status"
"""
        for _ in range(30):
            check = subprocess.run(
                ["docker", "exec", container, "/bin/bash", "-ec", probe],
                cwd=app, text=True, capture_output=True, timeout=15,
            )
            if check.returncode == 0 and " 200 " in check.stdout:
                break
            sleep(0.1)
        else:
            raise AssertionError("isolated container did not serve /health")
        command(app, "docker", "stop", "--time", "30", container)
        assert command(app, "docker", "inspect", "--format", "{{.State.ExitCode}}", container).strip() == "0"
    finally:
        if container:
            command(app, "docker", "rm", "--force", container)
        command(app, "docker", "image", "rm", image)


if __name__ == "__main__":
    for scenario in os.environ.get("EAGLE_DEPLOY_SCENARIOS", "plain data socket").split():
        assert scenario in ("plain", "data", "socket")
        with TemporaryDirectory() as temp:
            app = create(Path(temp), scenario)
            eagle(app, "deps")
            command(app, "blood", "check", "--all-errors")
            docker = scenario == "plain" and os.environ.get("EAGLE_DOCKER_TEST") == "1"
            if docker:
                eagle(app, "release")
                binary = app / "build" / "release" / "trail"
            else:
                binary = app / "server"
                command(app, "blood", "build", "trail.main", "--dev", "--all-errors", "-o", binary)
            exercise(app, binary, scenario)
            eagle(app, "test")
            if docker:
                run_container(app)
            print(f"{scenario} deployment checks passed")
