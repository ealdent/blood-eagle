"""Compare two HTTP commands with one atomic update of a pending private event."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import statistics
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from publisher import Client, HOST, Nodes, TOPIC, call, encode, headers, join, timers


WARMUP = 20


def contention():
    try:
        cpu = dict(row.split() for row in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
        names = {f"cpu{n}" for n in os.sched_getaffinity(0)}
        ticks = [list(map(int, row.split()[1:9])) for row in Path("/proc/stat").read_text().splitlines()
                 if row.split()[0] in names]
        return {"periods": int(cpu["nr_periods"]), "throttled": int(cpu["nr_throttled"]),
                "ticks": sum(map(sum, ticks)), "steal": sum(row[7] for row in ticks)}
    except (OSError, KeyError, IndexError, ValueError):
        return {}


def thread_times(pid):
    try:
        return {task.name: int((task / "schedstat").read_text().split()[0])
                for task in Path(f"/proc/{pid}/task").iterdir()}
    except (OSError, IndexError, ValueError):
        return {}


def trial(binary, key, samples, replace):
    with Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        with Client(port, "reader") as client:
            join(client)
            call(client, "remember", "save")
            web = http.client.HTTPConnection(HOST, port, timeout=5)
            authorized = headers(key)

            def post(path, packet, expected=202):
                web.request("POST", path, body=packet, headers=authorized)
                response = web.getresponse()
                data = response.read()
                assert response.status == expected, (path, response.status)
                return int(data) if expected == 202 else None

            ns = []
            try:
                ticket = post("/private/later/60000", b"{}")
                assert ticket == 1
                for i in range(samples + WARMUP):
                    packet = encode({"sequence": i})
                    if i == WARMUP:
                        before = thread_times(pid)
                    start = time.perf_counter_ns()
                    if replace:
                        ticket = post(f"/private/replace/{ticket}/60000", packet)
                    else:
                        post(f"/private/cancel/{ticket}", b"{}", 204)
                        ticket = post("/private/later/60000", packet)
                    elapsed = time.perf_counter_ns() - start
                    assert ticket == i + 2
                    if i >= WARMUP:
                        ns.append(elapsed)
                after = thread_times(pid)
                finished = {"sequence": samples + WARMUP}
                assert post(f"/private/replace/{ticket}/5", encode(finished)) == ticket + 1
                assert client.receive() == ["1", None, TOPIC, "updated", {"last": finished}]
                counts = timers(port, key, pending=0, bytes=0, notified=1)
            finally:
                web.close()
            cpu = sum(after.values()) - sum(before.values())
            return {"replace": replace, "elapsed_ns": ns, "timers": counts,
                    "server_ns": cpu if before and before.keys() == after.keys() and cpu >= 0 else None}


def summarize(pairs):
    rows = {}
    for mode in (False, True):
        records = [entry for pair in pairs for entry in pair if entry["replace"] == mode]
        elapsed = [statistics.median(e["elapsed_ns"]) / 1000 for e in records]
        cpu = [e["server_ns"] / len(e["elapsed_ns"]) / 1000 for e in records if e["server_ns"] is not None]
        rows["replace" if mode else "cancel_and_add"] = {
            "median_us": statistics.median(elapsed), "median_range_us": [min(elapsed), max(elapsed)],
            "server_cpu_us": statistics.median(cpu) if len(cpu) == len(records) else None,
        }
    return rows


def check(result):
    pairs, total = result["pairs"], result["samples"] + result["warmup"]
    assert len(pairs) >= 2 and len(pairs) % 2 == 0
    assert result["samples"] >= 1 and result["summary"] == summarize(pairs)
    for i, pair in enumerate(pairs):
        assert [r["replace"] for r in pair] == ([True, False] if i % 2 else [False, True])
        for row in pair:
            assert len(row["elapsed_ns"]) == result["samples"] and min(row["elapsed_ns"]) > 0
            stats = row["timers"]
            assert stats["pending"] == stats["bytes"] == stats["failed"] == stats["stale"] == 0
            assert stats["peak"] == stats["notified"] == 1 and stats["armed"] == total + 2
            assert stats["replaced"] == (total + 1 if row["replace"] else 1)
            assert stats["cancelled"] == (0 if row["replace"] else total)
            assert stats["rejected"] == stats["discarded"] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--pairs", type=int, default=4)
    parser.add_argument("--samples", type=int, default=250)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        r = json.loads(args.check.read_text())
        check(r)
        print(json.dumps(r["summary"], indent=2))
        return
    if not args.binary or args.pairs < 2 or args.pairs % 2 or args.samples < 1:
        parser.error("supply a binary, an even number of pairs and positive sample count")
    key = secrets.token_urlsafe(32)
    pairs = []
    start = contention()
    with patch.dict(os.environ, BLOOD_PUBLISH_KEY=key, BLOOD_TIMER_LIMIT="1",
                    BLOOD_WATCH_MESSAGES="0", BLOOD_SOCKET_GROUPS="0", BLOOD_PRESENCE_INBOX="0", BLOOD_SUBSCRIBER_LIMIT="0"):
        for i in range(args.pairs):
            order = [True, False] if i % 2 else [False, True]
            pairs.append([trial(args.binary, key, args.samples, mode) for mode in order])
    r = {"start": start, "end": contention(), "pairs": pairs, "samples": args.samples, "warmup": WARMUP, "summary": summarize(pairs),
         "affinity": sorted(os.sched_getaffinity(0)), "sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest()}
    check(r)
    print(json.dumps(r, separators=(",", ":")))


if __name__ == "__main__":
    main()
