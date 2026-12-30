"""One isolated PostgreSQL instance per suite. Never accept an existing DB URL."""
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "tests/library"))
from cluster import tools

QUERIES = {
    "read": "SELECT id, title FROM books WHERE id = $1",
    "bump": "UPDATE books SET version = version + 1 WHERE id = $1 RETURNING version",
}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Cluster:
    def __init__(self, root):
        self.root, self.bin, self.port = root, tools(), free_port()
        self.password = secrets.token_hex(20)
        self.log = root / "postgres.log"

    def sql(self, text, database="bench"):
        command = [self.bin / "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-h", str(self.root),
                   "-p", str(self.port), "-U", "admin", "-d", database]
        return subprocess.check_output(command, input=text, text=True, timeout=15).strip()

    def env(self, pool):
        return dict(PGPORT=str(self.port), PGPOOL=str(pool), PGPASSWORD=self.password,
                    PGURL=f"postgresql://bench:{self.password}@127.0.0.1:{self.port}/bench?sslmode=disable")

    def reset(self):
        self.sql((HERE / "reset.sql").read_text() + "\nVACUUM ANALYZE public.books;")

    def clients(self):
        rows = self.sql("SELECT pid FROM pg_stat_activity WHERE usename='bench' ORDER BY pid")
        return list(map(int, rows.split()))

    def settings(self):
        return json.loads(self.sql("""
            SELECT json_build_object('version', version(), 'started', pg_postmaster_start_time(),
                   'system_identifier', (SELECT system_identifier::text FROM pg_control_system()),
                   'settings', (SELECT json_object_agg(name, setting) FROM pg_settings
                   WHERE name IN ('fsync','synchronous_commit','full_page_writes','shared_buffers',
                         'default_transaction_isolation','wal_sync_method','checkpoint_timeout',
                         'max_connections','jit','track_io_timing','max_wal_size')))"""))

    def stats(self):
        # pg_stat_statements normalizes the literal increment 1 to $2.
        rows = json.loads(self.sql("""
            SELECT coalesce(json_agg(json_build_array(query,calls,rows,total_exec_time,
                               wal_bytes,shared_blks_hit,shared_blks_read)), '[]'::json)
            FROM pg_stat_statements
            WHERE userid='bench'::regrole AND query LIKE '%books%'"""))
        result = {}
        for text, calls, count, ms, wal, hit, read in rows:
            shape = text.replace("version + $2 ", "version + 1 ")
            key = next((k for k, v in QUERIES.items() if v == shape), None)
            if not key or key in result:
                raise ValueError(f"unexpected query {text!r}")
            result[key] = dict(calls=calls, rows=count, exec_ms=ms, wal_bytes=wal, hits=hit, reads=read)
        return result

    def check_versions(self, expected):
        data = self.sql("SELECT id,version FROM books WHERE version<>0 ORDER BY id")
        actual = {int(k): int(v) for k, v in (line.split("|") for line in data.splitlines())}
        if actual != expected:
            raise ValueError(f"database version mismatch: {actual} vs {expected}")


@contextmanager
def postgres(cpus):
    with TemporaryDirectory(prefix="pg-compare-") as path:
        db = Cluster(Path(path))
        data = db.root / "data"
        subprocess.run([db.bin / "initdb", "-D", data, "--username=admin", "--no-locale",
                        "--encoding=UTF8", "--auth-local=trust", "--auth-host=scram-sha-256"],
                       check=True, stdout=subprocess.DEVNULL, timeout=60)
        with (data / "postgresql.conf").open("a") as f:
            f.write(f"""
listen_addresses = '127.0.0.1'
port = {db.port}
unix_socket_directories = '{path.replace("'", "''")}'
shared_preload_libraries = 'pg_stat_statements'
fsync = on
synchronous_commit = on
full_page_writes = on
statement_timeout = '15s'
checkpoint_timeout = '30min'
max_wal_size = '2GB'
log_line_prefix = '%p %u '
""")
        with db.log.open("wb") as out:
            proc = subprocess.Popen(["taskset", "-c", ",".join(map(str, cpus)), db.bin / "postgres",
                                     "-D", data], stdout=out, stderr=out)
            try:
                for _ in range(400):
                    if proc.poll() is not None:
                        raise RuntimeError(db.log.read_text()[-1200:])
                    if (db.root / f".s.PGSQL.{db.port}").exists():
                        try:
                            db.sql("SELECT 1", "postgres")
                            break
                        except subprocess.CalledProcessError:
                            pass
                    time.sleep(.05)
                else:
                    raise TimeoutError("PostgreSQL did not start")
                db.sql(f"CREATE ROLE bench LOGIN PASSWORD '{db.password}'; CREATE DATABASE bench;", "postgres")
                db.sql((HERE / "schema.sql").read_text())
                db.reset()
                yield db
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    raise
