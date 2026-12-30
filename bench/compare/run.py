"""Paired loopback benchmarks on Linux. Run from the repository root."""
import argparse
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import random
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "bench/compare"
EAGLE = ROOT / "build/compareapp"
RELEASE = SUITE / "phoenix/_build/prod/rel/comparison"
LOAD = ROOT / "build/compare-load"
SERVERS = {"eagle": [EAGLE], "phoenix": [RELEASE / "bin/comparison", "start"]}
MATRIX = {
    "health": [1, 16], "lookup": [1, 4, 16, 64], "missing": [16],
    "html": [1, 16], "quote": [1, 16], "echo": [1, 16],
    "read": [1, 16], "bump": [1, 16], "wait": [1, 16, 64],
    "isolation": [33], "paced": [16], "heartbeat": [1, 16],
    "fanout": [1, 16, 64], "idle": [512],
}
CGROUP = Path("/sys/fs/cgroup")
HOST = "127.0.0.1"


def memory(pid):
    # smaps_rollup avoids the asynchronous counters in statm.
    proc = Path(f"/proc/{pid}")
    def get(file, key):
        return int(next(line.split()[1] for line in (proc / file).read_text().splitlines()
                        if line.startswith(key + ":")))
    return {"rss_kib": get("smaps_rollup", "Rss"), "hwm_kib": get("status", "VmHWM"),
            "threads": get("status", "Threads")}


def cpu_ns(pid):
    # Linux MAKE_PROCESS_CPUCLOCK(pid, CPUCLOCK_SCHED), all threads, user + kernel.
    return time.clock_gettime_ns((~pid << 3) | 2)


def contention(cpus):
    data = dict(line.split() for line in (CGROUP / "cpu.stat").read_text().splitlines())
    fields = {row[0]: int(row[8]) for row in map(str.split, Path("/proc/stat").read_text().splitlines())
              if row[0].startswith("cpu")}
    return {"throttled_us": int(data["throttled_usec"]),
            **{name + "_steal_ticks": sum(fields[f"cpu{i}"] for i in group)
               for name, group in cpus.items()}}


def launch(command, cpus, env, **kwargs):
    return subprocess.Popen(["taskset", "-c", ",".join(map(str, cpus)), *command],
                            env={**os.environ, **env}, cwd=ROOT, start_new_session=True, **kwargs)


def stop(proc):
    # Disposable, in-memory fixtures have no shutdown work being measured.
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=5)


def reap_helpers():
    # The Erlang launcher may leave short-lived DNS helpers to its parent.
    # Minimal containers don't necessarily run an init process to reap them.
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            if os.waitpid(-1, os.WNOHANG)[0] == 0:
                time.sleep(.01)
        except ChildProcessError:
            return
    raise RuntimeError("server helper still running")


@contextmanager
def server(name, cpus):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = {"PORT": str(port), "BLOOD_PORT": str(port), "BLOOD_THREADS": str(len(cpus)),
           "ERL_FLAGS": f"+S {len(cpus)}:{len(cpus)}", "RELEASE_DISTRIBUTION": "none"}
    start = time.monotonic_ns()
    proc = launch(SERVERS[name], cpus, env, stdout=subprocess.DEVNULL)
    try:
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"{name} exited before readiness: {proc.returncode}")
            conn = http.client.HTTPConnection(HOST, port, timeout=5)
            try:
                conn.request("GET", "/health")
                res = conn.getresponse()
                if res.status != 200 or res.read() != b"ok":
                    raise ValueError("failed health check")
                ready_ns = time.monotonic_ns() - start
                break
            except ConnectionRefusedError:
                if time.monotonic_ns() - start > 15_000_000_000:
                    raise TimeoutError(f"{name} not ready")
                time.sleep(.002)
            finally:
                conn.close()
        actual = os.path.basename(os.readlink(f"/proc/{proc.pid}/exe"))
        if actual != {"phoenix": "beam.smp", "eagle": EAGLE.name}[name]:
            raise ValueError(f"unexpected server PID: {actual}")
        if os.sched_getaffinity(proc.pid) != set(cpus):
            raise RuntimeError("server affinity mismatch")
        yield proc.pid, port, ready_ns
    finally:
        stop(proc)
        reap_helpers()


def expect(proc, message):
    if proc.stdout.readline().rstrip() != message:
        raise RuntimeError(f"driver failed before {message}")


def resume(proc):
    proc.stdin.write("go\n")
    proc.stdin.flush()


def run(name, case, clients, cpus, args):
    with server(name, cpus["server"]) as (pid, port, ready_ns):
        time.sleep(.1)
        row = dict(server=name, case=case, clients=clients, ready_ns=ready_ns, base=memory(pid))
        load = launch([LOAD, "-addr", f"{HOST}:{port}", "-case", case, "-clients", str(clients),
                       "-warmup", f"{args.warmup}ms", "-duration", f"{args.duration}ms"],
                      cpus["driver"], {"GOMAXPROCS": str(len(cpus["driver"]))},
                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            expect(load, "ready")
            if case == "idle":
                time.sleep(1)
            row["warm"] = memory(pid)
            before = contention(cpus)
            start_server = cpu_ns(pid)
            start_driver = cpu_ns(load.pid)
            resume(load)
            expect(load, "done")
            row["server_cpu_ns"] = cpu_ns(pid) - start_server
            row["driver_cpu_ns"] = cpu_ns(load.pid) - start_driver
            row.update({k: v - before[k] for k, v in contention(cpus).items()})
            row["end"] = memory(pid)
            resume(load)
            row.update(json.loads(load.stdout.readline()))
            if load.wait(timeout=5) != 0:
                raise RuntimeError("driver failed")
            if case == "idle":
                time.sleep(1)
                row["closed"] = memory(pid)
        finally:
            if load.poll() is None:
                stop(load)
        return row


def metadata(cpus, matrix, args):
    paths = [*sorted((SUITE / "eagle").glob("*.blood")),
             *sorted((SUITE / "phoenix/lib").glob("*.ex")),
             *sorted((SUITE / "phoenix/config").glob("*.exs")),
             *sorted((SUITE / "phoenix").glob("mix.*")),
             *sorted((SUITE / "load").glob("*.go")), SUITE / "load/go.mod", SUITE / "load/go.sum",
             ROOT / "workspace.blood", ROOT / "package.lock", Path(__file__).resolve(), LOAD, EAGLE,
             *sorted(RELEASE.glob("lib/comparison-*/ebin/*.beam"))]
    return dict(
        started_utc=datetime.now(timezone.utc).isoformat(),
        head=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        kernel=platform.release(), arch=platform.machine(),
        model=next(s.split(":")[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                   if s.startswith("model name")),
        cpu_max=(CGROUP / "cpu.max").read_text().strip(),
        memory_max=(CGROUP / "memory.max").read_text().strip(),
        hz=os.sysconf("SC_CLK_TCK"), cpus=cpus, matrix=matrix, rounds=args.rounds,
        warmup_ms=args.warmup, duration_ms=args.duration,
        sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})


def timeout(*_):
    raise TimeoutError("sample deadline exceeded")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", required=True, help="comma-separated CPU IDs")
    parser.add_argument("--driver-cpus", required=True, help="separate CPU IDs")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--warmup", type=int, default=350, help="milliseconds")
    parser.add_argument("--duration", type=int, default=1250, help="milliseconds")
    parser.add_argument("--cases", nargs="+", choices=MATRIX, default=list(MATRIX))
    parser.add_argument("--servers", nargs="+", choices=SERVERS, default=list(SERVERS))
    args = parser.parse_args()
    cpus = {"server": list(map(int, args.server_cpus.split(","))),
            "driver": list(map(int, args.driver_cpus.split(",")))}
    combined = cpus["server"] + cpus["driver"]
    if len(combined) != len(set(combined)) or not set(combined) <= os.sched_getaffinity(0):
        parser.error("CPU sets must be disjoint and available")
    spare = os.sched_getaffinity(0) - set(combined)
    if spare:
        os.sched_setaffinity(0, spare)
    if min(args.duration, args.warmup, args.rounds) < 1:
        parser.error("use positive durations and rounds")
    matrix = [(case, n) for case in args.cases for n in MATRIX[case]]
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        raise OSError("cannot reap helper processes")
    print(json.dumps(metadata(cpus, matrix, args)), flush=True)
    signal.signal(signal.SIGALRM, timeout)
    for r in range(args.rounds):
        order = list(enumerate(matrix))
        random.Random(417 + r).shuffle(order)
        for i, (case, n) in order:
            for name in args.servers[::1 if (i+r) % 2 == 0 else -1]:
                print(f"round {r+1} {case}/{n} {name}", file=sys.stderr, flush=True)
                signal.alarm(35 + (args.warmup + args.duration) // 1000)
                result = run(name, case, n, cpus, args)
                signal.alarm(0)
                print(json.dumps(dict(round=r+1, **result)), flush=True)


if __name__ == "__main__":
    main()
