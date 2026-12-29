"""Compare idle memory and active frame handling with WebSocket controls on Linux."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics
import sys
import time

sys.dont_write_bytecode = True
from bench import server_cpu_ns, time_requests
from controls import beat, probe
from listener import Client, assert_reply, frame, listener
from retention import memory


def samples(operation, count, pid):
    result = time_requests(operation, count, pid)
    del result["elapsed_ns"]
    return result


def active(binary, mode, count, iterations):
    # The armed case has no scheduled Ping during active request timings.
    settings = dict(BLOOD_WS_CONTROLS=str(int(mode in ("hooks", "armed"))),
                    BLOOD_WS_PING_MS="45000" if mode == "armed" else "0", BLOOD_WS_PONG_MS="5000")
    with listener(binary, **settings) as (port, process), ExitStack() as stack:
        pid = process.pid
        ready = memory(pid)
        peers = [stack.enter_context(Client(port, f"u{i}")) for i in range(count)]
        for peer in peers:
            peer.send(beat("ready"))
            assert_reply(peer.receive(), "ready")
        opened = memory(pid)
        client = peers[0]

        def ping(i):
            marker = i.to_bytes(4, "big")
            client.send(marker, 9)
            assert client.receive(10) == marker

        def heartbeat(i):
            client.send(beat(str(i)))
            assert_reply(client.receive(), str(i))

        return dict(mode=mode, ready=ready, opened=opened,
                    ping=samples(ping, iterations, pid),
                    heartbeat=samples(heartbeat, iterations, pid), final=memory(pid))


def probes(binary, count, rounds, interval_ms):
    # Answer every Ping including the last one. After the last acknowledgement
    # send a heartbeat in the same write to verify the socket is still active.
    settings = dict(BLOOD_WS_CONTROLS="1", BLOOD_WS_PING_MS=str(interval_ms), BLOOD_WS_PONG_MS="5000")
    with listener(binary, **settings) as (port, process), ExitStack() as stack:
        pid = process.pid
        clients, clocks = [], []
        for i in range(count):
            clients.append(stack.enter_context(Client(port, f"u{i}")))
            clocks.append(time.perf_counter_ns())
        opened = memory(pid)
        cpu = server_cpu_ns(pid)
        times = []
        for seq in range(1, rounds + 1):
            for i, client in enumerate(clients):
                value = probe(client, seq)
                now = time.perf_counter_ns()
                times.append((now - clocks[i]) / 1e6)
                packet = frame(value, 10)
                if seq == rounds:
                    packet += frame(beat("ok"))
                client.sock.sendall(packet)
                clocks[i] = time.perf_counter_ns()
                if seq == rounds:
                    assert_reply(client.receive(), "ok")
        elapsed = server_cpu_ns(pid) - cpu
        return dict(clients=count, interval_ms=interval_ms, rounds=rounds, replies=len(times),
                    observed_median_ms=statistics.median(times),
                    observed_p95_ms=sorted(times)[math.ceil(.95 * len(times)) - 1],
                    server_main_thread_us=elapsed / 1e3, opened=opened, final=memory(pid))


def run(args):
    images = {"before": args.before.resolve(), "after": args.after.resolve()}
    digest = {name: sha256(path.read_bytes()).hexdigest() for name, path in images.items()}
    assert digest["before"] != digest["after"], "expected distinct binaries"
    modes = ["before", "after", "hooks", "armed"]
    results = []
    for i in range(args.pairs):
        for mode in (modes if i % 2 == 0 else reversed(modes)):
            row = active(images["before" if mode == "before" else "after"], mode, args.clients, args.samples)
            results.append(dict(pair=i + 1, **row))
    summary = {}
    for mode in modes:
        rows = [r for r in results if r["mode"] == mode]
        entry = {
            key: statistics.median(r["opened"][key] - r["ready"][key] for r in rows)
            for key in ("private_dirty_kib", "rss_kib")
        }
        for item in ("ping", "heartbeat"):
            entry[item] = {k: statistics.median(r[item][k] for r in rows)
                           for k in ("median_us", "p95_us", "server_main_thread_us")}
        summary[mode] = entry
    return dict(sha256=digest, clients=args.clients, iterations=args.samples, pairs=args.pairs,
                summary=summary, runs=results,
                probes=probes(images["after"], min(args.clients, 64), args.rounds, args.interval_ms))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--clients", type=int, default=256)
    parser.add_argument("--samples", type=int, default=1000)
    parser.add_argument("--pairs", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--interval-ms", type=int, default=200)
    args = parser.parse_args()
    if not (1 <= args.clients <= 900 and 1 <= args.samples <= 10000 and 1 <= args.pairs <= 50
            and 2 <= args.rounds <= 100 and 50 <= args.interval_ms <= 2000):
        parser.error("unsupported client count, samples, pairs, probe rounds or interval")
    print(json.dumps(run(args), indent=2))
