"""Measure direct and deferred copies of the same channel operation."""

import argparse
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from bench import time_requests
from listener import Client, encode, frame, join, listener, poll
from workers import answer, connecting, event, join_request, joining, running, until, waiting_handshake


def heartbeat(client, i):
    client.send([None, str(i), "phoenix", "heartbeat", {}])
    answer(client, str(i))


def measure(binary, samples, join_samples=0):
    with listener(binary, BLOOD_SOCKET_TOKEN="", BLOOD_WORK_TIMEOUT_MS="45000", BLOOD_WORK_CONNECTS="0") as (port, process):
        with Client(port, "reader") as reader:
            join(reader)
            for mode in ("direct", "lookup", "lookup", "direct"):
                def request(i):
                    reader.send(event(str(i), kind=mode))
                    answer(reader, str(i), "reader")

                yield {"operation": mode, "busy": False, **time_requests(request, samples, process.pid, include_workers=True)}
            with Client(port, "other") as other:
                join(other, topic="room:elsewhere")
                reader.send(event("blocked", delay=40000))
                running(port)

                def pulse(i):
                    heartbeat(reader, i)

                def independent(i):
                    other.send(event(str(i), topic="room:elsewhere"))
                    answer(other, str(i), "other")

                for name, operation in (("heartbeat", pulse), ("lookup", independent)):
                    yield {"operation": name, "busy": True, **time_requests(operation, samples, process.pid, include_workers=True)}
                running(port)
        until(port, lambda sample: sample["pending"] == 0)
        if not join_samples:
            return
        with Client(port, "reader") as reader:
            for mode in ("fast", "slow", "slow", "fast"):
                topic = "room:" + mode

                def lifecycle(i):
                    ref = str(i)
                    reader.send([ref, ref, topic, "phx_join", {"label": ref}])
                    answer(reader, ref, "reader")
                    assert reader.receive()[:4] == [ref, None, topic, "presence_state"]
                    reader.send([ref, ref, topic, "phx_leave", {}])
                    answer(reader, ref)
                    assert reader.receive()[:4] == [ref, ref, topic, "phx_close"]

                result = time_requests(lifecycle, join_samples, process.pid, include_workers=True)
                result["cycles_per_second"] = result.pop("roundtrips_per_second")
                yield {"operation": "join_leave_" + mode, "busy": False, "roundtrips": 2, **result}
            reader.send(join_request("blocked", 40000))
            joining(port)
            yield {"operation": "heartbeat", "busy": True, "background": "pending_join",
                   **time_requests(lambda i: heartbeat(reader, i), join_samples, process.pid, include_workers=True)}
            joining(port)
        until(port, lambda sample: sample["pending"] == 0)


def measure_connects(binary, samples):
    if not samples:
        return
    # Each pass uses a fresh listener. Long-poll tokens remain active until
    # expiry, so cap this case below the default session and peer limits.
    for mode in ("local", "worker", "worker", "local"):
        with listener(binary, BLOOD_SOCKET_TOKEN="", BLOOD_WORK_TIMEOUT_MS="45000",
                      BLOOD_WORK_CONNECTS="1" if mode == "worker" else "0") as (port, process):
            def upgrade(_):
                with Client(port, "reader"):
                    pass

            def token(_):
                status, key, messages = poll(port, "name=reader")
                assert status == 410 and len(key) == 32 and not messages

            if mode == "worker":
                with Client(port, "reader") as reader, waiting_handshake(port, "longpoll", delay=40000):
                    connecting(port)
                    yield {"operation": "heartbeat", "busy": True, "background": "pending_connect",
                           **time_requests(lambda i: heartbeat(reader, i), samples, process.pid, include_workers=True)}
                    connecting(port)
                until(port, lambda s: s["pending"] == 0)
            for transport, operation in (("websocket", upgrade), ("longpoll", token)):
                yield {"operation": "connect_" + mode, "busy": False, "transport": transport,
                       **time_requests(operation, samples, process.pid, include_workers=True)}


def measure_input(binary, samples):
    if not samples:
        return
    for mode in ("decoded", "compact", "compact", "decoded"):
        limit = "1048576" if mode == "compact" else "0"
        with listener(binary, BLOOD_SOCKET_TOKEN="", BLOOD_WORK_CONNECTS="0",
                      BLOOD_WORK_INPUT_BYTES=limit) as (port, process):
            with Client(port, "reader") as client:
                join(client)
                for count in (0, 4096):
                    packet = event("request")
                    packet[4]["items"] = [0] * count
                    payload = encode(packet)
                    # Encode and independently mask each request outside the
                    # timed region. time_requests runs 12 warmups.
                    frames = iter([frame(payload) for _ in range(samples + 12)])

                    def lookup(_):
                        client.sock.sendall(next(frames))
                        answer(client, "request", "reader")

                    yield {"operation": "lookup_input", "representation": mode, "busy": False,
                           "items": count, "frame_bytes": len(payload),
                           **time_requests(lookup, samples, process.pid, include_workers=True)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--samples", type=int, default=250)
    parser.add_argument("--join-samples", type=int, default=0)
    parser.add_argument("--connect-samples", type=int, default=0)
    parser.add_argument("--input-samples", type=int, default=0)
    parser.add_argument("--timings", action="store_true", help="collect worker callback timings on the listener")
    args = parser.parse_args()
    if args.samples < 1 or args.join_samples < 0:
        parser.error("samples must be positive and join-samples nonnegative")
    if not 0 <= args.connect_samples <= 1000:
        parser.error("connect-samples must be in 0 through 1000")
    if not 0 <= args.input_samples <= 1000:
        parser.error("input-samples must be in 0 through 1000")
    # Collect on the same request paths without adding a reporter or
    # fetching snapshots in the timed region.
    os.environ["BLOOD_WORK_TIMINGS"] = "1" if args.timings else "0"
    print(json.dumps({
        "binary": args.binary.name,
        "worker_timings": args.timings,
        "BLOOD_THREADS": os.environ.get("BLOOD_THREADS", "runtime default"),
        "driver": "Sequential loopback, 12 warmups, two workers, direct and deferred JSON replies",
        "cases": [
            *measure(args.binary, args.samples, args.join_samples),
            *measure_connects(args.binary, args.connect_samples),
            *measure_input(args.binary, args.input_samples),
        ],
    }, indent=2))
