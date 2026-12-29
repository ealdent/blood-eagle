"""Compare ordinary and exact sender broadcasts with the same public followers."""

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import http.client
from itertools import groupby, permutations
import json
import os
from pathlib import Path
import secrets
from statistics import median
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, HOST, Nodes, assert_reply, encode
from inbox_work import remember, settings
from inbox_work_bench import cpu_times, host_counters
from publisher import headers, heartbeat, stats
from scaling import cpu


ORDER = list(permutations(("before", "after", "from")))
WARMUPS = 6


def schedule(rounds, receipts=None):
    for index in range(rounds):
        for readers in (1, 16):
            for mode in ORDER[index % len(ORDER)]:
                sample = "wait" if mode == "from" and receipts else mode
                yield index + 1, readers, sample


@contextmanager
def campaign(binary, readers, mode, count, confirm):
    key = secrets.token_urlsafe(32)
    with patch.dict(os.environ, settings(key, 0, 0)), Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        clients = [stack.enter_context(Client(port, "reader" if i == 0 else f"viewer{i}")) for i in range(readers)]
        if mode == "from":
            # The first socket has both a joined sender and a follower.
            # Its follower must observe every post exactly once.
            remember(clients[0])
        for client in clients:
            for ref, name in (("a", "phx_join"), ("w", "watch_books")):
                client.send(["a", ref, "room:alerts", name, {}])
                assert_reply(client.receive(), ref)
        producer = http.client.HTTPConnection(HOST, port, timeout=5)
        stack.callback(producer.close)
        route = "/publish/from/local" if mode == "from" else "/publish/local"
        if confirm:
            route = route.replace("/publish/", "/receipts/")
        auth = headers(key)
        elapsed, queued = [], []

        def send(i):
            data = {"index": i}
            packet = ["a", None, "room:alerts", "headline", data]
            body = encode(data)
            start = time.perf_counter_ns()
            producer.request("POST", route, body=body, headers=auth)
            response = producer.getresponse()
            if confirm:
                assert response.status == 200
                assert json.loads(response.read()) == {"delivered": readers, "refused": 0, "filtered": 0}
            else:
                assert response.status == 202 and int(response.read()) == i + 1
            accepted = time.perf_counter_ns()
            for client in clients:
                assert client.receive() == packet
            if i >= WARMUPS:
                elapsed.append(time.perf_counter_ns() - start)
                queued.append(accepted - start)

        def snapshot(last=False):
            # Enclose the listener sample in the process CPU interval.
            if last:
                owner = cpu(pid)
                return (*cpu_times(pid), owner)
            return (*cpu_times(pid), cpu(pid))

        def report(start, end):
            (tasks, server, owner), (final_tasks, total, finished) = start, end
            counters = stats(port, key, pending=0, applied=count + WARMUPS)
            for client in clients:
                heartbeat(client)
            return {
                "elapsed_ns": elapsed, ("receipt_ns" if confirm else "admission_ns"): queued, "publisher": counters,
                "owner_ns": None if owner is None or finished is None else finished - owner,
                "total_ns": total - server if tasks and tasks == final_tasks and total >= server else None,
            }

        yield send, snapshot, report


def collect(args, turn, readers, modes):
    with ExitStack() as stack:
        trials = []
        for mode in modes:
            binary = args.earlier if mode == "before" else args.current
            trial = campaign(binary, readers, args.receipts or mode, args.samples, mode == "wait")
            trials.append(stack.enter_context(trial))
        for i in range(args.samples + WARMUPS):
            if i == WARMUPS:
                before = host_counters()
                starts = [snapshot() for _, snapshot, _ in trials]
            # Keep a changing host load from falling on just one release.
            # Rotate the first process after each group of requests.
            for j in range(len(trials)):
                send = trials[(i + j) % len(trials)][0]
                send(i)
        ends = [snapshot(True) for _, snapshot, _ in trials]
        end = host_counters()
        rows = []
        for index, (mode, (_, _, report)) in enumerate(zip(modes, trials)):
            row = report(starts[index], ends[index])
            # Capture one set of host counters per interval.
            row["host"] = {k: v - before[k] for k, v in end.items()} if index == 0 else {}
            rows.append({"round": turn, "readers": readers, "mode": mode, **row})
        return rows


def run(args):
    runs = []
    ordered = schedule(args.rounds, args.receipts)
    for (turn, readers), group in groupby(ordered, key=lambda item: item[:2]):
        modes = [mode for _, _, mode in group]
        batches = [modes] if args.interleave else [[mode] for mode in modes]
        for batch in batches:
            runs.extend(collect(args, turn, readers, batch))
    return {
        "runs": runs, "samples": args.samples, "rounds": args.rounds, "warmups": WARMUPS,
        "receipts": args.receipts, "interleave": args.interleave,
        "cpus": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
        "sha256": {label: hashlib.sha256(path.read_bytes()).hexdigest()
                   for label, path in (("earlier", args.earlier), ("current", args.current))},
    }


def check(data):
    count, rounds, runs = data["samples"], data["rounds"], data["runs"]
    assert rounds > 0 and rounds % 6 == 0 and count > 0 and data["warmups"] == WARMUPS
    assert data.get("receipts") in (None, "ordinary", "from")
    assert [(r["round"], r["readers"], r["mode"]) for r in runs] == list(schedule(rounds, data.get("receipts")))
    assert set(data["sha256"]) == {"earlier", "current"}
    assert all(len(h) == 64 and int(h, 16) for h in data["sha256"].values())
    assert data.get("interleave", False) in (True, False)
    grouped = {}
    for index, r in enumerate(runs):
        assert isinstance(r["host"], dict)
        if data.get("interleave") and index % 3 != 0:
            assert not r["host"]
        state = r["publisher"]
        assert state["accepted"] == state["applied"] == count + WARMUPS
        assert state["delivered"] == (count + WARMUPS) * r["readers"]
        assert all(state[k] == 0 for k in ("pending", "bytes", "failed", "stale", "filtered", "refused", "rejected"))
        replies = r["receipt_ns" if r["mode"] == "wait" else "admission_ns"]
        assert len(replies) == len(r["elapsed_ns"]) == count
        assert all(0 < q <= t for q, t in zip(replies, r["elapsed_ns"]))
        if r["total_ns"] is not None and r["owner_ns"] is not None:
            assert 0 <= r["owner_ns"] <= r["total_ns"]
        grouped.setdefault((r["readers"], r["mode"]), []).append(r)
    for key, rows in grouped.items():
        work = [r["owner_ns"] / count / 1000 for r in rows if r["owner_ns"] is not None]
        latencies = [t / 1000 for r in rows for t in r["elapsed_ns"]]
        owner = f"{median(work):.2f}" if work else "unavailable"
        print(key, f"listener CPU {owner} µs, median delivery {median(latencies):.2f} µs", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("current", type=Path, nargs="?")
    parser.add_argument("--earlier", type=Path)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--receipts", choices=("ordinary", "from"),
                        help="compare admission with a dispatch receipt under identical memberships")
    parser.add_argument("--interleave", action="store_true",
                        help="rotate requests across three independent servers on each iteration")
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.current or not args.earlier or args.samples <= 0 or args.rounds <= 0 or args.rounds % 6:
        parser.error("specify both releases, positive samples and a multiple of six rounds, or --check FILE")
    else:
        report = run(args)
        check(report)
        print(json.dumps(report, separators=(",", ":")))
