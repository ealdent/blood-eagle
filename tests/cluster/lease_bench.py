"""Measure task renewal and metadata replacement with one WebSocket observer."""

import argparse
import http.client
import json
import os
import secrets
import sys
import time
from unittest.mock import patch


sys.dont_write_bytecode = True
from publisher import (Client, HOST, Nodes, diff, encode, headers, join, task_address,
                       task_stats, timing)


def measure(binary, key, parked, samples):
    limits = {"BLOOD_PUBLISH_KEY": key, "BLOOD_LEASE_LIMIT": str(parked + 1),
              "BLOOD_WATCH_MESSAGES": "0", "BLOOD_TIMER_LIMIT": "0", "BLOOD_SUBSCRIBER_LIMIT": "0"}
    with patch.dict(os.environ, limits), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        # Park unrelated deadlines at a later instant than the active task.
        for i in range(parked):
            task_address(port, key, f"waiting-{i}", 7_200_000, {})
        handle = task_address(port, key, "current", 3_600_000, {"index": -1})
        renew = f"/leases/renew/{handle}/3600000"
        update = f"/leases/update/{handle}/3600000"
        connection = http.client.HTTPConnection(HOST, port, timeout=5)
        auth = headers(key)

        def send(path, data):
            connection.request("POST", path, body=data, headers=auth)
            reply = connection.getresponse()
            assert reply.status == 204 and not reply.read()

        renewal, ack, visible = [], [], []
        try:
            with Client(port, "observer") as reader:
                state = join(reader)
                assert len(state) == parked + 2
                previous = state["current"]["metas"][0]["phx_ref"]
                for i in range(samples + 32):
                    body = encode({"index": i})
                    first = time.perf_counter_ns()
                    send(renew, b"")
                    before = time.perf_counter_ns()
                    send(update, body)
                    applied = time.perf_counter_ns()
                    added, removed = diff(reader)
                    received = time.perf_counter_ns()
                    assert list(removed) == [previous] and len(added) == 1
                    current = next(iter(added))
                    name, values = added[current]
                    assert name == "current" and values["index"] == i and values["phx_ref_prev"] == previous
                    previous = current
                    if i >= 32:
                        renewal.append(before - first)
                        ack.append(applied - before)
                        visible.append(received - before)
        finally:
            connection.close()
        task_stats(port, key, active=parked + 1, expired=0, renewed=samples + 32, updated=samples + 32)
        return {"parked": parked, "samples": samples, "renew": timing(renewal),
                "update_to_ack": timing(ack), "update_to_socket": timing(visible)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=500)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if min(args.samples, args.rounds) < 1:
        parser.error("sample and round counts must be positive")
    key = secrets.token_urlsafe(32)
    for turn in range(args.rounds):
        for parked in ((128, 0) if turn % 2 else (0, 128)):
            result = measure(args.binary, key, parked, args.samples)
            print(json.dumps({"round": turn + 1, **result}), flush=True)


if __name__ == "__main__":
    main()
