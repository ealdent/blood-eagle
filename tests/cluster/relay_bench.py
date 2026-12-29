"""Paired long-poll heartbeat POST and response GET on two TLS-linked owners."""

import argparse
import json
import sys
from tempfile import TemporaryDirectory
import time

sys.dont_write_bytecode = True

from bench import timing
from harness import Client, Nodes, assert_join, assert_reply, joined
from identities import identities
from relay import HEARTBEAT, PEERS, open_at, poll, ready
from scaling import cpu


def sample(binary, directory, count, enabled, forwarded):
    with Nodes(binary, 2, protection=directory, poll_peers=PEERS if enabled else None) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        # Finish peer negotiation in all three configurations before the
        # first sample. No public event is needed for a heartbeat response.
        with Client(a, "publisher") as first, Client(b, "observer") as second:
            joined(first, [1])
            devices = joined(second, [1, 2])
            assert_join(first, devices, 2)
            if enabled:
                ready(b, 1)
                token = open_at(a, 1)
            else:
                status, token, messages = poll(a)
                assert status == 410 and len(token) == 32 and not messages
            port = b if forwarded else a
            samples = []
            processes = [nodes.processes[n].pid for n in (1, 2)]
            for index in range(25 + count):
                if index == 25:
                    before = [cpu(pid) for pid in processes]
                start = time.perf_counter_ns()
                ack = poll(port, token, HEARTBEAT)
                status, key, replies = poll(port, token)
                elapsed = time.perf_counter_ns() - start
                assert ack[0] == 200 and status == 200 and key == token
                reply, = replies
                assert_reply(reply, "beat")
                if index >= 25:
                    samples.append(elapsed)
            result = timing(samples)
            for name, pid, initial in zip(("owner", "second_listener"), processes, before):
                final = cpu(pid)
                result[name + "_thread_cpu_us"] = (round((final - initial) / (count * 1000), 2)
                                                     if final is not None and initial is not None else None)
            return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=500)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--baseline", help="optional earlier cluster_chat binary without poll routing")
    parser.add_argument("--prior-routed", help="optional earlier binary supporting all three polling modes")
    args = parser.parse_args()
    if args.samples < 1 or args.rounds < 1:
        parser.error("samples and rounds must be positive")
    results = []
    with TemporaryDirectory() as root:
        directory = identities(root)
        cases = [("default_local", args.binary, False, False), ("enabled_local", args.binary, True, False),
                 ("relayed", args.binary, True, True)]
        if args.prior_routed:
            cases = [item for name, current, enabled, forwarded in cases
                     for item in (("prior_" + name, args.prior_routed, enabled, forwarded),
                                  (name, current, enabled, forwarded))]
        if args.baseline:
            cases.insert(0, ("earlier_default_local", args.baseline, False, False))
        for trial in range(args.rounds):
            order = cases if trial % 2 == 0 else reversed(cases)
            for name, server, enabled, forwarded in order:
                results.append({"round": trial + 1, "mode": name,
                                **sample(server, directory, args.samples, enabled, forwarded)})
    print(json.dumps({"unit": "paired POST and GET including fresh HTTP connections",
                      "samples_per_mode": args.samples, "warmup": 25, "results": results}, indent=2))
