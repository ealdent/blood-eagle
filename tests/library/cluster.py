"""A disposable loopback PostgreSQL server for integration tests only."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import shutil
import socket
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def tools():
    directory = os.getenv("PG_BINDIR")
    if not directory:
        if binary := shutil.which("initdb"):
            directory = str(Path(binary).parent)
        elif shutil.which("pg_config"):
            directory = subprocess.check_output(["pg_config", "--bindir"], text=True).strip()
    if not directory or not all((Path(directory) / name).is_file()
                                for name in ("initdb", "postgres", "psql")):
        raise SystemExit("Set PG_BINDIR to a PostgreSQL server and client bin directory.")
    return Path(directory)


@dataclass(repr=False)
class Cluster:
    bin: Path
    root: Path
    port: int
    password: str

    @property
    def url(self):
        return (f"postgresql://eagle:{self.password}@127.0.0.1:{self.port}/postgres"
                "?sslmode=disable&connect_timeout=3")

    def command(self):
        return [self.bin / "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-h", str(self.root),
                "-p", str(self.port), "-U", "eagle", "-d", "postgres"]

    def sql(self, text):
        return subprocess.check_output(self.command() + ["-c", text], text=True, timeout=10).strip()


@contextmanager
def postgres():
    """Create an isolated database. Never use a caller's connection URL."""
    binaries = tools()
    with TemporaryDirectory(prefix="eagle-pg-") as tmp:
        root = Path(tmp)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cluster = Cluster(binaries, root, port, secrets.token_hex(24))
        password = root / "password"
        password.write_text(cluster.password + "\n")
        data = root / "data"
        subprocess.run([binaries / "initdb", "-D", data, "--username=eagle", "--no-locale",
                        "--encoding=UTF8", "--auth-local=trust", "--auth-host=scram-sha-256",
                        "--pwfile", password], check=True, stdout=subprocess.DEVNULL, timeout=45)
        password.unlink()
        # The private directory contains the Unix socket and server log.
        # Use a config file so spaces in the temporary path need no shell quoting.
        with (data / "postgresql.conf").open("a") as config:
            config.write("\nlisten_addresses = '127.0.0.1'\n")
            config.write(f"port = {port}\n")
            config.write("unix_socket_directories = '" + tmp.replace("'", "''") + "'\n")
            config.write("statement_timeout = '10s'\n")
        # Run the server as our own child. Reap it even on a failed assertion
        # or when PID 1 does not reap orphaned processes in a test container.
        with (root / "log").open("wb") as log:
            service = subprocess.Popen([binaries / "postgres", "-D", data], stdout=log, stderr=log)
            try:
                deadline = monotonic() + 20
                while service.poll() is None and monotonic() < deadline:
                    if (root / f".s.PGSQL.{port}").exists():
                        probe = subprocess.run(cluster.command() + ["-c", "SHOW server_version"],
                                               capture_output=True, text=True, timeout=3)
                        if probe.returncode == 0:
                            version = probe.stdout.strip()
                            break
                    sleep(.025)
                else:
                    raise RuntimeError(f"PostgreSQL did not start (exit {service.poll()})")
                print(f"Testing PostgreSQL {version} on a disposable loopback cluster.", file=sys.stderr, flush=True)
                yield cluster
            finally:
                if service.poll() is None:
                    service.send_signal(signal.SIGINT)
                try:
                    service.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    service.kill()
                    service.wait()
                    raise
