"""Follow-up. Route reads and writes for the same book through one limit."""
import argparse
import ctypes
import json
import os
import signal
import sys
import study
from study import ensure, pg, postgres, run

CELLS = [study.HOT, ("mixed80", 8, 64, 120, 20), study.SEPARATE,
         ("read", 8, 16, 480, 20), ("mixed80", 4, 16, 320, 20), ("spread", 8, 16, 480, 20)]
LABELS = ["eagle","cap4","book4"]
ROUNDS = 6


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default="2,4")
    parser.add_argument("--db", default="0,1")
    parser.add_argument("--driver", default="3")
    args = parser.parse_args()
    cpus = {k:list(map(int,v.split(","))) for k,v in vars(args).items()}
    assigned = sum(cpus.values(), [])
    ensure(len(assigned)==len(set(assigned)) and set(assigned)<=os.sched_getaffinity(0), "CPU sets")
    os.sched_setaffinity(0,cpus["driver"])
    ensure(ctypes.CDLL(None).prctl(36,1,0,0,0)==0, "cannot reap helpers")
    signal.signal(signal.SIGALRM, run.timeout)
    labels = LABELS
    with postgres(cpus["db"]) as db:
        prepared = pg.preflight(db,cpus)
        meta = pg.metadata(cpus,CELLS,ROUNDS,db,prepared)
        meta.update(mode="bookwide", labels=labels, cap=4)
        files = [study.HERE/name for name in ("study.py", "build.sh", "admission.blood", "bookwide.sh", "bookwide.py")]
        study.record(meta,files+[pg.BUILD/"pg-keyed",pg.BUILD/"bookwide/pg-keyed"])
        for r in range(meta["rounds"]):
            for name,cell in study.order(labels,CELLS,r):
                print(r+1,name,cell,file=sys.stderr,flush=True)
                signal.alarm(90)
                # The bookwide directory contains the same executable name
                # with a two-route classifier. Both use a limit of four.
                study.BUILD = pg.BUILD/"bookwide" if name=="book4" else pg.BUILD
                data = study.sample(db,cpus,"cap4" if name=="book4" else name,cell,False)
                data["server"] = name
                signal.alarm(0)
                print(json.dumps(dict(round=r+1,**data)),flush=True)
        ensure(meta["postgres"]==db.settings(), "PostgreSQL changed")


if __name__=="__main__":
    main()
