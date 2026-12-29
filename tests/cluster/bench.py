"""Sequential publish-to-receive probe on fresh loopback processes."""

import argparse
import json
import math
import statistics
import sys
import time
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from harness import Client, Nodes, TOPIC, assert_join, assert_reply, joined


def timing(values):
    ordered = sorted(values)
    return {"median_us": round(statistics.median(values) / 1000, 2),
            "p95_us": round(ordered[math.ceil(0.95 * len(values)) - 1] / 1000, 2),
            "p99_us": round(ordered[math.ceil(0.99 * len(values)) - 1] / 1000, 2)}


def sample(binary, count, size, processes, *, protection=None):
    with Nodes(binary, processes, protection=protection) as nodes:
        local = nodes.start(1)
        with Client(local, "publisher") as publisher:
            joined(publisher, [1])
            other = local if processes == 1 else nodes.start(2)
            with Client(other, "observer") as observer:
                devices = joined(observer, [1, processes])
                assert_join(publisher, devices, processes)
                samples = []
                payload = {"body": "a" * size}
                expected = [None, None, TOPIC, "message", payload]
                for i in range(100 + count):
                    ref = str(i)
                    message = ["1", ref, TOPIC, "message", payload]
                    started = time.perf_counter_ns()
                    publisher.send(message)
                    delivered = observer.receive()
                    elapsed = time.perf_counter_ns() - started
                    assert delivered == expected
                    assert_reply(publisher.receive(), ref)
                    assert publisher.receive() == expected
                    if i >= 100:
                        samples.append(elapsed)
    return timing(samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server")
    parser.add_argument("--samples", type=int, default=1000)
    parser.add_argument("--protected", action="store_true", help="also run with TLS-authenticated links")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples must be positive")
    cases = []
    with TemporaryDirectory() as directory:
        private = None
        if args.protected:
            from identities import identities
            private = identities(directory, 2)
        for size in (32, 1024):
            for count in (1, 2):
                cases.append({"body_bytes": size, "processes": count,
                              **sample(args.server, args.samples, size, count)})
            if private:
                cases.append({"body_bytes": size, "processes": 2, "security": "TLS 1.3",
                              **sample(args.server, args.samples, size, 2, protection=private)})
    print(json.dumps({
        "samples_per_case": args.samples,
        "warmup_per_case": 100,
        "clock": "Python perf_counter_ns including masking, loopback sockets and observer JSON decoding",
        "cases": cases
    }, indent=2))
