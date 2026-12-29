"""Bounded WebSocket write comparison using one executable and one reader."""

import argparse
import json
from pathlib import Path
import shlex
import shutil
import sys
from tempfile import TemporaryDirectory
import time

sys.dont_write_bytecode = True
from bench import time_requests
from listener import Client, TOPIC, assert_reply, frame, join, listener


def operation(client, messages):
    refs = [str(i + 1) for i in range(messages)]
    burst = b"".join(frame(["1", ref, TOPIC, "message", {"body": "Review " + ref}]) for ref in refs)

    def run(_):
        client.sock.sendall(burst)
        for ref in refs:
            assert_reply(client.receive(), ref)
            event = client.receive()
            assert event[3] == "message" and event[4]["body"] == "Review " + ref

    return run


def measure(binary, batch, samples):
    with listener(binary, BLOOD_WEBSOCKET_BATCH=str(batch), BLOOD_SOCKET_TOKEN="") as (port, process):
        with Client(port, "reader") as client:
            join(client)
            for count in (1, 4, 16):
                yield {"batch": batch, "messages": count,
                       **time_requests(operation(client, count), samples, process.pid)}


def count_sends(binary, batch, requests):
    # Count only calls. Do not capture any message contents. These runs
    # are separate from latency samples because tracing affects timings.
    trace = shutil.which("strace")
    if not trace:
        raise RuntimeError("--count-writes requires Linux strace")
    with TemporaryDirectory() as name:
        summary, script = Path(name, "summary.txt"), Path(name, "traced")
        command = [trace, "-D", "-f", "-qq", "-c", "-e", "trace=sendto", "-o", str(summary),
                   "--", str(binary.resolve())]
        script.write_text("#!/bin/sh\nexec " + shlex.join(command) + "\n")
        script.chmod(0o700)
        with listener(script, BLOOD_WEBSOCKET_BATCH=str(batch), BLOOD_SOCKET_TOKEN="") as (port, _):
            with Client(port, "reader") as client:
                join(client)
                send = operation(client, 4)
                for i in range(requests):
                    send(i)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for line in summary.read_text().splitlines():
                fields = line.split()
                if fields and fields[-1] == "sendto":
                    return int(fields[3])
            time.sleep(0.01)
        raise RuntimeError("strace did not report sendto calls")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--samples", type=int, default=250)
    parser.add_argument("--count-writes", action="store_true")
    args = parser.parse_args()
    if args.samples <= 0:
        parser.error("--samples must be positive")
    result = {
        "binary": args.binary.name,
        "driver": "Python loopback, 12 warmups, one sender, two reply frames per message",
        "cases": [dict(turn=i, **row) for i, batch in enumerate((1, 8, 8, 1))
                  for row in measure(args.binary, batch, args.samples)],
    }
    if args.count_writes:
        requests = min(32, args.samples)
        result["writes"] = [
            {"batch": batch, "bursts": requests, "messages_per_burst": 4,
             "sendto_including_startup_and_join": count_sends(args.binary, batch, requests)}
            for batch in (1, 8)
        ]
    print(json.dumps(result, indent=2))
