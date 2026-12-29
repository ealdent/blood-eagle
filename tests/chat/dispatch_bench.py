"""Measure a WebSocket heartbeat sent just behind a long-poll POST on loopback."""

import argparse
from contextlib import closing
import http.client
import json
import math
import os
from pathlib import Path
import select
import statistics
import sys
import time

sys.dont_write_bytecode = True
from bench import WARMUPS, server_cpu_ns
from listener import Client, HOST, TOPIC, assert_reply, encode, frame, listener
from poll_sessions import request


def subscribe(connection, readers):
    sessions = []
    for i in range(readers + 1):
        opened = request(connection, f"name=reader{i}")
        assert opened["status"] == 410 and opened["token"]
        query = "token=" + opened["token"]
        sessions.append(query)
        joined = request(connection, query, encode(["1", "1", TOPIC, "phx_join", {}]))
        assert joined["status"] == 200
    for i, query in enumerate(sessions):
        initial = request(connection, query)
        assert initial["status"] == 200 and len(initial["messages"]) == 2 + readers - i
    return sessions


def summary(values):
    return {
        "median_us": statistics.median(values) / 1000,
        "p95_us": sorted(values)[math.ceil(.95 * len(values)) - 1] / 1000,
        "elapsed_ns": values,
    }


def measure(binary, readers, packets, samples, quota):
    options = {"BLOOD_HTTP_REQUESTS": "1000000", "BLOOD_SOCKET_TOKEN": ""}
    if quota:
        options["BLOOD_POLL_DISPATCH"] = str(quota)
    with listener(binary, **options) as (port, process), \
            closing(http.client.HTTPConnection(HOST, port, timeout=5)) as conn, Client(port, "observer") as observer:
        sender, *receivers = subscribe(conn, readers)
        path = "/socket/longpoll?vsn=2.0.0&" + sender
        headers = {"Content-Type": "application/x-ndjson"}
        post = b"\n".join(encode(["1", str(i), TOPIC, "typing", {}]) for i in range(packets))
        expected = [encode([None, None, TOPIC, "typing", {"author": "reader0"}]).decode("ascii")] * packets
        heartbeat = frame([None, "beat", "phoenix", "heartbeat", {}])
        latency, combined, cpu = [], [], []
        early = 0
        for i in range(samples + WARMUPS):
            before = server_cpu_ns(process.pid)
            start = time.perf_counter_ns()
            conn.request("POST", path, post, headers)
            sent = time.perf_counter_ns()
            observer.sock.sendall(heartbeat)
            assert_reply(observer.receive(), "beat")
            received = time.perf_counter_ns()
            # The POST response might already be in the receive buffer.
            # Count only unambiguous cases of heartbeat arriving first.
            pending = not select.select([conn.sock], [], [], 0)[0]
            response = conn.getresponse()
            assert response.status == 200 and json.loads(response.read())["status"] == 200
            end = time.perf_counter_ns()
            after = server_cpu_ns(process.pid)
            if i >= WARMUPS:
                early += pending
                latency.append(received - sent)
                combined.append(end - start)
                if before is not None and after is not None:
                    cpu.append(after - before)
            # Prove delivery without charging GETs to the POST phase.
            for reader in receivers:
                reply = request(conn, reader)
                assert reply["status"] == 200 and reply["messages"] == expected
        return {
            "binary": binary.name, "readers": readers, "packets": packets, "quota": quota, "samples": samples,
            "heartbeat": summary(latency), "both_replies": summary(combined),
            "heartbeat_before_ack": early, "frames_per_second": packets * samples * 1e9 / sum(combined),
            "server_main_thread_us": statistics.mean(cpu) / 1000 if len(cpu) == samples else None,
        }


def compare(args):
    modes = [(args.binary, None), (args.binary, args.quota)]
    if args.baseline:
        modes.insert(0, (args.baseline, None))
    for turn in range(args.rounds):
        for readers in args.readers:
            for packets in (1, 100):
                for binary, quota in (modes if turn % 2 == 0 else reversed(modes)):
                    yield dict(turn=turn, **measure(binary, readers, packets, args.samples, quota))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--quota", type=int, default=16)
    parser.add_argument("--readers", type=int, nargs="+", default=[0, 32])
    args = parser.parse_args()
    if not (1 <= args.samples <= 5000 and 1 <= args.rounds <= 10 and 1 <= args.quota < 100):
        parser.error("expected 1–5000 samples, 1–10 rounds and a quota of 1–99")
    if any(n < 0 or n > 100 for n in args.readers):
        parser.error("expected 0–100 readers")
    # Keep the inline arm independent from any example setting.
    for variable in ("BLOOD_POLL_DISPATCH", "BLOOD_POLL_PENDING_BYTES", "BLOOD_POLL_PENDING_JSON_VALUES"):
        os.environ.pop(variable, None)
    print(json.dumps({
        "driver": "Loopback, one POST then one heartbeat. GET verification outside the timed section.",
        "warmups": WARMUPS, "cases": list(compare(args)),
    }, indent=2))
