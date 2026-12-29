"""Shared poll output, transport parity and mixed-codec broadcast costs."""

import argparse
import base64
from contextlib import ExitStack, contextmanager
import http.client
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from bench import WARMUPS, time_requests
from listener import Client, HOST, TOPIC, assert_reply, encode, frame, join, listener
from retention import memory

PUBLIC = {"author": "sender"}
TAG = "tagged"
BLOB = bytes(range(256)) * 64
QUOTED = '"\\\n' * 600
SHAPES = {"small": "a" * 32, "plain": "a" * 1800, "quoted": QUOTED,
          "binary": BLOB, "mixed": BLOB}
VERSIONS = {"legacy": "1.0.0", "v2": "2.0.0", "compact": "3.0.0"}


def binary_wire(data, ref=None):
    topic = TOPIC.encode()
    if ref:
        return bytes([0, len(ref), len(topic), len(TAG)]) + ref.encode() + topic + TAG.encode() + data
    return bytes([2, len(topic), len("attachment")]) + topic + b"attachment" + data


def publish(data):
    if isinstance(data, bytes):
        header = bytes([0, 1, 1, len(TOPIC), len("attachment")])
        return frame(header + b"12" + TOPIC.encode() + b"attachment" + data, opcode=2)
    return frame(["1", "2", TOPIC, "message", {"body": data}])


def echo(sender, data):
    assert_reply(sender.receive(), "2")
    if isinstance(data, bytes):
        assert sender.receive(2) == binary_wire(data)
    else:
        assert sender.receive() == [None, None, TOPIC, "message", dict(PUBLIC, body=data)]


class Reader:
    """A poll token and its HTTP/1.1 connection. The token must never be shared."""

    def __init__(self, stack, port, index, codec, delivery=None):
        self.name, self.ref = f"reader{index}", str(10 + index)
        self.codec, self.delivery = codec, delivery
        self.connection = http.client.HTTPConnection(HOST, port, timeout=8)
        stack.callback(self.connection.close)
        self.path = f"/socket/longpoll?vsn={VERSIONS[codec]}&name={self.name}"
        self.begin()
        opened = json.loads(self.read())
        assert opened["status"] == 410 and opened["token"]
        self.token = opened["token"]
        self.path += "&token=" + self.token
        values = {"delivery": delivery} if delivery else {}
        if codec == "legacy":
            request = {"ref": self.ref, "topic": TOPIC, "event": "phx_join", "payload": values}
        elif codec == "compact":
            request = {"j": self.ref, "r": self.ref, "t": TOPIC, "e": "phx_join", "p": values}
        else:
            request = [self.ref, self.ref, TOPIC, "phx_join", values]
        self.post(request)

    def post(self, message):
        self.connection.request("POST", self.path, body=encode(message),
                                headers={"Content-Type": "application/x-ndjson"})
        assert json.loads(self.read())["status"] == 200

    def begin(self):
        self.connection.request("GET", self.path)

    def read(self):
        response = self.connection.getresponse()
        body = response.read()
        assert response.status == 200 and response.getheader("Cache-Control") == "no-store"
        return body

    def messages(self, body):
        page = json.loads(body)
        assert page["status"] == 200 and page["token"] == self.token
        frames = page["messages"]
        assert frames
        if self.codec == "legacy":
            return [m["event"] for m in frames]
        if self.codec == "compact":
            return [json.loads(m)["e"] for m in frames]
        return [json.loads(m)[3] if isinstance(m, str) else "attachment" for m in frames]

    def expected(self, data):
        binary = isinstance(data, bytes)
        if self.delivery == "muted" or binary and self.codec == "legacy":
            return None
        event = "attachment" if binary else "message"
        payload = data if binary else dict(PUBLIC, body=data)
        ref = None
        if self.delivery == TAG:
            ref, event = self.ref, TAG
            if not binary:
                payload = {"reader": self.name, "post": payload}
        if self.codec == "compact":
            if binary:
                payload = base64.b64encode(data).decode()
            return {"j": ref, "r": None, "t": TOPIC, "e": event, "p": payload}
        if self.codec == "legacy":
            return {"topic": TOPIC, "ref": None, "event": event, "payload": payload}
        if binary:
            return {"binary": base64.b64encode(binary_wire(data, ref)).decode()}
        return [ref, None, TOPIC, event, payload]

    def barrier(self):
        if self.codec == "legacy":
            return {"topic": TOPIC, "ref": None, "event": "typing", "payload": PUBLIC}
        if self.codec == "compact":
            return {"j": None, "r": None, "t": TOPIC, "e": "typing", "p": PUBLIC}
        return [None, None, TOPIC, "typing", PUBLIC]

    def page(self):
        raw = self.read()
        names = self.messages(raw)
        frames = json.loads(raw)["messages"]
        return names, [json.loads(m) if isinstance(m, str) else m for m in frames]


@contextmanager
def room(binary, budget, modes):
    versions = {codec for codec, _ in modes}
    with ExitStack() as stack:
        port, process = stack.enter_context(listener(
            binary, BLOOD_POLL_SHARED_BYTES=str(budget), BLOOD_HTTP_REQUESTS="1000000",
            BLOOD_LEGACY_JSON=str(int("legacy" in versions)), BLOOD_CHAT_CODEC=str(int("compact" in versions))))
        sender = stack.enter_context(Client(port, "sender"))
        join(sender)
        readers = []
        for index, (codec, delivery) in enumerate(modes):
            reader = Reader(stack, port, index, codec, delivery)
            assert reader.name in sender.receive()[4]["joins"]
            readers.append(reader)
        assert len({r.token for r in readers}) == len(readers)
        for index, reader in enumerate(readers):
            reader.begin()
            assert reader.messages(reader.read()) == (
                ["phx_reply", "presence_state"] + ["presence_diff"] * (len(readers) - index - 1))
        yield sender, readers, process.pid


def check(binary):
    modes = [("v2", None), ("compact", None)] * 2 + [
        ("v2", TAG), ("compact", TAG), ("v2", "muted"), ("legacy", None)]
    for budget in (0, 65536):
        with room(binary, budget, modes) as (sender, readers, _):
            sender.send(["4", "4", "room:other", "phx_join", {"delivery": "missing"}])
            assert_reply(sender.receive(), "4", "error")
            sender.send(["1", "5", TOPIC, "attachment", {}])
            assert_reply(sender.receive(), "5", "error")
            sender.sock.sendall(publish(BLOB + b"!"))
            assert_reply(sender.receive(), "2", "error")
            for data in (QUOTED + "🌱", BLOB, "tiny", BLOB[::-1]):
                # A private reply can share a page with the next public
                # packet or complete a separate GET first.
                private = readers[0]
                private.post([None, "pw", "phoenix", "heartbeat", {}])
                for reader in readers:
                    reader.begin()
                sender.sock.sendall(publish(data) + frame(["1", "3", TOPIC, "typing", {}]))
                echo(sender, data)
                for reader in readers:
                    expected = reader.expected(data)
                    events = []
                    for _ in range(3):
                        names, frames = reader.page()
                        events.extend(frames)
                        if names[-1] == "typing":
                            break
                        reader.begin()
                    else:
                        raise AssertionError("missing broadcast_from barrier")
                    if reader is private:
                        assert_reply(events.pop(0), "pw")
                    # No tagged replacements or private replies in another mailbox.
                    assert events.pop() == reader.barrier()
                    assert events == ([] if expected is None else [expected]), reader.name
    print("V1, V2, compact, intercepted and muted poll deliveries match with shared output off and on")


def footprint(pid):
    try:
        return memory(pid)
    except OSError:
        return None


def measure(binary, budget, shape, count, samples):
    modes = [("compact" if shape == "mixed" and i % 2 == 0 else "v2", None)
             for i in range(count)]
    data = SHAPES[shape]
    # Include HTTP request production and wire validation. Pre-mask WS frames
    # and compare exact pages after the first full decode during warm-up.
    packets = iter([publish(data) for _ in range(samples + WARMUPS)])
    with room(binary, budget, modes) as (sender, readers, pid):
        canonical = {}

        def operation(_):
            for reader in readers:
                reader.begin()
            sender.sock.sendall(next(packets))
            echo(sender, data)
            for reader in readers:
                if reader in canonical:
                    assert reader.read() == canonical[reader]
                else:
                    raw = reader.read()
                    assert len(reader.messages(raw)) == 1
                    item, = json.loads(raw)["messages"]
                    assert (json.loads(item) if isinstance(item, str) else item) == reader.expected(data)
                    canonical[reader] = raw

        footprint_before = footprint(pid)
        result = time_requests(operation, samples, pid)
        return dict(result, before=footprint_before, after=footprint(pid),
                    bytes_per_round=sum(map(len, canonical.values())),
                    shape=shape, readers=count, budget=budget, binary=Path(binary).name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--baseline", help="optional previous chat release (text events only)")
    parser.add_argument("--samples", type=int, default=0, help="run timings instead of wire checks")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--shapes", default=",".join(SHAPES))
    parser.add_argument("--readers", default="1,8,32")
    args = parser.parse_args()
    if args.samples == 0:
        return check(args.binary)
    counts = [int(n) for n in args.readers.split(",")]
    shapes = args.shapes.split(",")
    if min(counts) < 1 or max(counts) > 64 or not set(shapes) <= SHAPES.keys():
        parser.error("choose 1..64 readers and known shapes")
    if args.rounds < 1 or args.samples < 1:
        parser.error("positive number of rounds and samples required")
    results = []
    for i in range(args.rounds):
        for shape in shapes:
            for n in counts:
                runs = [(args.binary, 0), (args.binary, 65536)]
                if args.baseline and isinstance(SHAPES[shape], str):
                    runs.insert(0, (args.baseline, 0))
                if i % 2:
                    runs.reverse()
                for binary, budget in runs:
                    result = measure(binary, budget, shape, n, args.samples)
                    results.append(dict(result, round=i + 1))
    print(json.dumps({
        "driver": "One WebSocket publish, its reply and echo, one GET per long-poll reader",
        "warmups": WARMUPS, "client_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "measurements": results,
    }, indent=2))


if __name__ == "__main__":
    main()
