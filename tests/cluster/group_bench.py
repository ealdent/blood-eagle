"""Measure private HTTP-to-inbox notifications across joined WebSocket panels."""

import argparse
from contextlib import ExitStack
import http.client
import json
import os
import secrets
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from inbox_bench import WARMUP, owner_ns
from publisher import Client, HOST, Nodes, assert_reply, encode, headers, heartbeat, stats, timing


def measure(binary, key, panels, size, samples, notify_batch=0, burst=1):
    with patch.dict(os.environ, BLOOD_PUBLISH_KEY=key, BLOOD_PUBLISH_LIMIT="256",
                    BLOOD_NOTIFY_BATCH=str(notify_batch),
                    BLOOD_PRESENCE_INBOX="0", BLOOD_WATCH_MESSAGES="0", BLOOD_SOCKET_GROUPS="0",
                    BLOOD_LEASE_LIMIT="0", BLOOD_TIMER_LIMIT="0", BLOOD_SUBSCRIBER_LIMIT="0"), \
            Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        clients = []
        for i in range(panels):
            panel = stack.enter_context(Client(port, f"panel-{i}"))
            panel.send(["1", "1", "panel:books", "phx_join", {}])
            assert_reply(panel.receive(), "1")
            clients.append(panel)
        requests = [http.client.HTTPConnection(HOST, port, timeout=5) for _ in range(burst)]
        for conn in requests:
            stack.callback(conn.close)
        # Send each burst first. Use a separate, unsubscribed WebSocket
        # while the owner is processing the competing HTTP producers.
        guest = stack.enter_context(Client(port, "guest")) if burst > 1 else None
        auth = headers(key)
        body = encode({"body": "x" * size})
        admitted, visible, beats = [], [], []
        for i in range(WARMUP + samples):
            tickets = range(i * burst + 1, (i + 1) * burst + 1)
            expected = [["1", None, "panel:books", "updated", {"version": f"v{n}"}] for n in tickets]
            if i == WARMUP:
                before = owner_ns(pid)
            start = time.perf_counter_ns()
            for conn in requests:
                conn.request("POST", "/private/notify", body=body, headers=auth)
            if guest:
                sent = time.perf_counter_ns()
                heartbeat(guest)
                if i >= WARMUP:
                    beats.append(time.perf_counter_ns() - sent)
            received = []
            for conn in requests:
                reply = conn.getresponse()
                assert reply.status == 202, reply.status
                received.append(int(reply.read()))
            ack = time.perf_counter_ns()
            assert sorted(received) == list(tickets)
            for frame in expected:
                for client in clients:
                    assert client.receive() == frame
            end = time.perf_counter_ns()
            if i >= WARMUP:
                admitted.append(ack - start)
                visible.append(end - start)
        after = owner_ns(pid)
        total = (samples + WARMUP) * burst
        stats(port, key, pending=0, bytes=0, accepted=total, applied=total, notified=total * panels,
              failed=0, refused=0, filtered=0, rejected=0)
        cpu = None if before is None or after is None else (after - before) / (samples * burst) / 1000
        result = {"panels": panels, "private_bytes": size, "samples": samples, "server_main_thread_us": cpu,
                  "notify_batch": notify_batch, "burst": burst,
                  "admission": timing(admitted), "all_panels": timing(visible),
                  "admission_ns": admitted, "all_panels_ns": visible}
        if beats:
            result.update(heartbeat=timing(beats), heartbeat_ns=beats)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--baseline", help="also run the previous binary with the default budget")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--samples", type=int, default=200)
    parser.add_argument("--panels", type=int, nargs="+", default=[1, 8, 32, 64])
    parser.add_argument("--bytes", type=int, nargs="+", default=[32, 32768])
    parser.add_argument("--notify-batch", type=int, nargs="+", default=[0])
    parser.add_argument("--burst", type=int, default=1,
                        help="send this many simultaneous requests and check a heartbeat when greater than one")
    args = parser.parse_args()
    if any(not 0 <= n <= 4096 for n in args.notify_batch) or not 1 <= args.burst <= 16:
        parser.error("notify batches must be 0–4096 and burst must be 1–16")
    if min(args.rounds, args.samples) < 1 or any(not 1 <= n <= 64 for n in args.panels):
        parser.error("rounds and samples must be positive and panel counts must be 1–64")
    if any(not 0 <= n <= 65000 for n in args.bytes):
        parser.error("value bytes must be between 0 and 65,000")
    key = secrets.token_urlsafe(32)
    modes = [("current", args.binary, batch) for batch in args.notify_batch]
    if args.baseline:
        modes.insert(0, ("baseline", args.baseline, 0))
    variants = [(panels, size, mode) for size in args.bytes for panels in args.panels for mode in modes]
    for turn in range(args.rounds):
        for panels, size, (name, binary, batch) in variants:
            result = measure(binary, key, panels, size, args.samples, batch, args.burst)
            print(json.dumps({"round": turn + 1, "binary": name, **result}), flush=True)
        variants.reverse()


if __name__ == "__main__":
    main()
