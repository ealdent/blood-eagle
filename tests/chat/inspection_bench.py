"""Compare the same compiled listener with and without channel observation."""

import argparse
import json
import os
from pathlib import Path
import secrets
import sys

sys.dont_write_bytecode = True
from bench import time_requests
from inspection import DATA, METRICS, PAGE, read
from listener import Client, TOPIC, assert_reply, join, listener


def run(binary, enabled, samples):
    key = secrets.token_urlsafe(32)
    with listener(binary, BLOOD_INSPECT_TOKEN=key, BLOOD_OBSERVE=str(int(enabled)),
                  BLOOD_SOCKET_TOKEN="") as (port, process):
        with Client(port, "sender") as client:
            join(client)

            def dispatch(i):
                ref = str(i)
                client.send(["1", ref, TOPIC, "message", {"body": "Review"}])
                assert_reply(client.receive(), ref)
                assert client.receive()[3] == "message"

            def heartbeat(i):
                ref = str(i)
                client.send([None, ref, "phoenix", "heartbeat", {}])
                assert_reply(client.receive(), ref)

            for name, operation in (("heartbeat", heartbeat), ("dispatch", dispatch)):
                yield {"scenario": name, "enabled": enabled, **time_requests(operation, samples, process.pid)}
            if enabled:
                for path in (DATA, METRICS, PAGE):
                    yield {"scenario": path, "enabled": True,
                           **time_requests(lambda _: read(port, key, path), samples, process.pid)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--samples", type=int, default=250)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    cases = []
    for turn, enabled in enumerate((False, True, True, False)):
        for result in run(args.binary, enabled, args.samples):
            cases.append(dict(turn=turn, **result))
    print(json.dumps({
        "binary": args.binary.name,
        "cpu_count": os.cpu_count(),
        "driver": "Python loopback, 12 warmups per case, one connected peer, HTTP exports use new connections",
        "cases": cases,
    }, indent=2))
