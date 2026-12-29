"""Run an unrelated heartbeat stream across a burst of server task deliveries."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import hashlib
import json
from itertools import groupby
import os
from pathlib import Path
import secrets
from statistics import median
import sys
from threading import Barrier
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Client, Nodes, PollClient, TOPIC, encode, http_request
from inbox_work import remember, settings
from inbox_work_bench import host_counters, memory
from publisher import call, headers, heartbeat, post
from scaling import cpu


CASES = ((8, 16), (1, 64), (64, 64), (1, 1024), (64, 1024))


def schedule(rounds, batches):
    assert len(set(batches)) == len(batches) > 0
    assert all(0 <= b <= 1024 for b in batches)
    for turn in range(rounds):
        for order, (readers, posts) in enumerate(CASES if turn % 2 == 0 else reversed(CASES)):
            start = (turn + order) % len(batches)
            for batch in batches[start:] + batches[:start]:
                yield turn, readers, posts, batch


def pending(port, key, last, posts):
    code, data, _ = http_request(port, f"/subscriptions/{last}", headers=headers(key))
    assert code == 200 and key.encode() not in data
    state = json.loads(data)
    assert state["accepted"] == state["pending"] <= posts
    assert not (state["reading"] or state["dropped"] or state["retired"])
    return state["pending"]


def emit(start, port, key, source, last, posts):
    start.wait()
    issued = time.perf_counter_ns()
    ticket = post(port, key, "/feed/emit", {})
    accepted = time.perf_counter_ns()
    assert ticket == 1
    assert source.receive() == ["1", None, TOPIC, "submitted", {}]
    replied = time.perf_counter_ns()
    first = count = pending(port, key, last, posts)
    observations = 1
    while count != posts:
        assert time.perf_counter_ns() - issued < 8_000_000_000, (count, posts)
        observed = pending(port, key, last, posts)
        assert count <= observed
        count = observed
        observations += 1
    end = time.perf_counter_ns()
    return issued, accepted, replied, first, end, observations


def timed_heartbeats(port, key, source, probe, readers, posts):
    start = Barrier(2, timeout=10)
    beats = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        completed = pool.submit(emit, start, port, key, source, readers - 1, posts)
        start.wait()
        while True:
            sent = time.perf_counter_ns()
            heartbeat(probe)
            beats.append((sent, time.perf_counter_ns()))
            if completed.done():
                break
            assert len(beats) < 65536
        issued, accepted, replied, first, end, observations = completed.result()
    # Retain a trace relative to issuing the POST. A slow heartbeat can
    # start before admission or finish after the final HTTP observation.
    trace = [(begin - issued, finish - issued) for begin, finish in beats if finish >= issued and begin <= end]
    assert trace, "no heartbeat overlapped the burst"
    return {"trace_ns": trace, "ticket_ns": accepted - issued, "reply_ns": replied - issued,
            "first_pending": first, "completion_ns": end - issued, "observations": observations}


def sample(binary, turn, readers, posts, batch, poll, shutdown=False):
    key = secrets.token_urlsafe(32)
    config = settings(key, 0, 0)
    config.update(BLOOD_FEED_PROFILE_READERS=str(readers), BLOOD_SUBSCRIBER_LIMIT=str(posts),
                  BLOOD_FEED_BATCH=str(batch))
    with patch.dict(os.environ, config), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        idle = nullcontext(PollClient(port, "viewer")) if poll else Client(port, "viewer")
        with Client(port, "reader") as source, idle as probe:
            remember(source)
            assert http_request(port, "/feed/emit", "POST", encode({}))[0] == 403
            call(source, "feed_burst", "deny", status="error")
            assert pending(port, key, readers - 1, posts) == 0
            for _ in range(4):
                heartbeat(probe)
            baseline = []
            for _ in range(12):
                sent = time.perf_counter_ns()
                heartbeat(probe)
                baseline.append(time.perf_counter_ns() - sent)
            if shutdown:
                # Stop after the listener accepted all publications but before
                # our last receiver has seen the suffix. The server also checks
                # every queued sequence after the final attachment turn.
                assert post(port, key, "/feed/emit", {}) == 1
                assert source.receive() == ["1", None, TOPIC, "submitted", {}]
                observed = pending(port, key, readers - 1, posts)
                counts = nodes.stop(1)
                checked(counts)
                assert observed < posts, "listener caught up before the early stop probe"
                return observed
            idle_memory = memory(pid)
            before = host_counters()
            initial = cpu(pid)
            row = timed_heartbeats(port, key, source, probe, readers, posts)
            finished = cpu(pid)
            after = host_counters()
            row["idle_heartbeat_ns"] = baseline
            row["idle"] = idle_memory
            row["loaded"] = memory(pid)
            row["host"] = {k: value - before[k] for k, value in after.items()}
            row["listener_ns"] = None if initial is None or finished is None else finished - initial
            # The fixture also checks all inboxes and their complete order
            # after the owner exits. It returns a nonzero status on failure.
            counts = nodes.stop(1)
            checked(counts)
            return {"turn": turn, "readers": readers, "posts": posts, "batch": batch, **row}


def checked(counts):
    assert counts["accepted"] == counts["applied"] == counts["notified"] == 1
    assert not (counts["pending"] or counts["discarded"] or counts["failed"] or counts["stale"])


def slowest(row):
    return max(end - begin for begin, end in row["trace_ns"])


def silence(row):
    # Include time lost between requests. Clip both ends to the burst.
    end = row["completion_ns"]
    points = [0] + [t for _, t in row["trace_ns"] if 0 < t < end] + [end]
    return max(b - a for a, b in zip(points, points[1:]))


def check(data):
    rows = data["runs"]
    assert isinstance(data["poll"], bool) and data["rounds"] > 0
    assert isinstance(data.get("lock_order_check", True), bool)
    assert len(data["sha256"]) == 64 and int(data["sha256"], 16)
    observed = [(r["turn"], r["readers"], r["posts"], r.get("batch", 0)) for r in rows]
    assert observed == list(schedule(data["rounds"], data.get("batches", [0])))
    for row in rows:
        assert 0 < row["ticket_ns"] <= row["reply_ns"] <= row["completion_ns"]
        assert 0 <= row["first_pending"] <= row["posts"]
        # The source cannot see its acknowledgement before the current
        # listener turn has offered a whole batch to every subscriber.
        batch = row.get("batch", 0) or row["posts"]
        assert row["first_pending"] >= min(batch, row["posts"])
        assert row["observations"] >= 1
        assert (row["observations"] == 1) == (row["first_pending"] == row["posts"])
        assert all(row["loaded"][k] >= 0 for k in row["idle"])
        assert len(row["idle_heartbeat_ns"]) == 12 and min(row["idle_heartbeat_ns"]) > 0
        trace = row["trace_ns"]
        assert trace and all(start < end and end >= 0 and start <= row["completion_ns"] for start, end in trace)
        assert all(left[1] <= right[0] for left, right in zip(trace, trace[1:]))
        assert 0 < silence(row) <= row["completion_ns"]
        assert row["listener_ns"] is None or row["listener_ns"] > 0

    def group(row):
        return row["readers"], row["posts"], row.get("batch", 0)

    for case, entries in groupby(sorted(rows, key=group), key=group):
        phases = list(entries)
        stalled = median(map(slowest, phases)) / 1e6
        quiet = median(max(r["idle_heartbeat_ns"]) for r in phases) / 1e6
        longest = median(map(silence, phases)) / 1e6
        complete = median(r["completion_ns"] for r in phases) / 1e6
        print(case, f"median worst idle {quiet:.2f} ms, active {stalled:.2f} ms, "
              f"silence {longest:.2f} ms, completion {complete:.2f} ms", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--poll", action="store_true")
    parser.add_argument("--check", type=Path)
    parser.add_argument("--batches", type=int, nargs="+", default=[0, 8, 32])
    parser.add_argument("--shutdown", action="store_true", help="check a stop during the largest burst")
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    elif not args.binary or args.rounds <= 0:
        parser.error("supply a publisher_chat binary and a positive round count, or --check FILE")
    elif args.shutdown:
        count = sample(args.binary, 0, 64, 1024, 1, args.poll, shutdown=True)
        print(f"stop requested after observing {count}/1024 posts, verified all 65,536 deliveries")
    else:
        report = {"sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(),
                  "cpus": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [],
                  "lock_order_check": os.environ.get("BLOOD_RT_LOCKDEP") in ("1", "strict"),
                  "rounds": args.rounds, "poll": args.poll, "batches": args.batches,
                  "runs": [sample(args.binary, *case, args.poll) for case in schedule(args.rounds, args.batches)]}
        check(report)
        print(json.dumps(report, separators=(",", ":")))
