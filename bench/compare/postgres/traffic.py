"""Count PostgreSQL protocol bytes through a local relay in an untimed pass."""
import argparse
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
from select import select
import signal
import socket
import socketserver
import subprocess
from threading import Thread

from paired import (LOAD, RATIOS, SERVERS, check_sql, ensure, metadata, postgres,
                    preflight, run, server)
from results import validate


class Connection(socketserver.BaseRequestHandler):
    def handle(self):
        # A request can only complete after both counters have advanced. Each
        # connection has one writer. Snapshot only at the client's barriers.
        counts = [0, 0]
        self.server.sessions.append(counts)
        try:
            with socket.create_connection(self.server.destination, timeout=10) as remote:
                ends = [self.request, remote]
                for sock in ends:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                while True:
                    for sock in select(ends, [], [])[0]:
                        chunk = sock.recv(65536)
                        if not chunk:
                            return
                        i = ends.index(sock)
                        counts[i] += len(chunk)
                        ends[1-i].sendall(chunk)
        except OSError as exc:
            self.server.failures.append(str(exc))


class Relay(socketserver.ThreadingTCPServer):
    request_queue_size = 32

    def __init__(self, db):
        super().__init__((run.HOST, 0), Connection)
        self.db = db
        self.destination = (run.HOST, db.port)
        self.sessions = []
        self.failures = []
        self.clients = db.clients

    def env(self, pool):
        original = self.db.env(pool)
        port = self.server_address[1]
        original['PGPORT'] = str(port)
        original['PGURL'] = original['PGURL'].replace(f":{self.db.port}/", f":{port}/")
        return original

    def totals(self, pool):
        ensure(len(self.sessions) == pool and not self.failures, "unexpected relay connections")
        return [sum(x) for x in zip(*self.sessions)]


def measure(db, cpus, name, cell):
    case, pool, clients, requests, warmup = cell
    db.reset()
    with Relay(db) as relay:
        worker = Thread(target=relay.serve_forever, args=(.05,))
        worker.start()
        try:
            with server(relay, name, pool, cpus["server"]) as (_, port):
                load = run.launch([LOAD, "-addr", f"{run.HOST}:{port}", "-case", case,
                                   "-clients", str(clients), "-warmup", str(warmup),
                                   "-requests", str(requests)], cpus["driver"], {"GOMAXPROCS": "1"},
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                try:
                    run.expect(load, "ready")
                    sessions = db.clients()
                    ensure(len(sessions) == pool, "pool size")
                    db.sql("SELECT pg_stat_statements_reset()")
                    before = relay.totals(pool)
                    run.resume(load)
                    run.expect(load, "done")
                    after = relay.totals(pool)
                    run.resume(load)
                    row = json.loads(load.stdout.readline())
                    ensure(load.wait(timeout=10) == 0 and db.clients() == sessions,
                           "failed client or new session")
                    row.update(case=case, clients=clients, warmup=warmup, requests=requests,
                               sql=db.stats())
                    check_sql(row)
                    per_key = (warmup+requests)*RATIOS[case]//10
                    db.check_versions({1001+i: per_key for i in range(clients)} if case == "spread"
                                      else ({42: per_key*clients} if per_key else {}))
                    up, down = [a-b for a,b in zip(after,before)]
                    ensure(min(up,down) > 0, "no protocol data")
                    return dict(server=name, case=case, clients=clients, pool=pool,
                                operations=row["all"]["count"], warmup=row["warm_count"],
                                calls={k: v["calls"] for k,v in row["sql"].items()},
                                http_up=row["sent"], http_down=row["received"],
                                db_up=up, db_down=down)
                finally:
                    if load.poll() is None:
                        run.stop(load)
        finally:
            relay.shutdown()
            worker.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("primary", type=Path)
    args = parser.parse_args()
    with args.primary.open() as f:
        base, *rows = map(json.loads, f)
    validate(base, rows, check_source=True)
    cpus = base["cpus"]
    os.sched_setaffinity(0, cpus["driver"])
    ensure(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "cannot reap helpers")
    signal.signal(signal.SIGALRM, run.timeout)
    cells = [cell for cell in base["matrix"] if cell[1:3] == [8, 16]]
    ensure(len(cells) == 5, "expected all five workloads")
    with postgres(cpus["db"]) as db:
        verified = {app: [list(item) for item in statements]
                    for app, statements in preflight(db, cpus).items()}
        meta = metadata(cpus, cells, 2, db, verified)
        for k in ("head", "prepared", "sha256"):
            ensure(meta[k] == base[k], f"changed since primary: {k}")
        for k in ("version", "settings"):
            ensure(meta["postgres"][k] == base["postgres"][k], f"PostgreSQL {k} changed")
        source = Path(__file__).resolve()
        meta['sha256'][str(source.relative_to(run.ROOT))] = sha256(source.read_bytes()).hexdigest()
        meta['primary_sha256'] = sha256(args.primary.read_bytes()).hexdigest()
        meta['purpose'] = 'untimed relay byte counts'
        print(json.dumps(meta), flush=True)
        for r in range(2):
            for i, cell in enumerate(cells):
                for name in list(SERVERS)[::1 if (i+r)%2 == 0 else -1]:
                    signal.alarm(90)
                    row = measure(db, cpus, name, cell)
                    signal.alarm(0)
                    print(json.dumps(dict(round=r+1, **row)), flush=True)
        ensure(meta["postgres"] == db.settings(), "PostgreSQL changed")


if __name__ == "__main__":
    main()
