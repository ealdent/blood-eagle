"""Compare fresh local catalog processes using persistent HTTP/1.1 clients."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
from math import ceil
import os
from pathlib import Path
import platform
import socket
import subprocess
from threading import Barrier
from time import perf_counter_ns, sleep

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
JSON_CASES = (
    ("/api/books/42", 200, b'"id":42'),
    ("/api/books/99", 404, b'"book_not_found"'),
    ("/api/books/abc", 400, b'"invalid_id"'),
)
SCENARIOS = {
    "mixed": JSON_CASES,
    "slow": JSON_CASES[:2],
    "isolation": (JSON_CASES[0], JSON_CASES[2]),
    "jobs": JSON_CASES,
    "html": (("/books/42", 200, b"The Wind"),),
    "pulse": (("/books/42/edition?edition=hardcover", 200, b"Hardcover"),),
}


def run(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


@contextmanager
def server(binary, mode, delay_ms, *, delay_id=None, inline_json=False, html_workers=0,
           workers=None, threads=None, listeners=1, book_workers=0, book_slots=0):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_DELAY_MS=str(delay_ms), BLOOD_TRACE="off",
               BLOOD_INLINE_JSON="on" if inline_json else "off", BLOOD_TIMEOUT_MS="200",
               BLOOD_HTML_WORKERS=str(html_workers), BLOOD_MAX_WORKER_DELAY_MS="0",
               BLOOD_LISTENERS=str(listeners), BLOOD_PER_BOOK_WORKERS=str(book_workers),
               BLOOD_PER_BOOK_MAX_IN_FLIGHT=str(book_slots))
    if workers is not None:
        env["BLOOD_WORKERS"] = str(workers)
    if threads == 0:
        env.pop("BLOOD_THREADS", None)
    elif threads is not None:
        env["BLOOD_THREADS"] = str(threads)
    if delay_id is not None:
        env["BLOOD_DELAY_ID"] = str(delay_id)
    else:
        env.pop("BLOOD_DELAY_ID", None)
    started = perf_counter_ns()
    with subprocess.Popen([binary, mode], env=env, stdout=subprocess.DEVNULL) as process:
        try:
            for _ in range(500):
                if process.poll() is not None:
                    raise RuntimeError(f"{mode} exited during startup ({process.returncode})")
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(0.002)
            else:
                raise TimeoutError(f"{mode} did not listen on port {port}")
            yield port, perf_counter_ns() - started, process.pid
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    if process.wait(timeout=8) != 0:
                        raise RuntimeError(f"{mode} failed to drain ({process.returncode})")
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise


def hit(client, case):
    path, status, marker = case
    try:
        client.request("GET", path)
        response = client.getresponse()
        payload = response.read()
    except (OSError, HTTPException) as error:
        client.close()
        return type(error).__name__
    if response.status != status:
        return f"expected {status}, got {response.status}"
    if marker not in payload:
        return "unexpected body"
    return None


@contextmanager
def background_jobs(args, enabled):
    if not enabled:
        yield None
        return
    with subprocess.Popen(
        [args.worker, "load-ms", str(args.job_ms)], stdout=subprocess.PIPE, text=True
    ) as worker:
        try:
            sleep(0.01)
            yield worker
        finally:
            if worker.poll() is None:
                worker.kill()


def percentiles(times):
    ordered = sorted(times)
    return {f"p{p}": ordered[ceil(len(ordered) * p / 100) - 1] for p in (50, 95, 99)}


def sample(args, mode, name, clients):
    cases = SCENARIOS[name]
    delay = args.delay_ms if name in ("slow", "isolation") else 0
    gate = Barrier(clients + 1, timeout=30)

    def warmup(connection):
        for i in range(args.warmup):
            error = hit(connection, cases[i % len(cases)])
            if error:
                raise RuntimeError(f"{mode} {name} warmup failed: {error}")

    def drive(index, connection):
        times = []
        errors = Counter()
        gate.wait()
        for i in range(index, args.requests, clients):
            case = cases[i % len(cases)]
            start = perf_counter_ns()
            error = hit(connection, case)
            times.append((case[0], perf_counter_ns() - start))
            if error:
                errors[error] += 1
        return times, errors

    with server(args.catalog, mode, delay) as (port, startup_ns, _), ExitStack() as stack:
        connections = [
            stack.enter_context(closing(HTTPConnection(HOST, port, timeout=10)))
            for _ in range(clients)
        ]
        with ThreadPoolExecutor(max_workers=clients) as pool:
            list(pool.map(warmup, connections))
            with background_jobs(args, name == "jobs") as worker:
                futures = [pool.submit(drive, i, conn) for i, conn in enumerate(connections)]
                start = perf_counter_ns()
                gate.wait()
                results = [f.result() for f in futures]
                elapsed = perf_counter_ns() - start
                if worker:
                    if worker.poll() is not None:
                        raise RuntimeError("worker stopped during sampling, increase --job-ms")
                    output, _ = worker.communicate(timeout=args.job_ms / 1000 + 10)
                    if worker.returncode:
                        raise RuntimeError(f"worker exited with status {worker.returncode}")

    times = [ns for batch, _ in results for _, ns in batch]
    by_path = {path: [ns for batch, _ in results for request, ns in batch if request == path]
               for path, _, _ in cases}
    errors = sum((counts for _, counts in results), Counter())
    result = {
        "mode": mode, "scenario": name, "clients": clients, "delay_ms": delay,
        "startup_ns": startup_ns, "requests": len(times), "elapsed_ns": elapsed,
        "requests_per_second": round(len(times) * 1e9 / elapsed, 1),
        "latency_ns": percentiles(times),
        "by_path": {path: {"requests": len(values), "latency_ns": percentiles(values)}
                    for path, values in by_path.items() if values},
        "errors": errors.total(), "error_counts": errors,
    }
    if worker:
        result["background"] = json.loads(output)
    return result


def positive(value):
    value = int(value)
    if value < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / "build/catalog")
    parser.add_argument("--worker", type=Path, default=ROOT / "build/worker")
    parser.add_argument("--rounds", type=positive, default=2)
    parser.add_argument("--requests", type=positive, default=150)
    parser.add_argument("--warmup", type=positive, default=3)
    parser.add_argument("--clients", type=positive, nargs="+", default=[1, 8])
    parser.add_argument("--delay-ms", type=positive, default=10)
    parser.add_argument("--job-ms", type=positive, default=1000)
    parser.add_argument("--scenarios", type=lambda s: "pulse" if s == "live" else s,
                        choices=SCENARIOS, nargs="+", default=list(SCENARIOS))
    parser.add_argument("--modes", choices=["reference", "serial", "serve"], nargs="+",
                        default=["reference", "serial", "serve"])
    args = parser.parse_args()
    if max(args.clients) > args.requests:
        parser.error("provide at least one request per client")
    if args.modes == ["reference"] and all(s in ("html", "pulse") for s in args.scenarios):
        parser.error("the plain reference serves JSON only")
    cfg = json.loads(run(args.catalog, "config"))
    report = {
        "workers": cfg["workers"], "max_in_flight": cfg["max_in_flight"],
        "started": datetime.now(timezone.utc).isoformat(),
        "revision": run("git", "rev-parse", "HEAD"),
        "catalog_sha256": sha256(args.catalog.read_bytes()).hexdigest(),
        "worker_sha256": sha256(args.worker.read_bytes()).hexdigest() if "jobs" in args.scenarios else None,
        "dirty": bool(run("git", "status", "--porcelain")),
        "platform": platform.platform(),
        "blood": run("blood", "--version"),
        "python": platform.python_version(),
        "warmup_per_client": args.warmup,
        "paths": {name: [path for path, _, _ in SCENARIOS[name]] for name in args.scenarios},
        "samples": [],
    }
    for turn in range(args.rounds):
        for clients in args.clients:
            for name in args.scenarios:
                modes = [mode for mode in args.modes
                         if mode != "reference" or name not in ("html", "pulse")]
                for mode in reversed(modes) if turn % 2 else modes:
                    result = sample(args, mode, name, clients)
                    report["samples"].append({"round": turn + 1, **result})
    print(json.dumps(report, indent=2))
    return int(any(result["errors"] for result in report["samples"]))


if __name__ == "__main__":
    raise SystemExit(main())
