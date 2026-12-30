"""Longer repeats of the largest screen losses, plus JSON and paced controls."""
import argparse
import ctypes
import json
import os
import signal
import sys

import study
from study import ensure, run

CELLS = [("read", 1), ("bump", 1), ("bump", 16), ("quote", 1), ("lookup", 16), ("paced", 16)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server",default="2,4")
    parser.add_argument("--driver",default="0,1")
    args = parser.parse_args()
    cpus = {k:list(map(int,v.split(","))) for k,v in vars(args).items()}
    assigned = sum(cpus.values(),[])
    available = os.sched_getaffinity(0)
    ensure(len(assigned)==len(set(assigned)) and set(assigned)<=available,"CPU sets")
    os.sched_setaffinity(0,available-set(assigned) or cpus["driver"])
    ensure(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,"cannot reap helpers")
    signal.signal(signal.SIGALRM,run.timeout)
    args.warmup,args.duration,args.rounds=350,1250,6
    labels=["eagle","cap4"]
    meta=run.metadata(cpus,CELLS,args)
    meta.update(mode="webcheck",labels=labels,cap=4)
    files=[study.HERE/f for f in ("study.py","webcheck.py","admission.blood","build.sh")]
    study.record(meta,files+[study.BUILD/"sqlite-keyed"])
    for r in range(args.rounds):
        for label,cell in study.order(labels,CELLS,r):
            print(r+1,label,cell,file=sys.stderr,flush=True)
            signal.alarm(60)
            result=study.web(cpus,label,cell,args)
            signal.alarm(0)
            print(json.dumps(dict(round=r+1,**result)),flush=True)


if __name__=="__main__":
    main()
