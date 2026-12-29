"""Measure the cost of compressing once per recipient or once per broadcast."""

import argparse
from contextlib import ExitStack
import json
import sys

sys.dont_write_bytecode = True
from bench import time_requests
from deflate import DeflateClient
from listener import TOPIC, assert_reply, frame, join, listener


def measure(binary, samples):
    text = "a shared room message " * 80
    expected = [None, None, TOPIC, "message", {"body": text, "author": "reader0"}]
    for mode in (0, 3, 1, 1, 3, 0):
        with listener(binary, BLOOD_DEFLATE=str(mode)) as (port, process), ExitStack() as stack:
            clients = []
            for recipients in (1, 8, 32):
                while len(clients) < recipients:
                    peer = stack.enter_context(DeflateClient(port, f"reader{len(clients)}", enabled=mode != 0))
                    join(peer)
                    for existing in clients:
                        assert existing.receive()[3] == "presence_diff"
                    clients.append(peer)
                # Keep the request path identical for each mode. Feed fresh
                # masking keys and remove the Python masking loop from timing.
                packets = iter([frame(["1", "2", TOPIC, "message", {"body": text}])
                                for _ in range(samples + 32)])

                def send(_):
                    clients[0].sock.sendall(next(packets))
                    assert_reply(clients[0].receive(), "2")
                    for client in clients:
                        assert client.receive() == expected
                        assert client.compressed == (mode != 0)

                timing = time_requests(send, samples, process.pid)
                yield {
                    "mode": {0: "off", 1: "shared", 3: "per_recipient"}[mode],
                    "recipients": recipients,
                    "payload_bytes": len(text),
                    "broadcast_wire_payload_bytes": sum(client.wire_bytes for client in clients),
                    **timing,
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=100)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    print(json.dumps(list(measure(args.binary, args.samples))))
