"""Compare a buffered asset and a worker-opened file stream on Linux."""

import argparse
from contextlib import ExitStack
from http.client import HTTPResponse
import json
import math
import os
from pathlib import Path
import platform
import shutil
import socket
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, sleep

sys.dont_write_bytecode = True
from listener import SITE, invoke, request, server


def memory(pid):
    result = {}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        key, _, value = line.partition(":")
        if key in ("VmRSS", "VmHWM"):
            assert value.endswith(" kB")
            result[key] = int(value.split()[0])
    return result


def describe(ns):
    return {
        "median_us": statistics.median(ns) / 1000,
        "p95_us": sorted(ns)[math.ceil(len(ns) * 0.95) - 1] / 1000,
        "samples_ns": ns,
    }


def stall(stack, port, path):
    stream = stack.enter_context(socket.socket())
    stream.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    stream.settimeout(10)
    stream.connect(("127.0.0.1", port))
    stream.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
    response = stack.enter_context(HTTPResponse(stream))
    response.begin()
    assert response.status == 200 and response.read(1) == b"\x00"


def measure(binary, root, size, mode, samples, paused):
    # Both routes use the same file and a new connection per request.
    path = "/archive.bin" if mode == "buffer" else "/archive"
    data = bytes(range(256)) * (size // 256)
    assert len(data) == size
    (root / "archive.bin").write_bytes(data)
    with server(binary, root, with_pid=True) as (port, pid), ExitStack() as stalled:
        before = memory(pid)
        timings = []
        if paused:
            for _ in range(2):
                stall(stalled, port, path)
            sleep(.08)
            during = memory(pid)
            for _ in range(samples):
                start = perf_counter_ns()
                status, _, body = request(port, "/download")
                timings.append(perf_counter_ns() - start)
                assert status == 200 and b"<svg" in body
            if mode == "stream":
                assert request(port, path, {"Range": "bytes=0-7"})[0] == 503
        else:
            for index in range(samples + 2):
                start = perf_counter_ns()
                status, headers, body = request(port, path, timeout=15)
                end = perf_counter_ns()
                assert status == 200 and body == data
                assert (headers["Transfer-Encoding"] == "chunked") == (mode == "stream")
                if index >= 2:
                    timings.append(end - start)
            during = memory(pid)
        return {
            "mode": mode, "bytes": size, "stalled_readers": 2 if paused else 0,
            "timed_path": "/download" if paused else path,
            "initial_rss_kib": before["VmRSS"], "final_rss_kib": during["VmRSS"],
            "peak_kib": during["VmHWM"], "peak_growth_kib": during["VmHWM"] - before["VmHWM"],
            **describe(timings),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--samples", type=int, default=15)
    args = parser.parse_args()
    assert args.rounds > 0 and args.samples > 0
    rows = []
    with TemporaryDirectory() as folder:
        root = Path(folder) / "files"
        shutil.copytree(SITE, root)
        invoke(args.binary, root, "digest")
        for round_index in range(args.rounds):
            modes = ["buffer", "stream"]
            if round_index % 2:
                modes.reverse()
            for count, paused in [(65536, False), (8388608, False), (8388608, True)]:
                for mode in modes:
                    row = measure(args.binary, root, count, mode, args.samples, paused)
                    rows.append({"round": round_index + 1, **row})
    print(json.dumps({"system": platform.system(), "machine": platform.machine(),
                      "blood_threads": os.environ.get("BLOOD_THREADS", "default"),
                      "samples": args.samples, "runs": rows}, indent=2))


if __name__ == "__main__":
    main()
