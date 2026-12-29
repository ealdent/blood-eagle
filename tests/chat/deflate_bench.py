"""Measure RFC 7692 wire payload, server CPU and loopback latency separately."""

import argparse
import json
import random
import sys

sys.dont_write_bytecode = True
from bench import time_requests
from deflate import DeflateClient, binary_echo, compress
from listener import frame, join, listener


def probes():
    yield "small", b"example" * 32
    yield "repetitive", b"0123456789abcdef" * 1024
    yield "noise", random.Random(2026).randbytes(16384)


def measure(binary, samples):
    for mode in (0, 2, 1, 1, 2, 0):
        with listener(binary, BLOOD_DEFLATE=str(mode)) as (port, process):
            with DeflateClient(port, "reader", enabled=mode != 0) as client:
                join(client)
                for kind, body in probes():
                    query, expected = binary_echo(body)
                    compressed = compress(query) if mode else query
                    # Encode and mask once per request before timing. Always
                    # compress negotiated requests, including the noise case.
                    packets = iter([frame(compressed, 66 if mode else 2) for _ in range(samples + 32)])

                    def request(_):
                        client.sock.sendall(next(packets))
                        assert client.receive(2) == expected
                        assert client.compressed == (mode == 1 and kind == "repetitive")

                    timing = time_requests(request, samples, process.pid)
                    yield {
                        "mode": ("off", "both", "receive")[mode],
                        "kind": kind,
                        "payload_bytes": len(body),
                        "request_wire_payload_bytes": len(compressed),
                        "reply_wire_payload_bytes": client.wire_bytes,
                        **timing,
                    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=200)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    print(json.dumps(list(measure(args.binary, args.samples))))
