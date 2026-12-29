"""Measure one WebSocket join and leave with an idle Presence consumer."""

import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
from bench import timing
from publisher import Client, Nodes, TOPIC, activity, assert_reply, inbox_stats, join, take_presence


WARMUP = 12


def owner_ns(pid):
    try:
        return int(Path(f"/proc/{pid}/schedstat").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def measure(binary, key, samples, mode):
    capacity = {"off": 0, "observer": 0, "queued": 1024, "coalesced": 1}[mode]
    watch = "0" if mode == "off" else "64"
    with patch.dict(os.environ, BLOOD_PUBLISH_KEY=key, BLOOD_PRESENCE_INBOX=str(capacity),
                    BLOOD_WATCH_MESSAGES=watch, BLOOD_LEASE_LIMIT="0", BLOOD_TIMER_LIMIT="0",
                    BLOOD_SUBSCRIBER_LIMIT="0"), Nodes(binary, 1) as nodes:
        port = nodes.start(1)
        pid = nodes.processes[1].pid
        elapsed = []
        with Client(port, "reader") as client:
            for i in range(WARMUP + samples):
                if i == WARMUP:
                    before = owner_ns(pid)
                ref = str(i + 1)
                start = time.perf_counter_ns()
                assert list(join(client, ref)) == ["reader"]
                client.send([ref, "exit", TOPIC, "phx_leave", {}])
                assert_reply(client.receive(), "exit")
                assert client.receive() == [ref, ref, TOPIC, "phx_close", {}]
                if i >= WARMUP:
                    elapsed.append(time.perf_counter_ns() - start)
            after = owner_ns(pid)
            changes = (samples + WARMUP) * 2
            if mode != "off":
                activity(port, key, local=changes, devices=0)
            if capacity == 1024:
                inbox_stats(port, key, pending=changes, coalesced=0, resets=0)
            if capacity == 1:
                inbox_stats(port, key, pending=1, coalesced=changes - 1, resets=1)
                assert take_presence(port, key)["source"] == "local"
                assert take_presence(port, key)["current"] == {}
        cpu = None if before is None or after is None else (after - before) / samples / 1000
        return {"mode": mode, "samples": samples, "server_main_thread_us": cpu,
                **timing(elapsed), "elapsed_ns": elapsed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=200)
    parser.add_argument("--rounds", type=int, default=2)
    options = parser.parse_args()
    if not 1 <= options.samples <= 512 - WARMUP or options.rounds < 1:
        parser.error("choose 1–500 samples and at least one round")
    key = secrets.token_urlsafe(32)
    order = ["off", "observer", "queued", "coalesced"]
    report = []
    for turn in range(options.rounds):
        for mode in order:
            report.append({"round": turn + 1, **measure(options.binary, key, options.samples, mode)})
        order.reverse()
    print(json.dumps(report))
