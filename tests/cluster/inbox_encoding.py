"""Compare compact worker admission cost for accepted and refused private fanout."""

import argparse
from contextlib import ExitStack
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import secrets
import statistics
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, HOST, Nodes, encode
from inbox_work import control, settings, work
from inbox_work_bench import host_counters, memory
from publisher import headers, heartbeat
from scaling import cpu


WARMUPS = 4
CASES = [(name, readers) for name in ("string", "numbers") for readers in (1, 8, 64)]
CASES += [("shared", 8), ("tiny", 8)]


def schedule(rounds):
    for turn in range(rounds):
        for kind, readers in CASES:
            for version in (("before", "after") if turn % 2 == 0 else ("after", "before")):
                yield turn, kind, readers, version


def accepted(kind, count):
    return count if kind in ("shared", "tiny") else 1


def body_for(kind):
    if kind == "tiny":
        return encode({"refresh": True})
    if kind == "shared":
        return encode({"items": [0] * 4096})
    return encode({"items": [0] * 24_576 if kind == "numbers" else "x" * 49_152})


def sample(binary, kind, count, samples):
    key = secrets.token_urlsafe(32)
    body = body_for(kind)
    with patch.dict(os.environ, settings(key, 2, 0)), Nodes(binary, 1) as nodes, ExitStack() as stack:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        readers = [stack.enter_context(Client(port, f"viewer{i}")) for i in range(count)]
        for reader in readers:
            control(reader, "phx_join")
        recipients = readers[:accepted(kind, count)]
        producer = http.client.HTTPConnection(HOST, port, timeout=8)
        stack.callback(producer.close)
        auth = headers(key)
        times = []
        before = memory(pid)
        for i in range(samples + WARMUPS):
            if i == WARMUPS:
                host_start = host_counters()
                owner_start = cpu(pid)
            start = time.perf_counter_ns()
            producer.request("POST", "/private/notify", body=body, headers=auth)
            reply = producer.getresponse()
            assert reply.status == 202 and int(reply.read()) == i + 1
            for reader in recipients:
                assert reader.receive() == ["p", None, "panel:books", "updated", {"version": f"v{i + 1}"}]
            elapsed = time.perf_counter_ns() - start
            if i >= WARMUPS:
                times.append(elapsed)
        owner_end = cpu(pid)
        host_end = host_counters()
        after = memory(pid)
        offers = samples + WARMUPS
        state = work(port, key, pending=0, completed=offers * len(recipients),
                     input_rejected=offers * (count - len(recipients)))
        # Neither a refusal nor a full input budget closes a reader.
        for reader in readers:
            heartbeat(reader)
        return {
            "elapsed_ns": times, "body_bytes": len(body), "pool": state,
            "owner_ns": owner_end - owner_start if owner_start is not None and owner_end is not None else None,
            "before": before, "after": after,
            "host": {key: value - host_start[key] for key, value in host_end.items()},
        }


def measure(args):
    binaries = {"before": args.baseline, "after": args.binary}
    runs = []
    for turn, kind, readers, version in schedule(args.rounds):
        result = sample(binaries[version], kind, readers, args.samples)
        runs.append({"round": turn + 1, "kind": kind, "readers": readers, "version": version, **result})
    return {
        "rounds": args.rounds, "samples": args.samples, "warmups": WARMUPS,
        "sha256": {k: hashlib.sha256(path.read_bytes()).hexdigest() for k, path in binaries.items()},
        "cpus": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
        "runs": runs,
    }


def check(data):
    assert data["samples"] > 0 and data["rounds"] >= 2 and data["rounds"] % 2 == 0
    assert data["warmups"] == WARMUPS
    assert set(data["sha256"]) == {"before", "after"}
    assert all(len(v) == 64 and int(v, 16) > 0 for v in data["sha256"].values())
    assert [(r["round"] - 1, r["kind"], r["readers"], r["version"]) for r in data["runs"]] == list(
        schedule(data["rounds"]))
    for row in data["runs"]:
        assert len(row["elapsed_ns"]) == data["samples"] and min(row["elapsed_ns"]) > 0
        assert row["body_bytes"] == len(body_for(row["kind"]))
        pool = row["pool"]
        expected = data["samples"] + WARMUPS
        recipients = accepted(row["kind"], row["readers"])
        assert pool["submitted"] == pool["completed"] == expected * recipients and pool["peak"] == recipients
        assert row["body_bytes"] * recipients < pool["peak_input_bytes"] <= 98_304
        assert pool["rejected"] == pool["input_rejected"] == expected * (row["readers"] - recipients)
        assert all(pool[field] == 0 for field in ("active", "input_bytes", "pending", "cancelled", "timed_out"))
    for kind, readers in CASES:
        pair = [r for r in data["runs"] if r["kind"] == kind and r["readers"] == readers]
        assert len({r["pool"]["peak_input_bytes"] for r in pair}) == 1
        for version in ("before", "after"):
            rows = [r for r in pair if r["version"] == version]
            times = sorted(t / 1_000 for r in rows for t in r["elapsed_ns"])
            p95 = times[math.ceil(.95 * len(times)) - 1]
            cpu_us = [r["owner_ns"] / data["samples"] / 1_000 for r in rows if r["owner_ns"] is not None]
            owner = f"{statistics.median(cpu_us):.1f}" if cpu_us else "unavailable"
            print(f"{kind} {readers} readers {version} owner {owner} µs, "
                  f"median/p95 {statistics.median(times):.1f}/{p95:.1f} µs", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.binary or not args.baseline or args.rounds < 2 or args.rounds % 2 or args.samples < 1:
        parser.error("provide both binaries, positive samples and an even number of rounds, or --check FILE")
    else:
        result = measure(args)
        check(result)
        print(json.dumps(result, separators=(",", ":")))
