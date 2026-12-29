"""Measure persistent clients with one outstanding request per connection.

Use one selector thread to avoid client thread contention. The client only
implements the catalog's fixed, uncompressed, Content-Length responses. A
sample fails on any unexpected status, body, disconnect or response framing.
"""

import argparse
from collections import defaultdict
from contextlib import ExitStack
from copy import copy
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from selectors import DefaultSelector, EVENT_READ
import socket
import sys
from time import perf_counter_ns, process_time_ns

sys.dont_write_bytecode = True
from requests import HOST, JSON_CASES, ROOT, percentiles, positive, run, server

FAST = ("/api/books/7", 200, b'"id":7')
HEALTH = ("/health", 200, b"ok")
SCENARIOS = {
    "json": ("reference", "serial", "serve", "inline"),
    "isolation": ("reference", "serial", "serve"),
    "slow": ("reference", "serial", "serve"),
    "health": ("serial", "serve"),
    "reservation": ("serve", "reserved"),
}


def cases(name, i, clients):
    if name == "isolation":
        return (JSON_CASES[0],) if i < clients // 2 else (FAST,)
    if name == "reservation":
        return (JSON_CASES[0],) if i + 1 < clients else (("/books/7", 200, b"The Secret Garden"),)
    if name == "slow":
        return (JSON_CASES[0],)
    if name == "health":
        return (HEALTH,)
    return JSON_CASES


def cpu_ns(pid):
    # Per-process CPU ticks for all server threads. Only this sample's
    # measured interval is counted. Exclude startup, warmup and drain.
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) * 1_000_000_000 // os.sysconf("SC_CLK_TCK")


class Client:
    def __init__(self, sock, choices):
        self.sock = sock
        self.choices = choices
        self.messages = [
            f"GET {path} HTTP/1.1\r\nHost: {HOST}\r\n\r\n".encode() for path, _, _ in choices
        ]
        self.index = 0
        self.buf = bytearray()
        self.length = None

    def send(self):
        self.start = perf_counter_ns()
        self.sock.sendall(self.messages[self.index])

    def receive(self):
        data = self.sock.recv(8192)
        if not data:
            raise ConnectionError(f"peer closed on {self.choices[self.index][0]}")
        self.buf.extend(data)
        path, expected, marker = self.choices[self.index]
        if self.length is None:
            end = self.buf.find(b"\r\n\r\n")
            if end < 0:
                if len(self.buf) > 8192:
                    raise ValueError("unexpected catalog headers")
                return None
            headers = self.buf[:end].split(b"\r\n")
            if int(headers[0].split()[1]) != expected:
                elapsed_ms = (perf_counter_ns() - self.start) / 1e6
                raise ValueError(f"{path} returned {headers[0]!r} after {elapsed_ms:.3f} ms, expected {expected}")
            lengths = [int(header.split(b":", 1)[1]) for header in headers[1:]
                       if header.lower().startswith(b"content-length:")]
            if len(lengths) != 1 or not 0 < lengths[0] < 16384:
                raise ValueError((path, "invalid response length", lengths))
            self.length = lengths[0]
            del self.buf[:end+4]
        if len(self.buf) < self.length:
            return None
        if len(self.buf) != self.length or marker not in self.buf:
            raise ValueError((path, "wrong response body"))
        end = perf_counter_ns()
        self.buf.clear()
        self.length = None
        self.index = (self.index + 1) % len(self.choices)
        return path, end - self.start


def drive(selector, clients, duration_ms):
    for client in clients:
        selector.register(client.sock, EVENT_READ, client)
    times = defaultdict(list)
    start = perf_counter_ns()
    until = start + duration_ms * 1_000_000
    for client in clients:
        client.send()
    while selector.get_map():
        ready = selector.select(timeout=10)
        if not ready:
            raise TimeoutError("catalog stopped responding")
        for key, _ in ready:
            client = key.data
            result = client.receive()
            if result is None:
                continue
            path, ns = result
            times[path].append(ns)
            if perf_counter_ns() < until:
                client.send()
            else:
                selector.unregister(client.sock)
    return times, perf_counter_ns() - start


def summary(times, elapsed_ns):
    return {
        "responses": len(times),
        "rps": round(len(times) * 1e9 / elapsed_ns, 1),
        "latency_ns": {**percentiles(times), "max": max(times)},
    }


def pool_width(value):
    if value == "default":
        return 0
    width = positive(value)
    if width > 4096:
        raise argparse.ArgumentTypeError("Blood accepts a runtime width between 1 and 4096")
    return width


def sample(args, name, count, mode, workers, threads, listeners=1, per_book=0):
    delay = args.delay_ms if name in ("isolation", "slow", "reservation") else 0
    slots = args.book_slots if per_book else 0
    with server(args.catalog, "serve" if mode in ("inline", "reserved", "keyed") else mode, delay,
                delay_id=42 if name in ("isolation", "reservation") else None,
                html_workers=int(mode == "reserved"), workers=workers, threads=threads,
                inline_json=mode == "inline", listeners=listeners,
                book_workers=per_book, book_slots=slots) as (port, _, pid):
        with ExitStack() as resources, DefaultSelector() as selector:
            clients = []
            for i in range(count):
                sock = resources.enter_context(socket.create_connection((HOST, port), timeout=5))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.setblocking(False)
                clients.append(Client(sock, cases(name, i, count)))
            drive(selector, clients, args.warmup_ms)
            before = cpu_ns(pid)
            start = process_time_ns()
            times, elapsed = drive(selector, clients, args.duration_ms)
            driver = process_time_ns() - start
            cpu = cpu_ns(pid) - before
            observed_threads = len(list(Path(f"/proc/{pid}/task").iterdir()))
    all_times = [duration for series in times.values() for duration in series]
    return {
        "mode": mode, "listeners": listeners, "scenario": name, "clients": count, "delay_ms": delay,
        "workers": workers, "html_workers": int(mode == "reserved"),
        "per_book_workers": per_book, "per_book_max_in_flight": slots,
        "runtime_threads": threads or "default", "os_threads_at_end": observed_threads,
        "elapsed_ns": elapsed, **summary(all_times, elapsed),
        "server_cpu_ns_per_response": round(cpu / len(all_times)),
        "client_cpu_cores": round(driver / elapsed, 3),
        "by_path": {path: summary(series, elapsed) for path, series in sorted(times.items())},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / "build/catalog")
    parser.add_argument("--against", type=Path, help="alternate each sample with a baseline executable")
    parser.add_argument("--rounds", type=positive, default=3)
    parser.add_argument("--duration-ms", type=positive, default=1500)
    parser.add_argument("--warmup-ms", type=positive, default=150)
    parser.add_argument("--clients", type=positive, nargs="+", default=[1, 8])
    parser.add_argument("--delay-ms", type=positive, default=10)
    parser.add_argument("--scenarios", choices=SCENARIOS, nargs="+", default=["json", "isolation", "slow", "health"])
    parser.add_argument("--compare-linked", action="store_true",
                        help="compare ordinary workers with cooperative disconnect notification")
    parser.add_argument("--compare-dispatch", action="store_true",
                        help="compare the default pool and compact single-reactor queue in the same binary")
    parser.add_argument("--per-book-workers", type=positive, nargs="+",
                        help="compare shared workers with per-book caps, keeping total admission fixed")
    parser.add_argument("--sweep-listeners", type=positive, nargs="+",
                        help="vary compact HTTP listeners with a fixed, shared worker budget")
    parser.add_argument("--sweep-workers", type=positive, nargs="+",
                        help="repeat worker modes at each specified worker count")
    parser.add_argument("--sweep-threads", type=pool_width, nargs="+",
                        help="compare BLOOD_THREADS values (1 through 4096, or default to unset)")
    args = parser.parse_args()
    args.catalog = args.catalog.resolve()
    cfg = json.loads(run(args.catalog, "config"))
    binaries = [(None, args)]
    if args.against:
        baseline = copy(args)
        baseline.catalog = args.against.resolve()
        old = json.loads(run(baseline.catalog, "config"))
        for key in ("workers", "max_in_flight", "worker_limit"):
            if cfg[key] != old[key]:
                parser.error(f"different {key} settings in the two binaries")
        binaries = [("baseline", baseline), ("candidate", args)]
    if max(args.clients) > cfg["max_in_flight"]:
        parser.error("keep the number of clients below or equal to BLOOD_MAX_IN_FLIGHT")
    args.book_slots = cfg["max_in_flight"]
    if args.compare_linked and (args.compare_dispatch or args.sweep_listeners or
                                args.per_book_workers or "reservation" in args.scenarios):
        parser.error("compare linked workers separately from other listener strategies")
    if args.per_book_workers:
        if args.compare_dispatch or args.sweep_listeners or "reservation" in args.scenarios:
            parser.error("measure per-book limits separately from other listener strategies")
        if max(args.per_book_workers) > min(args.sweep_workers or [cfg["workers"]]):
            parser.error("per-book workers cannot exceed total workers")
    if args.sweep_workers:
        if max(args.sweep_workers) > min(cfg["worker_limit"], cfg["max_in_flight"]):
            parser.error("a worker count exceeds the runtime worker limit or admission capacity")
        if "reservation" in args.scenarios:
            parser.error("compare reservations separately from worker counts")
    if args.sweep_listeners and max(args.sweep_listeners) > 32:
        parser.error("compact dispatch supports at most 32 listeners")
    if (args.compare_dispatch or args.sweep_listeners) and "reservation" in args.scenarios:
        parser.error("compact dispatch does not reserve workers")
    if "reservation" in args.scenarios:
        workers = cfg["workers"]
        capacity = cfg["max_in_flight"]
        if workers < 2 or args.clients != [workers + 1] or capacity - capacity // workers < workers:
            parser.error("reservation needs at least two workers, one more client than workers, "
                         "and enough admission capacity for all delayed clients after reserving one worker")
    if args.delay_ms >= 200:
        parser.error("delay must fit the 200 ms storage deadline")
    if max(args.clients) < 2 and args.scenarios == ["isolation"]:
        parser.error("isolation requires two or more clients")
    inherited = os.environ.get("BLOOD_THREADS", "")
    if inherited and not args.sweep_threads:
        try:
            inherited = pool_width(inherited)
        except (argparse.ArgumentTypeError, ValueError):
            parser.error("set BLOOD_THREADS to 1 through 4096 or pass --sweep-threads default")
    widths = args.sweep_threads or [inherited or 0]
    report = {
        "started": datetime.now(timezone.utc).isoformat(),
        "revision": run("git", "rev-parse", "HEAD"),
        "dirty": bool(run("git", "status", "--porcelain")),
        "catalog_sha256": sha256(args.catalog.read_bytes()).hexdigest(),
        "platform": platform.platform(), "python": platform.python_version(), "blood": run("blood", "--version"),
        "duration_ms": args.duration_ms, "warmup_ms": args.warmup_ms, "workers": cfg["workers"],
        "max_in_flight": cfg["max_in_flight"], "server_cpu_ticks_per_second": os.sysconf("SC_CLK_TCK"),
        "worker_counts": args.sweep_workers or [cfg["workers"]], "samples": [],
    }
    if args.against:
        report["baseline_sha256"] = sha256(baseline.catalog.read_bytes()).hexdigest()
    for turn in range(args.rounds):
        for clients in args.clients:
            for name in args.scenarios:
                if name == "isolation" and clients < 2:
                    continue
                modes = SCENARIOS[name]
                if args.per_book_workers:
                    modes = ("serve", "keyed")
                elif args.compare_linked:
                    modes = ("serve", "linked")
                elif args.compare_dispatch:
                    modes = ("serve", "compact")
                elif args.sweep_listeners:
                    modes = ("compact",)
                elif (args.sweep_workers or args.sweep_threads) and name != "reservation":
                    modes = ("serve",)
                variants = [(mode, n, width, listeners, per_book, label, selection) for width in widths
                            for n in report["worker_counts"] for mode in modes
                            for listeners in ((args.sweep_listeners or [1]) if mode == "compact" else [1])
                            for per_book in (args.per_book_workers if mode == "keyed" else [0])
                            for label, selection in binaries]
                if turn % 2:
                    variants.reverse()
                for mode, workers, threads, listeners, per_book, label, selection in variants:
                    try:
                        row = sample(selection, name, clients, mode, workers, threads, listeners, per_book)
                    except Exception as exc:
                        raise RuntimeError(
                            f"{selection.catalog}, round {turn + 1}, {name}, {mode}, {clients} clients, "
                            f"{listeners} listeners, {workers} workers, {per_book} per book, runtime width {threads or 'default'}"
                        ) from exc
                    if label:
                        row["build"] = label
                    report["samples"].append({"round": turn + 1, **row})
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
