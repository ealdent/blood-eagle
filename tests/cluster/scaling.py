"""Compare fixed-size rooms spread across one, two or four local processes."""

import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import statistics
import sys
import time

sys.dont_write_bytecode = True
from harness import Client, Nodes, TOPIC, assert_join, assert_reply, join, joined


ROOM = TOPIC + ":42"


def cpu(pid):
    try:
        return int(Path(f"/proc/{pid}/schedstat").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def control_room(stack, nodes):
    clients = []
    for node, port in nodes.http.items():
        client = stack.enter_context(Client(port, "control" + str(node)))
        devices = joined(client, range(1, node + 1))
        for peer in clients:
            assert_join(peer, devices, node)
        clients.append(client)
    return clients


def readers(stack, nodes, count, idle):
    clients = []
    for index in range(count):
        owner = 1 if idle else 1 + index % len(nodes.http)
        name = "reader" + str(index)
        client = stack.enter_context(Client(nodes.http[owner], name))
        present = set(join(client, topic=ROOM))
        while len(present) < index + 1:
            event = client.receive()
            assert event[2:4] == [ROOM, "presence_diff"]
            present.update(event[4]["joins"])
        assert present == {"reader" + str(i) for i in range(index + 1)}
        for peer in clients:
            event = peer.receive()
            assert event[2:4] == [ROOM, "presence_diff"] and name in event[4]["joins"]
        clients.append(client)
    return clients


def publish(clients, topic, ref, payload):
    expected = [None, None, topic, "message", payload]
    clients[0].send(["1", ref, topic, "message", payload])
    assert_reply(clients[0].receive(), ref)
    for client in clients:
        assert client.receive() == expected


def sample(binary, processes, args, *, idle=False):
    with Nodes(binary, processes) as nodes, ExitStack() as stack:
        for node in nodes.http:
            nodes.start(node)
        controls = control_room(stack, nodes)
        audience = readers(stack, nodes, args.readers, idle)
        message = {"body": "a" * args.size, "tags": ["history", "science"]}
        for _ in range(12):
            publish(audience, ROOM, "warmup", message)
        publish(controls, TOPIC, "before", {})
        before = [cpu(process.pid) for process in nodes.processes.values()]
        samples = []
        driver_cpu = time.process_time_ns()
        for i in range(args.samples):
            start = time.perf_counter_ns()
            publish(audience, ROOM, str(i), message)
            samples.append(time.perf_counter_ns() - start)
        # Each observer has consumed the final publication. A control event
        # also waits for the idle peers to process all prior wire frames.
        publish(controls, TOPIC, "after", {})
        driver_cpu = time.process_time_ns() - driver_cpu
        after = [cpu(process.pid) for process in nodes.processes.values()]
        elapsed = [((end - start) / args.samples / 1_000 if start is not None and end is not None else None)
                   for start, end in zip(before, after)]
        return {
            "nodes": processes,
            "readers": len(audience),
            "layout": "all local" if idle or processes == 1 else "round robin",
            "median_us": statistics.median(samples) / 1_000,
            "p95_us": sorted(samples)[math.ceil(0.95 * len(samples)) - 1] / 1_000,
            "owner_cpu_us_by_node": elapsed,
            "client_cpu_us": driver_cpu / args.samples / 1_000,
            "elapsed_ns": samples,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--readers", type=int, default=12)
    parser.add_argument("--size", type=int, default=1024)
    args = parser.parse_args()
    if args.samples < 1 or not 4 <= args.readers <= 64 or not 0 <= args.size <= 60_000:
        parser.error("use positive samples, 4 through 64 readers and 0 through 60000 payload text bytes")
    print(json.dumps({
        "text_bytes": args.size,
        "samples": args.samples,
        "warmups": 12,
        "clock": "Publish through all readers including client JSON validation",
        "owner_cpu": "Linux main thread per process per publish including one trailing barrier per case",
        "client_cpu": "Python consumer per publish including one trailing barrier per case",
        "cases": [sample(args.binary, n, args) for n in (1, 2, 4)] + [sample(args.binary, 4, args, idle=True)],
    }, indent=2))
