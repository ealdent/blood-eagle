"""Measure the time to clear expired requests parked behind one slow book."""

import argparse
from contextlib import closing, ExitStack
from http.client import HTTPConnection
import json
from pathlib import Path
import resource
import select
from statistics import median
import sys
import tempfile
from time import perf_counter_ns

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import listener


def child_cpu_ms():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return 1000 * (usage.ru_utime + usage.ru_stime)


def trial(binary, mode, waiting, delay):
    listener.BINARY = str(binary.resolve())
    listener.MODE = mode
    started = child_cpu_ms()
    with tempfile.TemporaryFile(mode="w+") as log:
        with listener.listener(
                log, delay=delay, BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT=str(waiting + 4),
                BLOOD_PER_BOOK_WORKERS="1", BLOOD_PER_BOOK_MAX_IN_FLIGHT=str(waiting + 1),
                BLOOD_DELAY_ID="42", BLOOD_TIMEOUT_MS="3000", BLOOD_MAX_WORKER_DELAY_MS=str(delay // 2),
                BLOOD_TRACE="lifecycle") as port, ExitStack() as group:
            # Establish all TCP connections before the slow handler starts.
            peers = [group.enter_context(closing(HTTPConnection(listener.HOST, port, timeout=5)))
                     for _ in range(waiting + 1)]
            for peer in peers:
                peer.connect()
            follow = group.enter_context(closing(HTTPConnection(listener.HOST, port, timeout=5)))
            follow.connect()
            start = perf_counter_ns()
            peers[0].request("GET", "/api/books/42")
            listener.wait_for_dispatch(log)
            for peer in peers[1:]:
                peer.request("GET", "/api/books/42")
            submitted = perf_counter_ns()
            probe = listener.get(port, "/api/books/7", 200)
            offered = perf_counter_ns()
            assert probe.getheader("X-Request-Id") == "2"
            assert (offered - start) / 1e6 < delay / 2, "setup consumed half the requested delay"
            # Observe readability on all sockets before parsing any replies.
            # A single poll can surface many replies at once.
            poll = select.poll()
            for peer in peers:
                poll.register(peer.sock, select.POLLIN)
            arrived = {}
            front = peers[0].sock.fileno()
            extra = follow.sock.fileno()
            sent = None
            pending = 0
            while len(arrived) < len(peers) + 1:
                ready = poll.poll(5000)
                now = perf_counter_ns()
                assert ready, (mode, len(arrived))
                for fd, flags in ready:
                    assert flags & select.POLLIN, flags
                    arrived[fd] = now
                    poll.unregister(fd)
                # Send one unrelated request at the first chance after the
                # slow reply. The server may already have cleared part of
                # this queue by the time the client runs.
                if front in arrived and sent is None:
                    pending = len(peers) - len(arrived)
                    sent = perf_counter_ns()
                    follow.request("GET", "/api/books/7")
                    poll.register(extra, select.POLLIN)
            first = arrived[front]
            follow_ms = (arrived.pop(extra) - sent) / 1e6
            response = follow.getresponse()
            assert response.status == 200 and response.getheader("X-Request-Id") == "3"
            response.read()
            last = max(arrived.values())
            for i, peer in enumerate(peers):
                reply = peer.getresponse()
                reply.read()
                if i:
                    assert reply.status == 503 and reply.getheader("Cache-Control") == "no-store"
                    assert reply.getheader("Retry-After") == "1" and reply.getheader("X-Request-Id") is None
                else:
                    assert reply.status == 200 and reply.getheader("X-Request-Id") == "1"
            assert listener.get(port, "/health", 200).getheader("X-Request-Id") == "4"
        assert [e["request_id"] for e in listener.read_events(log)] == [2, 1, 3, 4]
    return {
        "drain_ms": (last - first) / 1e6,
        "unrelated_ms": (offered - submitted) / 1e6,
        "slow_ms": (first - start) / 1e6,
        "follow_ms": follow_ms,
        "unread_when_sent": pending,
        "server_cpu_ms": round(child_cpu_ms() - started, 4),
    }


def run(args):
    binaries = {"before": args.before, "after": args.after}
    report = {"waiting": args.waiting, "delay_ms": args.delay, "limit_ms": args.delay // 2,
              "rounds": args.rounds, "modes": {}}
    for mode in ("serve", "linked"):
        samples = {name: [] for name in binaries}
        for index in range(args.rounds):
            order = list(binaries) if index % 2 == 0 else list(reversed(binaries))
            for name in order:
                samples[name].append(trial(binaries[name], mode, args.waiting, args.delay))
        centers = {k: {stat: median(row[stat] for row in rows) for stat in rows[0]} for k, rows in samples.items()}
        report["modes"][mode] = {"medians": centers, "samples": samples}
        print(mode, centers, file=sys.stderr, flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--waiting", type=int, default=128)
    parser.add_argument("--delay", type=int, default=400)
    parser.add_argument("--rounds", type=int, default=8)
    args = parser.parse_args()
    if args.rounds < 1 or not 1 <= args.waiting <= 512 or not 100 <= args.delay <= 2000:
        parser.error("choose positive rounds, 1..512 waiting sockets and 100..2000 ms delay")
    print(json.dumps(run(args), indent=2))
