"""Compare release listeners and the build costs of static encodings on Linux."""

import argparse
from http.client import HTTPConnection
import json
import math
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.dont_write_bytecode = True
from encodings_check import decompress
from listener import SITE, server


def worker_time(pid):
    readings = {}
    for path in Path(f"/proc/{pid}/task").glob("*/schedstat"):
        try:
            readings[path.parent.name] = int(path.read_text().split()[0])
        except FileNotFoundError:
            pass
    assert readings
    return readings


def build(eagle, root, options):
    started = perf_counter_ns()
    child = subprocess.Popen([eagle, "digest", root, *options], stdout=subprocess.DEVNULL)
    _, status, usage = os.wait4(child.pid, 0)
    elapsed = perf_counter_ns() - started
    child.returncode = os.waitstatus_to_exitcode(status)
    assert child.returncode == 0
    return {
        "wall_ms": elapsed / 1e6, "cpu_ms": (usage.ru_utime + usage.ru_stime) * 1000,
        "peak_kib": usage.ru_maxrss,
    }


def traffic(port, pid, url, expected, accept, coding, count):
    conn = HTTPConnection("127.0.0.1", port, timeout=8)

    def fetch():
        conn.request("GET", url, headers={"Accept-Encoding": accept})
        response = conn.getresponse()
        payload = response.read()
        assert response.status == 200 and response.headers.get("Content-Encoding") == coding
        return payload

    try:
        encoded = fetch()
        assert (decompress(coding, encoded) if coding else encoded) == expected
        for _ in range(12):
            assert fetch() == encoded
        samples = []
        before = worker_time(pid)
        for _ in range(count):
            start = perf_counter_ns()
            body = fetch()
            samples.append(perf_counter_ns() - start)
            assert body == encoded
        after = worker_time(pid)
        assert after.keys() == before.keys(), (before.keys(), after.keys())
        cpu = sum(after[k] - before[k] for k in after)
        return {
            "count": count, "bytes": len(encoded), "cpu_us": cpu / count / 1000,
            "median_us": statistics.median(samples) / 1000,
            "p95_us": sorted(samples)[math.ceil(count * 0.95) - 1] / 1000,
        }
    finally:
        conn.close()


def measure(cli, binary, label, flags, rep, count, rows):
    with TemporaryDirectory() as folder:
        root = Path(folder) / "site"
        shutil.copytree(SITE, root)
        source = root / "table.css"
        source.write_text("".join(
            f".cell-{i}{{border:0;padding:{i % 237}px;background:url(mark.svg)}}\n"
            for i in range(rows)
        ))
        recorded = {
            "label": label, "repeat": rep, "flags": flags, "rows": rows,
            "cold": build(cli, root, flags), "repeat_build": build(cli, root, flags),
        }
        manifest = json.loads((root / "cache_manifest.json").read_text())
        name = manifest["latest"]["table.css"]
        expected = (root / name).read_bytes()
        recorded["decoded_bytes"] = len(expected)
        recorded["stored_bytes"] = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        cases = [("identity", None)]
        if label in ("before", "default", "all"):
            cases.append(("gzip", "gzip"))
        if label == "all":
            cases.extend([("br,gzip,zstd", "zstd"), ("deflate", "deflate")])
        if label in ("zstd", "deflate"):
            cases = [(label, label)]
        if rep % 2:
            cases.reverse()
        recorded["requests"] = {}
        with server(binary, root, with_pid=True) as (port, pid):
            for offer, coding in cases:
                recorded["requests"][coding or "identity"] = traffic(
                    port, pid, "/" + name, expected, offer, coding, count,
                )
        return recorded


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for part in ("old_eagle", "old_streaming", "eagle", "streaming"):
        parser.add_argument(part, type=Path)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--rows", type=int, default=2048)
    args = parser.parse_args()
    assert args.repeats > 0 and args.count > 0 and args.rows > 0
    cases = [("before", []), ("default", []), ("zstd", ["--zstd", "--no-gzip"]),
             ("deflate", ["--deflate", "--no-gzip"]), ("all", ["--zstd", "--deflate"])]
    print(json.dumps({"platform": platform.platform(), "cpu": sorted(os.sched_getaffinity(0)),
                      "threads": os.environ.get("BLOOD_THREADS"), "lockdep": os.environ.get("BLOOD_RT_LOCKDEP")}))
    for rep in range(args.repeats):
        pivot = rep % len(cases)
        sequence = cases[pivot:] + cases[:pivot]
        if rep // len(cases) % 2:
            sequence.reverse()
        for label, flags in sequence:
            cli, binary = ((args.old_eagle, args.old_streaming) if label == "before"
                           else (args.eagle, args.streaming))
            print(json.dumps(measure(cli, binary, label, flags, rep, args.count, args.rows)), flush=True)
