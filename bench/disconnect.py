"""Measure the work held by a disconnected reader in the one-worker catalog."""
import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
from statistics import median
import struct
import sys
import tempfile
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tests"))
import listener as web


def measure(mode, close, delay):
    web.MODE = mode
    with tempfile.TemporaryFile(mode="w+") as log:
        with web.listener(log, delay=delay, BLOOD_WORKERS="1", BLOOD_MAX_IN_FLIGHT="2",
                          BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="4000", BLOOD_TRACE="lifecycle") as port:
            with closing(HTTPConnection(web.HOST, port, timeout=5)) as other:
                other.connect()
                with socket.create_connection((web.HOST, port), timeout=5) as slow:
                    slow.sendall(b"GET /api/books/42 HTTP/1.1\r\nHost: localhost\r\n\r\n")
                    web.wait_for_dispatch(log)
                    other.request("GET", "/api/books/7")
                    if close == "reset":
                        slow.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    start = perf_counter_ns()
                result = other.getresponse()
                payload = result.read()
                elapsed = perf_counter_ns() - start
                if result.status != 200 or json.loads(payload) != {"id": 7, "title": "The Secret Garden"}:
                    raise ValueError("unexpected independent response")
        events = web.read_events(log)
        if len(events) != 2 or [e["request_id"] for e in events] != [1, 2]:
            raise ValueError(f"expected one running lookup followed by one reply, got {events}")
        first, second = events
        if second["status"] != 200 or second["stage"] != "render":
            raise ValueError("unrelated lookup failed")
        return dict(mode=mode, close=close, elapsed_ns=elapsed,
                    abandoned_status=first["status"], abandoned_stage=first["stage"],
                    abandoned_ns=first["elapsed_ns"], other_delay_ms=second["worker_delay_ms"])


def check(data):
    samples = data["samples"]
    if len(samples) != data["pairs"] * 4 or not samples:
        raise ValueError("incomplete report")
    rows = []
    for close in ["reset", "ordinary"]:
        for mode in ["serve", "linked"]:
            group = [s for s in samples if s["mode"] == mode and s["close"] == close]
            if sorted(s["pair"] for s in group) != list(range(1, data["pairs"] + 1)):
                raise ValueError("missing or duplicate pair")
            hits = 0
            for sample in group:
                state = sample["abandoned_status"], sample["abandoned_stage"]
                if state == (499, "catalog.cancelled") and mode == "linked":
                    hits += 1
                elif state != (200, "render"):
                    raise ValueError(f"unexpected first result {state}")
                if min(sample["elapsed_ns"], sample["abandoned_ns"]) <= 0:
                    raise ValueError("missing timing")
            rows.append(dict(close=close, mode=mode, cancelled=hits,
                             median_ms=median(s["elapsed_ns"] for s in group) / 1_000_000,
                             median_other_delay_ms=median(s["other_delay_ms"] for s in group)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=ROOT / "build/catalog")
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--delay-ms", type=int, default=200)
    parser.add_argument("--check", type=Path, help="validate an existing report and print its summary")
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check(json.loads(args.check.read_text())), indent=2))
        return
    if not 1 <= args.pairs <= 500 or not 1 <= args.delay_ms <= 3000:
        parser.error("choose 1–500 pairs and a delay of 1–3000 ms")
    web.BINARY = str(args.catalog.resolve())
    data = dict(sha256=sha256(args.catalog.read_bytes()).hexdigest(), pairs=args.pairs,
                delay_ms=args.delay_ms, workers=1, max_in_flight=2, samples=[])
    for i in range(args.pairs):
        for close in ["reset", "ordinary"]:
            modes = ["serve", "linked"]
            if (i + int(close == "reset")) % 2:
                modes.reverse()
            for mode in modes:
                data["samples"].append(dict(pair=i + 1, **measure(mode, close, args.delay_ms)))
    data["summary"] = check(data)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
