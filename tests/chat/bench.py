"""Loopback latency through a compiled chat server. Emit one JSON document."""

from contextlib import ExitStack
import http.client
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

sys.dont_write_bytecode = True
from listener import Client, HOST, TOPIC, assert_reply, join, listener

WARMUPS = 12


def server_cpu_ns(pid):
    try:
        return int(Path(f"/proc/{pid}/schedstat").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def thread_cpu_ns(pid):
    """Linux scheduler CPU totals indexed by thread, outside the timed loop."""
    try:
        return {path.name: int((path / "schedstat").read_text().split()[0])
                for path in Path(f"/proc/{pid}/task").iterdir()}
    except (OSError, ValueError, IndexError):
        return {}


def time_requests(operation, samples, pid, *, include_workers=False):
    for i in range(WARMUPS):
        operation(i)
    ns = []
    if include_workers:
        start_threads = thread_cpu_ns(pid)
    before = server_cpu_ns(pid)
    for i in range(samples):
        start = time.perf_counter_ns()
        operation(i)
        ns.append(time.perf_counter_ns() - start)
    after = server_cpu_ns(pid)
    result = {
        "server_main_thread_us": ((after - before) / samples / 1_000
                                  if before is not None and after is not None else None),
        "count": len(ns),
        "median_us": statistics.median(ns) / 1_000,
        "p95_us": sorted(ns)[math.ceil(0.95 * len(ns)) - 1] / 1_000,
        "roundtrips_per_second": 1e9 * len(ns) / sum(ns),
        "elapsed_ns": ns,
    }
    if include_workers:
        end_threads = thread_cpu_ns(pid)
        stable = start_threads and start_threads.keys() == end_threads.keys()
        cpu_ns = sum(end_threads.values()) - sum(start_threads.values())
        result["server_all_threads_us"] = cpu_ns / samples / 1_000 if stable and cpu_ns >= 0 else None
    return result


def web_samples(port, samples, pid, reuse):
    connection = http.client.HTTPConnection(HOST, port, timeout=5)

    def health(_i):
        connection.request("GET", "/health", headers={} if reuse else {"Connection": "close"})
        result = connection.getresponse()
        assert result.status == 200 and result.read() == b"ok"
        if not reuse:
            connection.close()

    try:
        return {"scenario": "http_health", "keepalive": reuse, **time_requests(health, samples, pid)}
    finally:
        connection.close()


def benchmark(port, samples, pid):
    for reuse in (False, True):
        yield web_samples(port, samples, pid, reuse)
    with ExitStack() as stack:
        sender = stack.enter_context(Client(port, "sender"))

        def heartbeat(i):
            sender.send([None, str(i), "phoenix", "heartbeat", {}])
            assert_reply(sender.receive(), str(i))

        idle = []
        for count in (0, 64, 256):
            while len(idle) < count:
                idle.append(stack.enter_context(Client(port, "parked")))
            yield {"scenario": "heartbeat", "idle_peers": count, **time_requests(heartbeat, samples, pid)}

    with ExitStack() as stack:
        clients = []

        def fanout(i):
            clients[0].send(["1", str(i), TOPIC, "message", {"body": "A short review"}])
            assert_reply(clients[0].receive(), str(i))
            for client in clients:
                data = client.receive()
                assert data[3] == "message" and data[4]["body"] == "A short review"

        for count in (1, 8, 32):
            while len(clients) < count:
                peer = stack.enter_context(Client(port, f"reader{len(clients)}"))
                join(peer)
                for existing in clients:
                    assert existing.receive()[3] == "presence_diff"
                clients.append(peer)
            yield {"scenario": "broadcast", "recipients": count, **time_requests(fanout, samples, pid)}


if __name__ == "__main__":
    binary = Path(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
    samples = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    with listener(binary) as (port, process):
        measurements = list(benchmark(port, samples, process.pid))
    print(json.dumps({
        "binary": binary.name,
        "cpu_count": os.cpu_count(),
        "driver": "sequential Python loopback client, including response or frame parsing and validation",
        "measurements": measurements,
    }, indent=2))
