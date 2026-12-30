"""Profile and compare admission policies on the catalog app. See README.md."""
import argparse
from collections import Counter
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import signal
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import paired as pg
from paired import BUILD, RATIOS, ensure, run
from database import free_port, postgres

PHX = BUILD / "pg-phoenix-profile/_build/prod/rel/comparison"
HOT = ("mixed50", 8, 64, 120, 20)
SEPARATE = ("spread", 8, 64, 120, 20)
WRITES = ("bump", 8, 16, 160, 20)


def command(label, profile):
    if label == "phoenix":
        return [PHX / "bin/comparison", "start"] if profile else pg.SERVERS["phoenix"]
    if label == "eagle":
        return [BUILD / ("pg-eagle-profile" if profile else "pg-eagle")]
    return [BUILD / ("pg-profile-keyed" if profile else "pg-keyed")]


def get(port, path):
    c = http.client.HTTPConnection(run.HOST, port, timeout=15)
    try:
        c.request("GET", path)
        r = c.getresponse()
        ensure(r.status == 200 and r.read() == b"ok", path)
    finally:
        c.close()


@contextmanager
def application(db, cpus, label, pool, profile, path):
    port = free_port()
    cap = int(label[3:]) if label.startswith("cap") else 0
    env = dict(**db.env(pool), PORT=str(port), BLOOD_PORT=str(port), PROFILE_PATH=str(path),
               WRITERS_PER_BOOK=str(cap), BLOOD_THREADS=str(len(cpus)),
               ERL_FLAGS=f"+S {len(cpus)}:{len(cpus)}", RELEASE_DISTRIBUTION="none")
    cmd = command(label, profile)
    log = path.open("wb") if profile and label != "phoenix" else None
    proc = run.launch(cmd, cpus, env, stdout=subprocess.DEVNULL, stderr=log)
    try:
        limit = time.monotonic()+20
        while time.monotonic() < limit:
            ensure(proc.poll() is None, f"{label} failed on startup")
            try:
                get(port, "/health")
                if len(db.clients()) == pool:
                    break
            except ConnectionRefusedError:
                pass
            time.sleep(.02)
        else:
            raise TimeoutError(label)
        expected = "beam.smp" if label == "phoenix" else cmd[0].name
        ensure(Path(f"/proc/{proc.pid}/exe").resolve().name == expected, "wrong executable")
        ensure(os.sched_getaffinity(proc.pid) == set(cpus), "app CPU set")
        yield proc.pid, port
    finally:
        run.stop(proc)
        if log:
            log.close()
        for _ in range(100):
            if not db.clients():
                break
            time.sleep(.01)
        ensure(not db.clients(), "leftover sessions")
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass


@contextmanager
def observe(db, directory, pool, enabled):
    counts = Counter()
    if not enabled:
        yield counts
        return
    # One local psql session outside the app pool. Sample all app backends.
    path = directory / "activity"
    with path.open("w") as output:
        watcher = subprocess.Popen([db.bin / "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                                    "-h", str(db.root), "-p", str(db.port), "-U", "admin",
                                    "-d", "bench"], stdin=subprocess.PIPE, stdout=output, text=True)
        try:
            watcher.stdin.write("""SELECT '@' || string_agg(CASE
                WHEN state='idle' THEN 'idle'
                WHEN wait_event_type IS NULL THEN 'running'
                ELSE wait_event_type || '/' || wait_event END, ',')
                FROM pg_stat_activity WHERE usename='bench'
                \\watch 0.004
""")
            watcher.stdin.flush()
            yield counts
        finally:
            watcher.terminate()
            watcher.wait(timeout=5)
            watcher.stdin.close()
    for line in path.read_text().splitlines():
        if line.startswith("@"):
            slots = line[1:].split(",")
            ensure(len(slots) == pool, "incomplete activity snapshot")
            counts.update(slots)
    ensure(counts, "missing wait samples")


def stages(path, row):
    groups = {"read": [], "bump": []}
    for line in path.read_text().splitlines():
        op, total, wait, service, extra = line.split(",")
        total, wait, service, extra = map(int, (total, wait, service, extra))
        ensure(0 <= wait+service <= total+2 and max(total,extra) < 90_000_000, "invalid stage timing")
        groups[op].append((total, wait, service, total-wait-service, extra))
    result = {}
    for op, events in groups.items():
        ensure(len(events) == row.get(op, {}).get("count", 0), f"wrong profile count {op}: {len(events)}")
        if not events:
            continue
        result[op] = {}
        keys = ("total", "queue", "service", "other", "decode" if row["server"]=="phoenix" else "worker")
        for k, values in zip(keys, zip(*events)):
            values = sorted(values)
            result[op][k] = {"mean_us": round(mean(values), 3), **{
                f"p{p}_us": values[(p*len(values)+99)//100-1] for p in (50,95,99)}}
    return result


def sample(db, cpus, label, cell, profile):
    case, pool, clients, requests, warmup = cell
    db.reset()
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"trace.csv"
        with application(db, cpus["server"], label, pool, profile, path) as (pid,port):
            row = dict(server=label, case=case, pool=pool, clients=clients, requests=requests,
                       warmup=warmup, base=run.memory(pid))
            load = run.launch([pg.LOAD, "-addr", f"{run.HOST}:{port}", "-case", case,
                               "-clients", str(clients), "-requests", str(requests), "-warmup", str(warmup)],
                              cpus["driver"], {"GOMAXPROCS":str(len(cpus["driver"]))},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                run.expect(load, "ready")
                if profile:
                    if label == "phoenix":
                        get(port, "/profile")
                    ensure(len(path.read_text().splitlines()) == clients*warmup, "bad warm-up trace")
                    offset = 0 if label == "phoenix" else path.stat().st_size
                row["warm"] = run.memory(pid)
                sessions = db.clients()
                ensure(len(sessions)==pool and all(os.sched_getaffinity(p)==set(cpus["db"])
                                                  for p in sessions), "session count or affinity")
                db.sql("SELECT pg_stat_statements_reset()")
                with observe(db, Path(tmp), pool, profile) as counts:
                    before = run.contention(cpus)
                    app, driver = run.cpu_ns(pid), run.cpu_ns(load.pid)
                    backends = sum(run.cpu_ns(p) for p in sessions)
                    run.resume(load)
                    run.expect(load, "done")
                    row.update(server_cpu_ns=run.cpu_ns(pid)-app, driver_cpu_ns=run.cpu_ns(load.pid)-driver,
                               pg_cpu_ns=sum(run.cpu_ns(p) for p in sessions)-backends)
                    row.update({k:v-before[k] for k,v in run.contention(cpus).items()})
                    row["end"] = run.memory(pid)
                run.resume(load)
                row.update(json.loads(load.stdout.readline()))
                ensure(load.wait(timeout=10)==0 and db.clients()==sessions, "load or session change")
                row.update(backends=sessions, sql=db.stats())
                pg.check_sql(row)
                updates = (warmup+requests)*RATIOS[case]//10
                versions = {1001+i:updates for i in range(clients)} if case=="spread" else (
                    {42:updates*clients} if updates else {})
                db.check_versions(versions)
                row["committed"] = sum(versions.values())
                if profile:
                    if label=="phoenix":
                        get(port,"/profile")
                    measured = Path(tmp)/"measured"
                    measured.write_bytes(path.read_bytes()[offset:])
                    row.update(stages=stages(measured,row), activity=dict(counts))
                return row
            finally:
                if load.poll() is None:
                    run.stop(load)


def design(mode, cap):
    chosen = f"cap{cap}"
    if mode == "pilot":
        return ["eagle","cap1","cap2","cap4"], [HOT,WRITES], 4
    if mode == "profile":
        return ["eagle","phoenix",chosen], [HOT,SEPARATE,WRITES], 3
    if mode == "focus":
        return ["eagle","phoenix",chosen], [HOT,SEPARATE,WRITES], 6
    if mode == "matrix":
        return ["eagle",chosen], list(pg.matrix()), 4
    if mode == "web":
        return ["eagle",chosen], [(k,n) for k,ns in run.MATRIX.items() for n in ns], 4
    raise ValueError(mode)


def order(labels, cells, r):
    # Alternate first position for pairs. Latin square for 3/4 variants,
    # reversed on every second block to balance immediate predecessors.
    indices = list(range(len(cells)))
    random.Random(7301+r).shuffle(indices)
    for i in indices:
        j = (i+r) % len(labels)
        group = labels[j:] + labels[:j]
        if len(labels)>2 and r//len(labels)%2:
            group.reverse()
        for name in group:
            yield name,cells[i]


def web(cpus, label, cell, args):
    # run.run checks /proc/exe against run.EAGLE, so configure both together.
    run.EAGLE = BUILD/("compareapp" if label=="eagle" else "sqlite-keyed")
    run.SERVERS["eagle"] = [run.EAGLE]
    os.environ["WRITERS_PER_BOOK"] = "0" if label=="eagle" else label[3:]
    row = run.run("eagle", *cell, cpus, args)
    row["server"] = label
    return row


def record(meta, files):
    for f in files:
        meta["sha256"][str(f.relative_to(run.ROOT))] = hashlib.sha256(f.read_bytes()).hexdigest()
    print(json.dumps(meta), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["pilot","profile","focus","matrix","web"])
    parser.add_argument("--cap", type=int, default=2)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--warmup", type=int, default=200, help="web warm-up ms")
    parser.add_argument("--duration", type=int, default=750, help="web measurement ms")
    parser.add_argument("--server", default="2,4")
    parser.add_argument("--db", default="0,1")
    parser.add_argument("--driver", default="3")
    args = parser.parse_args()
    ensure(0 < args.cap <= 32, "invalid cap")
    labels,cells,rounds = design(args.mode,args.cap)
    args.rounds = args.rounds or rounds
    cpus = {k:list(map(int,getattr(args,k).split(","))) for k in ("server","driver","db")}
    assigned = sum(cpus.values(), [])
    available = os.sched_getaffinity(0)
    ensure(len(set(assigned))==len(assigned) and set(assigned)<=available, "check CPU sets")
    ensure(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)==0, "cannot reap helpers")
    signal.signal(signal.SIGALRM, run.timeout)
    inputs = [HERE/name for name in ("study.py","admission.blood","build.sh")]
    info = dict(mode=args.mode, labels=labels, cap=args.cap)
    if args.mode=="web":
        del cpus["db"]
        os.sched_setaffinity(0,available-set(cpus["server"]+cpus["driver"]) or cpus["driver"])
        meta = run.metadata(cpus,cells,args)
        meta.update(info)
        record(meta, inputs+[BUILD/"sqlite-keyed"])
        for r in range(args.rounds):
            for name,cell in order(labels,cells,r):
                print(r+1, name, cell, file=sys.stderr, flush=True)
                signal.alarm(60)
                row = web(cpus,name,cell,args)
                signal.alarm(0)
                print(json.dumps(dict(round=r+1,**row)),flush=True)
        return
    os.sched_setaffinity(0,available-set(assigned) or cpus["driver"])
    profile = args.mode=="profile"
    if profile:
        inputs.extend([HERE/name for name in ("eagle/profile.patch","eagle/build.sh","phoenix/build.sh",
                                               "phoenix/instrument.patch","phoenix/profile.ex")])
        inputs.extend(sorted(PHX.glob("lib/comparison-*/ebin/*.beam")))
    inputs.extend(command(name,profile)[0] for name in labels if name!="phoenix")
    with postgres(cpus["db"]) as db:
        verified = pg.preflight(db, cpus)
        meta = pg.metadata(cpus,cells,args.rounds,db,verified)
        meta.update(info)
        record(meta, inputs)
        for r in range(args.rounds):
            for name,cell in order(labels,cells,r):
                print(r+1, name, cell, file=sys.stderr, flush=True)
                signal.alarm(90)
                row = sample(db,cpus,name,cell,profile)
                signal.alarm(0)
                print(json.dumps(dict(round=r+1,**row)),flush=True)
        ensure(meta["postgres"]==db.settings(), "PostgreSQL changed")


if __name__=="__main__":
    main()
