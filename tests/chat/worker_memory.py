"""Compare queued channel input representations on loopback. Requires Linux."""

import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from listener import Client, TOPIC, assert_reply, encode, join, listener
from workers import answer, event, running, until


def memory(pid):
    values = {}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        key, _, value = line.partition(":")
        if key in ("VmRSS", "VmHWM"):
            size, unit = value.split()
            assert unit == "kB"
            values[key] = int(size) * 1024
    return values


def measure(binary, waiting, numbers, compact):
    jobs = waiting + 1
    limit = jobs * 65536 if compact else 0
    options = {
        "BLOOD_SOCKET_TOKEN": "",
        "BLOOD_WORK_CONNECTS": "0",
        "BLOOD_WORK_TIMEOUT_MS": "45000",
        "BLOOD_WORK_INPUT_BYTES": str(limit),
        "BLOOD_WORK_PER_PEER": "0",
        "BLOOD_WORK_PER_CHANNEL": str(jobs),
        "BLOOD_WORK_LIMIT": str(jobs),
    }
    payload = event("waiting")
    payload[4]["items"] = [0] * numbers
    wire = encode(payload)
    assert len(wire) <= 65536
    with listener(binary, **options) as (port, process):
        with Client(port, "reader") as reader:
            join(reader)
            reader.send(event("blocked", 40000))
            running(port)
            before = memory(process.pid)
            for _ in range(waiting):
                reader.send(wire)
            sample = until(port, lambda s: s["pending"] == jobs, timeout=10)
            assert sample["active"] == 1 and sample["rejected"] == 0
            reader.send([None, "ready", "phoenix", "heartbeat", {}])
            answer(reader, "ready")
            full = memory(process.pid)
            reader.send(["1", "leave", TOPIC, "phx_leave", {}])
            assert_reply(reader.receive(), "leave")
            assert reader.receive()[3] == "phx_close"
            end = until(port, lambda s: s["pending"] == 0)
            assert end["cancelled"] == jobs and end["input_bytes"] == 0
            after = memory(process.pid)
            return {
                "compact": compact,
                "waiting": waiting,
                "numbers": numbers,
                "frame_bytes": len(wire),
                "input_limit": limit,
                "accounted_bytes": sample["input_bytes"],
                "baseline": before,
                "occupied": full,
                "drained": after,
                "rss_increase_bytes": full["VmRSS"] - before["VmRSS"],
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--waiting", type=int, default=48)
    parser.add_argument("--numbers", type=int, default=12000)
    parser.add_argument("--rounds", type=int, default=2)
    args = parser.parse_args()
    if not (1 <= args.waiting <= 128 and 1 <= args.numbers <= 30000 and 1 <= args.rounds <= 10):
        parser.error("expected 1-128 queued jobs, 1-30000 numbers per job and 1-10 rounds")
    if not Path("/proc/self/status").exists():
        parser.error("this memory probe reads Linux process status")
    rows = []
    for run in range(args.rounds):
        for compact in (False, True) if run % 2 == 0 else (True, False):
            rows.append(measure(args.binary, args.waiting, args.numbers, compact))
    print(json.dumps({"binary": args.binary.name, "cases": rows}, indent=2))
