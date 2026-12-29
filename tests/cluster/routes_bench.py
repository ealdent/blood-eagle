"""Compare a three-peer encrypted broadcast with and without a topic policy."""

import argparse
from contextlib import ExitStack
import json
import sys
from tempfile import TemporaryDirectory
import time

sys.dont_write_bytecode = True
from bench import timing
from harness import Client, Nodes, TOPIC, assert_join, assert_reply, joined
from identities import identities
from routes import SYNC, change, synchronize


WARMUP = 32


def sample(binary, base, size, samples, restricted):
    routes = None
    if restricted:
        routes = {
            1: [{"node": 2, "all": True}, {"node": 3, "exact": [SYNC]}],
            2: [{"node": 1, "all": True}, {"node": 3, "exact": [SYNC]}],
            3: [{"node": 1, "exact": [SYNC]}, {"node": 2, "exact": [SYNC]}],
        }
    with Nodes(binary, 3, protection=base, routes=routes) as nodes, ExitStack() as clients:
        # One active room on peers 1 and 2. Peer 3 watches a different
        # room on both runs. Its link remains alive throughout the case.
        a, b, c = [clients.enter_context(Client(nodes.start(i), name))
                   for i, name in enumerate(["a", "b", "c"], 1)]
        synchronize(a, {"a"})
        synchronize(b, {"a", "b"})
        change(a, SYNC, "b")
        synchronize(c, {"a", "b", "c"})
        change(a, SYNC, "c")
        change(b, SYNC, "c")
        author = clients.enter_context(Client(nodes.http[1], "author"))
        viewer = clients.enter_context(Client(nodes.http[2], "viewer"))
        joined(author, [1])
        assert_join(author, joined(viewer, [1, 2]), 2)

        payload = {"body": "a" * size}
        expected = [None, None, TOPIC, "message", payload]
        elapsed = []
        for index in range(WARMUP + samples):
            ref = str(index)
            request = ["1", ref, TOPIC, "message", payload]
            start = time.perf_counter_ns()
            author.send(request)
            packet = viewer.receive()
            duration = time.perf_counter_ns() - start
            assert packet == expected
            assert_reply(author.receive(), ref)
            assert author.receive() == expected
            if index >= WARMUP:
                elapsed.append(duration)
        # This marker is ordered behind all outstanding data on 1 -> 3.
        a.send(["1", "last", SYNC, "message", {"marker": True}])
        assert_reply(a.receive(), "last")
        assert a.receive() == b.receive() == c.receive() == [None, None, SYNC, "message", {"marker": True}]
        third = nodes.stop(3)
        first = nodes.stop(1)
        assert not third["gaps"] and not third["excluded_in"]
        assert not first["overflow"] and not first["gaps"]
        if restricted:
            assert third["received"] == 3 and first["excluded_out"] >= WARMUP + samples
        else:
            assert third["received"] >= WARMUP + samples + 3 and first["excluded_out"] == 0
        return {
            "body_bytes": size,
            "restricted": restricted,
            "unrelated_node_received": third["received"],
            "sender_excluded": first["excluded_out"],
            **timing(elapsed),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=500)
    parser.add_argument("--rounds", type=int, default=2)
    args = parser.parse_args()
    if min(args.samples, args.rounds) < 1:
        parser.error("samples and rounds must be positive")
    results = []
    with TemporaryDirectory() as directory:
        credentials = identities(directory)
        for run in range(args.rounds):
            for size in (32, 1024):
                for restricted in ([True, False] if run % 2 else [False, True]):
                    result = sample(args.binary, credentials, size, args.samples, restricted)
                    results.append({"round": run + 1, **result})
    print(json.dumps({
        "samples_per_case": args.samples,
        "warmup_per_case": WARMUP,
        "security": "TLS 1.3",
        "clock": "Python perf_counter_ns from WebSocket send through viewer JSON decode",
        "counts": "Server counters include warmup, Presence and a final synchronization marker.",
        "cases": results,
    }, indent=2))
