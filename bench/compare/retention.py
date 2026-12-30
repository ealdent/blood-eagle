"""Trace process RSS during a longer 16-connection echo, outside the timing suite."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import time

import run


def trace(name, cpus, args):
    with run.server(name, cpus["server"]) as (pid, port, ready_ns):
        time.sleep(.1)
        result = dict(server=name, ready_ns=ready_ns, base=run.memory(pid), samples=[])
        load = run.launch(
            [run.LOAD, "-addr", f"{run.HOST}:{port}", "-case", "echo", "-clients", "16",
             "-warmup", f"{args.warmup}ms", "-duration", f"{args.duration}ms"],
            cpus["driver"], {"GOMAXPROCS": str(len(cpus["driver"]))},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            run.expect(load, "ready")
            result["warm"] = run.memory(pid)
            start = time.monotonic()
            run.resume(load)
            while not select.select([load.stdout], [], [], 1)[0]:
                result["samples"].append(dict(seconds=round(time.monotonic() - start, 3),
                                              **run.memory(pid)))
            run.expect(load, "done")
            result["end"] = run.memory(pid)
            run.resume(load)
            result.update(json.loads(load.stdout.readline()))
            if load.wait(timeout=5) != 0:
                raise RuntimeError("driver failed")
            time.sleep(1)
            result["closed"] = run.memory(pid)
        finally:
            if load.poll() is None:
                run.stop(load)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", required=True)
    parser.add_argument("--driver-cpus", required=True)
    args = parser.parse_args()
    args.rounds, args.warmup, args.duration = 2, 350, 20_000
    cpus = {"server": list(map(int, args.server_cpus.split(","))),
            "driver": list(map(int, args.driver_cpus.split(",")))}
    combined = cpus["server"] + cpus["driver"]
    available = os.sched_getaffinity(0)
    if len(combined) != len(set(combined)) or not set(combined) <= available:
        parser.error("CPU sets must be disjoint and available")
    if available - set(combined):
        os.sched_setaffinity(0, available - set(combined))
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) != 0:
        raise OSError("cannot reap helper processes")
    signal.signal(signal.SIGALRM, run.timeout)
    meta = run.metadata(cpus, [("echo", 16)], args)
    meta["sha256"]["bench/compare/retention.py"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    print(json.dumps(meta), flush=True)
    for r in range(args.rounds):
        for name in list(run.SERVERS)[::1 if r == 0 else -1]:
            signal.alarm(60)
            row = trace(name, cpus, args)
            signal.alarm(0)
            print(json.dumps(dict(round=r+1, **row)), flush=True)
