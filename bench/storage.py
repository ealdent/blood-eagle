"""Checked HTTP reads from identical SQLite and PostgreSQL applications."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from selectors import DefaultSelector
import socket
import sys
from tempfile import TemporaryDirectory
from time import process_time_ns

sys.dont_write_bytecode = True
from traffic import Client, cpu_ns, drive, summary

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "library"))
from cluster import postgres
from listener import BINARY, HOST, running


def backends(db, adapter):
    if adapter == "sqlite":
        return set()
    pids = db.sql("SELECT pid FROM pg_stat_activity WHERE application_name='blood-eagle-library'")
    return {int(pid) for pid in pids.splitlines()}


def serve(db, adapter, readers, clients, args):
    with running(db, readers=readers, split=False) as server:
        body, _ = server.request("GET", "/api/books/1", [200])
        assert json.loads(body) == {"id": 1, "title": "Water", "year": 2018, "author": "L. Chen", "version": 1}
        with ExitStack() as scope, DefaultSelector() as selector:
            sockets = []
            for _ in range(clients):
                sock = scope.enter_context(socket.create_connection((HOST, server.port), timeout=5))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.setblocking(False)
                sockets.append(Client(sock, [("/api/books/1", 200, body.encode())]))
            drive(selector, sockets, args.warmup_ms)
            pids = backends(db, adapter)
            pg_start = sum(cpu_ns(pid) for pid in pids)
            before = cpu_ns(server.pid)
            started = process_time_ns()
            times, elapsed = drive(selector, sockets, args.duration_ms)
            driver = process_time_ns() - started
            cpu = cpu_ns(server.pid) - before
            db_cpu = sum(cpu_ns(pid) for pid in pids) - pg_start
            stable = pids == backends(db, adapter)
            latencies = times["/api/books/1"]
    return {
        "adapter": adapter, "readers": readers, "clients": clients,
        "elapsed_ns": elapsed, **summary(latencies, elapsed),
        "server_cpu_ns_per_response": round(cpu / len(latencies)),
        "postgres_backends": len(pids),
        "backend_cpu_ns_per_response": round(db_cpu / len(latencies)) if stable else None,
        "client_cpu_cores": round(driver / elapsed, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--readers", nargs="+", default=[0, 2, 4], type=int, choices=range(9))
    parser.add_argument("--clients", nargs="+", default=[1, 8, 16], type=int)
    parser.add_argument("--duration-ms", type=int, default=1200)
    parser.add_argument("--warmup-ms", type=int, default=250)
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    if (not 1 <= args.rounds <= 50 or not 1 <= args.duration_ms <= 15000
            or not 1 <= args.warmup_ms <= 5000 or not all(1 <= c <= 32 for c in args.clients)):
        parser.error("check round, duration, warmup and concurrency limits")
    samples = []
    with TemporaryDirectory() as tmp, postgres() as cluster:
        dbs = {"sqlite": Path(tmp) / "shelf.sqlite3", "postgres": cluster}
        version = cluster.sql("SHOW server_version")
        for db in dbs.values():
            with running(db) as server:
                server.request("POST", "/api/books", [201],
                               {"title": "Water", "author": "L. Chen", "year": 2018})
        for i in range(args.rounds):
            for count in args.clients:
                for readers in (args.readers if i % 2 == 0 else reversed(args.readers)):
                    for name in (list(dbs) if i % 2 == 0 else reversed(dbs)):
                        row = serve(dbs[name], name, readers, count, args)
                        samples.append({"round": i + 1, **row})
    print(json.dumps({
        "sha256": sha256(BINARY.read_bytes()).hexdigest(), "postgres": version,
        "runtime_threads": os.environ.get("BLOOD_THREADS", "default"), "split": False,
        "clock_ticks": os.sysconf("SC_CLK_TCK"), "rounds": args.rounds,
        "warmup_ms": args.warmup_ms, "duration_ms": args.duration_ms, "rows": samples,
    }, indent=2))


if __name__ == "__main__":
    main()
