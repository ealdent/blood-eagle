"""Compare staged multipart files using fresh Linux server processes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import math
from pathlib import Path
import statistics
import sys
from threading import Event
from time import perf_counter_ns, sleep

sys.dont_write_bytecode = True
from listener import AUTH, END, FORM_TYPE, HOST, START, Wire, running, until


def memory(pid):
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    return {key: int(line.split()[1]) for line in status for key in ("VmRSS", "VmHWM")
            if line.startswith(key + ":")}


def cpu(pid):
    result = {}
    for path in Path(f"/proc/{pid}/task").glob("*/schedstat"):
        try:
            result[path.parent.name] = int(path.read_text().split()[0])
        except FileNotFoundError:
            pass
    return result


def timing(ns):
    return {
        "count": len(ns),
        "median_us": statistics.median(ns) / 1000,
        "p95_us": sorted(ns)[math.ceil(.95 * len(ns)) - 1] / 1000,
        "max_us": max(ns) / 1000,
        "elapsed_ns": ns,
    }


def ping(port, ready, stop):
    conn = HTTPConnection(HOST, port, timeout=5)
    timings = []
    try:
        while True:
            start = perf_counter_ns()
            conn.request("GET", "/health")
            reply = conn.getresponse()
            assert reply.read() == b"ok" and reply.status == 200
            assert reply.getheader("X-Cleanup-Errors") == "0"
            timings.append(perf_counter_ns() - start)
            ready.set()
            if stop.wait(.001):
                return timing(timings)
    finally:
        conn.close()


def transfer(binary, mode, read, size, samples, chunked):
    path = "/buffered/inbox" if mode == "buffered" else "/forms/inbox"
    with running(binary, compare=True, read=read, timeout=30000) as (port, proc, root):
        raw = START + b"A" * size + END
        headers = {"Authorization": AUTH, "Content-Type": FORM_TYPE}
        expected = f"inbox/Draft/2/{size}".encode()
        blocks = [memoryview(raw)[n:n+65536] for n in range(0, len(raw), 65536)]
        conn = HTTPConnection(HOST, port, timeout=30)

        def upload():
            start = perf_counter_ns()
            conn.request("POST", path, blocks if chunked else raw, headers, encode_chunked=chunked)
            res = conn.getresponse()
            data = res.read()
            assert res.status == 201 and data == expected, (res.status, data)
            return perf_counter_ns() - start

        try:
            initial = memory(proc.pid)
            upload()
            ready, stop = Event(), Event()
            with ThreadPoolExecutor(max_workers=1) as executor:
                health = executor.submit(ping, port, ready, stop)
                try:
                    assert ready.wait(5)
                    before = cpu(proc.pid)
                    times = [upload() for _ in range(samples)]
                    after = cpu(proc.pid)
                finally:
                    stop.set()
                pings = health.result()
            assert not list(root.iterdir())
            cpu_ns = sum(max(0, v - before.get(k, 0)) for k, v in after.items())
            return {
                "mode": mode, "read": read, "file_bytes": size, "chunked": chunked,
                "samples": samples, "baseline_kib": initial, "end_kib": memory(proc.pid),
                "mib_per_second": (size * samples / 1048576) / (sum(times) / 1e9),
                "server_cpu_us_per_upload": cpu_ns / (1000 * samples),
                "upload": timing(times), "health": pings,
            }
        finally:
            conn.close()


def partial(binary, mode, read, size):
    path = "/buffered/inbox" if mode == "buffered" else "/forms/inbox"
    with running(binary, compare=True, read=read, timeout=30000) as (port, proc, root):
        def disk():
            return sum(f.stat().st_size for f in root.iterdir())

        with Wire(port) as wire:
            initial = memory(proc.pid)
            wire.head(len(START) + size + len(END), path=path)
            wire.read(100)
            wire.sock.sendall(START)
            block = b"s" * 65536
            for offset in range(0, size, len(block)):
                wire.sock.sendall(block[:size - offset])
            if mode == "streamed":
                until(lambda: disk() == size, seconds=20)
            sleep(.1)
            staged = disk()
            assert staged == (0 if mode == "buffered" else size)
            held = memory(proc.pid)
            wire.sock.sendall(END)
            assert wire.read(201)[0] == f"inbox/Draft/2/{size}".encode()
        assert not list(root.iterdir())
        return {"mode": mode, "read": read, "file_bytes": size, "written_before_boundary": staged,
                "baseline_kib": initial, "held_kib": held, "end_kib": memory(proc.pid),
                "rss_increase_kib": held["VmRSS"] - initial["VmRSS"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--small", type=int, default=250, help="64 KiB files per process")
    parser.add_argument("--large", type=int, default=16, help="8 MiB files per process")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if min(args.small, args.large) < 1:
        parser.error("positive counts required")
    exe = args.binary.resolve()
    cases = [("buffered", 4088), ("streamed", 4088), ("streamed", 16384), ("streamed", 65536)]
    if args.reverse:
        cases.reverse()
    results = []
    for mode, read in cases:
        print(f"{mode} {read}", file=sys.stderr)
        results.append(partial(exe, mode, read, 16 * 1048576))
        for size, samples in ((65536, args.small), (8 * 1048576, args.large)):
            for chunked in (False, True):
                results.append(transfer(exe, mode, read, size, samples, chunked))
    print(json.dumps(results))
