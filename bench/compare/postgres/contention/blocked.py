"""Hold one row and verify the effect of write admission on two unrelated requests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
import time

from study import application, command, ensure, postgres, run


def request(port, book, write=False):
    conn = http.client.HTTPConnection(run.HOST, port, timeout=14)
    try:
        conn.request("POST" if write else "GET", f"/db/books/{book}" + ("/bump" if write else ""))
        reply = conn.getresponse()
        data = json.loads(reply.read())
        ensure(reply.status==200, (reply.status,data))
        return data
    finally:
        conn.close()


def blocked(db):
    return int(db.sql("""SELECT count(*) FROM pg_stat_activity WHERE usename='bench'
                         AND state='active' AND wait_event_type='Lock'
                         AND query LIKE 'UPDATE books SET version%'"""))


def check(db, server, cpus):
    db.reset()
    with TemporaryDirectory() as tmp, application(db,cpus,server,8,False,Path(tmp)/"unused") as (_,port):
        ensure(request(port,42)=={"id":42,"title":"Wind & Water <Vol 2>"}, "incorrect initial read")
        with ThreadPoolExecutor(max_workers=18) as clients:
            with subprocess.Popen([db.bin/"psql", "-XqAt", "-v","ON_ERROR_STOP=1", "-h", str(db.root),
                                   "-p",str(db.port),"-U","admin","-d","bench"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as lock:
                lock.stdin.write("BEGIN; SELECT id FROM books WHERE id=42 FOR UPDATE;\n")
                lock.stdin.flush()
                ensure(lock.stdout.readline().strip()=="42", "no row lock")
                try:
                    writes = [clients.submit(request,port,42,True) for _ in range(16)]
                    expected = 4 if server=="cap4" else 8
                    deadline = time.monotonic()+5
                    while time.monotonic()<deadline and blocked(db)<expected:
                        time.sleep(.02)
                    time.sleep(.15)
                    n = blocked(db)
                    ensure(n==expected, (server, n, expected))
                    read = clients.submit(request,port,42)
                    other = clients.submit(request,port,1001,True)
                    # Same held interval even when both probes finish immediately.
                    time.sleep(1)
                    completed = [read.done(), other.done()]
                    ensure(not any(w.done() for w in writes), "shared-row write escaped the lock")
                    ensure(blocked(db)==expected, "unexpected waiting connections")
                finally:
                    lock.stdin.write("ROLLBACK;\n\\q\n")
                    lock.stdin.flush()
                    ensure(lock.wait(timeout=5)==0,"cannot release row")
            ensure(read.result()=={"id":42,"title":"Wind & Water <Vol 2>"}, "bad read")
            ensure(other.result()=={"version":1}, "other update failed")
            ensure(sorted(w.result()["version"] for w in writes)==list(range(1,17)), "version gap")
            db.check_versions({42:16,1001:1})
            ensure(completed==[server=="cap4"]*2, (server, completed))
            return dict(server=server, blocked=n, read_before_release=completed[0],
                        other_write_before_release=completed[1], versions={"42":16,"1001":1})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="2,4")
    parser.add_argument("--db", default="0,1")
    parser.add_argument("--driver", default="3")
    args=parser.parse_args()
    cpus={k:list(map(int,v.split(","))) for k,v in vars(args).items()}
    ensure(ctypes.CDLL(None).prctl(36,1,0,0,0)==0, "cannot reap children")
    os.sched_setaffinity(0,cpus["driver"])
    signal.signal(signal.SIGALRM,run.timeout)
    labels=["eagle","phoenix","cap4"]
    with postgres(cpus["db"]) as db:
        settings=db.settings()
        data=[]
        for r in range(2):
            for name in labels[::1 if r==0 else -1]:
                signal.alarm(45)
                data.append(dict(round=r+1,**check(db,name,cpus["server"])))
                signal.alarm(0)
        ensure(db.settings()==settings,"cluster changed")
        files=[Path(__file__).resolve(),*[command(k,False)[0] for k in labels]]
        print(json.dumps(dict(postgres=settings, cpus=cpus, samples=data, sha256={
            str(p.relative_to(run.ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}),indent=2))


if __name__=="__main__":
    main()
