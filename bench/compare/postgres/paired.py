"""Alternate apps on a single PostgreSQL cluster. Run from the repository root."""
import argparse
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
import platform
import random
import re
import signal
import subprocess
import sys
import time

from database import HERE, QUERIES, free_port, postgres

sys.path.insert(0, str(HERE.parent))
import run

BUILD = run.ROOT / "build"
LOAD = BUILD / "pg-load"
RELEASE = HERE / "phoenix/_build/prod/rel/comparison"
SERVERS = {"eagle": [BUILD / "pg-eagle"], "phoenix": [RELEASE / "bin/comparison", "start"]}
RATIOS = {"read": 0, "bump": 10, "mixed80": 2, "mixed50": 5, "spread": 5}


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def server(db, name, pool, cpus):
    port = free_port()
    env = {**db.env(pool), "PORT": str(port), "BLOOD_PORT": str(port),
           "BLOOD_THREADS": str(len(cpus)), "ERL_FLAGS": f"+S {len(cpus)}:{len(cpus)}",
           "RELEASE_DISTRIBUTION": "none"}
    proc = run.launch(SERVERS[name], cpus, env, stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            ensure(proc.poll() is None, f"{name} exited before readiness")
            conn = http.client.HTTPConnection(run.HOST, port, timeout=5)
            try:
                conn.request("GET", "/health")
                res = conn.getresponse()
                ensure(res.status == 200 and res.read() == b"ok", "invalid health")
                if len(db.clients()) == pool:
                    break
            except ConnectionRefusedError:
                pass
            finally:
                conn.close()
            time.sleep(.02)
        else:
            raise TimeoutError(f"waiting for {name}, {pool} connections")
        actual = os.path.basename(os.readlink(f"/proc/{proc.pid}/exe"))
        ensure(actual == {"phoenix": "beam.smp", "eagle": "pg-eagle"}[name], actual)
        ensure(os.sched_getaffinity(proc.pid) == set(cpus), "server affinity mismatch")
        yield proc.pid, port
    finally:
        run.stop(proc)
        for _ in range(100):
            if not db.clients():
                break
            time.sleep(.01)
        ensure(not db.clients(), "database connections leaked across runs")
        # Reap any helpers that outlived the release. PostgreSQL is still running.
        while os.waitpid(-1, os.WNOHANG)[0] != 0:
            pass


def preflight(db, cpus):
    # Verify exact SQL from the server log, including the placeholder and literal
    # increment, which pg_stat_statements would otherwise normalize.
    db.sql("ALTER ROLE bench SET log_statement = 'all'")
    verified = {}
    for name in SERVERS:
        db.reset()
        start = db.log.stat().st_size
        with server(db, name, 1, cpus["server"]) as (_, port):
            conn = http.client.HTTPConnection(run.HOST, port, timeout=8)
            for i in (1, 2):
                for method, suffix, expected in [
                        ("GET", "", {"id": 42, "title": "Wind & Water <Vol 2>"}),
                        ("POST", "/bump", {"version": i})]:
                    conn.request(method, "/db/books/42" + suffix)
                    reply = conn.getresponse()
                    data = reply.read()
                    ensure(reply.status == 200 and json.loads(data) == expected,
                           (name, reply.status, data[:100]))
            conn.close()
        lines = db.log.read_bytes()[start:].decode().splitlines()
        observed = []
        for line in lines:
            match = re.search(r"execute (.*?): (.*books.*)", line)
            if match:
                observed.append(match.groups())
        ensure([q for _, q in observed] == list(QUERIES.values())*2, (name, observed))
        ensure(observed[:2] == observed[2:] and all(n != "<unnamed>" for n, _ in observed),
               f"expected named prepared statements, got {observed}")
        verified[name] = observed[:2]
        db.check_versions({42: 2})
    db.sql("ALTER ROLE bench RESET log_statement")
    return verified


def check_sql(row):
    case, clients = row["case"], row["clients"]
    n = clients * row["requests"]
    writes = n * RATIOS[case] // 10
    ensure(row["all"]["count"] == n and row["warm_count"] == row["warmup"]*clients,
           "wrong total operation count")
    for k, expected in (("read", n-writes), ("bump", writes)):
        stats = row["sql"].get(k, {})
        ensure(row.get(k, {}).get("count", 0) == stats.get("calls", 0)
               == stats.get("rows", 0) == expected, (case, k, stats, expected))


def sample(db, cpus, name, case, pool, clients, requests, warmup):
    db.reset()
    with server(db, name, pool, cpus["server"]) as (pid, port):
        row = dict(server=name, case=case, clients=clients, pool=pool, requests=requests,
                   warmup=warmup, base=run.memory(pid))
        load = run.launch([LOAD, "-addr", f"{run.HOST}:{port}", "-case", case,
                           "-clients", str(clients), "-warmup", str(warmup), "-requests", str(requests)],
                          cpus["driver"], {"GOMAXPROCS": str(len(cpus["driver"]))},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            run.expect(load, "ready")
            row["warm"] = run.memory(pid)
            pids = db.clients()
            ensure(len(pids) == pool, "pool size at warm-up")
            ensure(all(os.sched_getaffinity(p) == set(cpus["db"]) for p in pids), "DB affinity")
            db.sql("SELECT pg_stat_statements_reset()")
            before = run.contention(cpus)
            start_pg = sum(run.cpu_ns(p) for p in pids)
            start_server = run.cpu_ns(pid)
            start_driver = run.cpu_ns(load.pid)
            run.resume(load)
            run.expect(load, "done")
            row["server_cpu_ns"] = run.cpu_ns(pid) - start_server
            row["driver_cpu_ns"] = run.cpu_ns(load.pid) - start_driver
            row["pg_cpu_ns"] = sum(run.cpu_ns(p) for p in pids) - start_pg
            row.update({k: v - before[k] for k, v in run.contention(cpus).items()})
            row["end"] = run.memory(pid)
            run.resume(load)
            row.update(json.loads(load.stdout.readline()))
            ensure(load.wait(timeout=10) == 0, "driver failed")
            ensure(db.clients() == pids, "database sessions changed during measurement")
            row["backends"] = pids
            row["sql"] = db.stats()
            check_sql(row)
            per_client = (warmup+requests) * RATIOS[case] // 10
            versions = {1001+i: per_client for i in range(clients)} if case == "spread" else (
                {42: per_client*clients} if per_client else {})
            db.check_versions(versions)
            row["committed"] = sum(versions.values())
        finally:
            if load.poll() is None:
                run.stop(load)
        return row


def matrix():
    # Each tuple is (mode, pool, clients, measured requests/client, warm-up/client).
    yield ("read", 1, 1, 2000, 300)
    yield ("bump", 1, 1, 1000, 150)
    for case, requests in [("read", 240), ("bump", 80), ("mixed80", 160),
                           ("mixed50", 120), ("spread", 240)]:
        for pool in (1, 4, 8):
            yield (case, pool, 16, requests, 20)
    for case, requests in [("mixed80", 40), ("mixed50", 30), ("spread", 60)]:
        yield (case, 8, 64, requests, 10)


def metadata(cpus, cells, rounds, db, verified):
    files = [HERE / f for f in ("paired.py", "database.py", "schema.sql", "reset.sql",
                                 "eagle/postgres.patch", "eagle/build.sh", "load/main.go",
                                 "load/build.sh", "phoenix/mix.exs", "phoenix/mix.lock",
                                 "phoenix/build.sh")]
    for pattern in ("phoenix/lib/*.ex", "phoenix/config/*.exs", "../eagle/*.blood",
                    "../load/http.go", "../load/websocket.go", "../load/go.*", "../run.py"):
        files.extend(sorted(HERE.glob(pattern)))
    files.extend([LOAD, SERVERS["eagle"][0], run.ROOT/"package.lock", run.ROOT/"workspace.blood"])
    files.extend(sorted(RELEASE.glob("lib/comparison-*/ebin/*.beam")))
    return dict(started_utc=datetime.now(timezone.utc).isoformat(), postgres=db.settings(),
                prepared=verified, head=subprocess.check_output(["git", "rev-parse", "HEAD"],
                cwd=run.ROOT, text=True).strip(), cpus=cpus, rounds=rounds, matrix=cells,
                model=next(s.split(":")[1].strip() for s in open("/proc/cpuinfo") if s.startswith("model name")),
                kernel=platform.release(), cpu_max=(run.CGROUP/"cpu.max").read_text().strip(),
                hz=os.sysconf("SC_CLK_TCK"), memory_max=(run.CGROUP/"memory.max").read_text().strip(),
                sha256={os.path.relpath(p, run.ROOT): hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", required=True)
    parser.add_argument("--driver-cpus", required=True)
    parser.add_argument("--db-cpus", required=True)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--smoke", action="store_true", help="very short single round")
    args = parser.parse_args()
    cpus = {k: list(map(int, getattr(args, k+"_cpus").split(","))) for k in ("server", "driver", "db")}
    combined = sum(cpus.values(), [])
    available = os.sched_getaffinity(0)
    if len(set(combined)) != len(combined) or not set(combined) <= available or args.rounds < 1:
        parser.error("choose disjoint available CPU sets and positive rounds")
    os.sched_setaffinity(0, available - set(combined) or cpus["driver"])
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) != 0:
        raise OSError("cannot reap helper processes")
    signal.signal(signal.SIGALRM, run.timeout)
    cells = list(matrix())
    if args.smoke:
        args.rounds = 1
        cells = [(case, pool, n, 20, 10) for case, pool, n, _, _ in cells]
    with postgres(cpus["db"]) as db:
        verified = preflight(db, cpus)
        meta = metadata(cpus, cells, args.rounds, db, verified)
        print(json.dumps(meta), flush=True)
        for r in range(args.rounds):
            order = list(enumerate(cells))
            random.Random(816+r).shuffle(order)
            for index, cell in order:
                for name in list(SERVERS)[::1 if (r+index)%2 == 0 else -1]:
                    print(r+1, name, cell, file=sys.stderr, flush=True)
                    signal.alarm(90)
                    data = sample(db, cpus, name, *cell)
                    signal.alarm(0)
                    print(json.dumps(dict(round=r+1, **data)), flush=True)
        ensure(meta["postgres"] == db.settings(), "PostgreSQL restarted or settings changed")


if __name__ == "__main__":
    main()
