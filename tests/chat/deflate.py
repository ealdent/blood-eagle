"""Cross-check Blood's opt-in RFC 7692 transport with Python's independent zlib."""

import json
import os
import struct
import sys
import zlib

sys.dont_write_bytecode = True
from listener import Client, TOPIC, assert_reply, encode, frame, join, listener


OFFER = "permessage-deflate; client_max_window_bits"
ACCEPT = "permessage-deflate; server_no_context_takeover; client_no_context_takeover"
SUFFIX = b"\x00\x00\xff\xff"


def compress(data, *, final=False):
    codec = zlib.compressobj(wbits=-15)
    if final:
        return codec.compress(data) + codec.flush(zlib.Z_FINISH) + b"\x00"
    result = codec.compress(data) + codec.flush(zlib.Z_SYNC_FLUSH)
    assert result.endswith(SUFFIX)
    return result[:-4]


class DeflateClient(Client):
    def __init__(self, port, name, *, enabled=True, **options):
        super().__init__(port, name, extensions=OFFER, **options)
        assert self.extensions == (ACCEPT if enabled else None), self.extensions

    def receive(self, expected=1):
        two = self.incoming.read(2)
        assert len(two) == 2, "connection closed before frame"
        flags, size = two
        self.compressed = bool(flags & 64)
        assert flags & ~64 == expected | 128 and size < 128, (flags, size)
        if size == 126:
            size = struct.unpack(">H", self.incoming.read(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", self.incoming.read(8))[0]
        raw = self.incoming.read(size)
        self.wire_bytes = size
        assert len(raw) == size
        if self.compressed:
            assert expected in (1, 2)
            codec = zlib.decompressobj(wbits=-15)
            raw = codec.decompress(raw + SUFFIX, 65537)
            assert len(raw) <= 65536 and not codec.unconsumed_tail
            if codec.eof:  # RFC 7692 §7.2.3.4, BFINAL=1
                assert codec.unused_data == b"\x00" + SUFFIX
        return json.loads(raw) if expected == 1 else raw


def binary_echo(payload):
    query = bytes([0, 1, 1, len(TOPIC), 4]) + b"15" + TOPIC.encode() + b"echo" + payload
    reply = bytes([1, 1, 1, len(TOPIC), 2]) + b"15" + TOPIC.encode() + b"ok" + payload
    return query, reply


def check_close(client, packet, code):
    client.sock.sendall(packet)
    got = client.receive(8)
    assert got[:2] == struct.pack(">H", code), (code, got)


def check_negotiation(port):
    with Client(port, "window", extensions='unrelated, permessage-deflate; server_max_window_bits="15"') as client:
        assert client.extensions == ACCEPT + "; server_max_window_bits=15"
    for extension in (
        "permessage-deflate; server_max_window_bits=14",
        "permessage-deflate; client_max_window_bits=06",
        "permessage-deflate; client_max_window_bits; client_max_window_bits",
        "permessage-deflate; unrecognized",
        "permessage-deflate\r\nSec-WebSocket-Extensions: permessage-deflate",
        "x" * 2048 + ", permessage-deflate",
        "unknown",
    ):
        with Client(port, "decline", extensions=extension) as client:
            assert client.extensions is None
            check_close(client, frame(b"\x00", 65), 1002)
    with Client(port, "bad!", status=403, extensions=OFFER) as denied:
        assert denied.extensions is None


def check_echo(port):
    heartbeat = encode([None, "1", "phoenix", "heartbeat", {}])
    with DeflateClient(port, "ada", prefix=frame(compress(heartbeat), 65)) as a:
        assert_reply(a.receive(), "1")
        assert not a.compressed
        assert set(join(a)) == {"ada"}
        with Client(port, "bob") as b:
            assert set(join(b)) == {"ada", "bob"}
            assert "bob" in a.receive()[4]["joins"]
            text = "Compress 🌱" * 120
            payload = encode(["1", "2", TOPIC, "message", {"body": text}])
            packed = compress(payload)
            first = frame(packed[:2], 65, fin=False)
            a.sock.sendall(first[:3])
            a.sock.sendall(first[3:] + frame(b"ping", 9) + frame(packed[2:], 0))
            assert a.receive(10) == b"ping" and not a.compressed
            assert_reply(a.receive(), "2")
            assert not a.compressed
            expected = [None, None, TOPIC, "message", {"body": text, "author": "ada"}]
            assert a.receive() == b.receive() == expected
            assert a.compressed and a.wire_bytes < len(payload) // 2
            # A plain sender broadcasts to the same negotiated subscriber.
            b.send(payload)
            assert_reply(b.receive(), "2")
            expected[4]["author"] = "bob"
            assert a.receive() == b.receive() == expected
            assert a.compressed

            data = b"\xff\x00\x10" * 12000
            query, response = binary_echo(data)
            # BFINAL=1, ordinary sync flush and plain frames can alternate.
            a.sock.sendall(frame(compress(query, final=True), 66) + frame(compress(query), 66) +
                           frame(query, 2))
            for _ in range(3):
                assert a.receive(2) == response and a.compressed
            # Incompressible data stays in ordinary frames.
            query, response = binary_echo(os.urandom(3000))
            a.send(query, 2)
            assert a.receive(2) == response and not a.compressed

            # More than the per-turn compressed frame budget must drain.
            a.sock.sendall(b"".join(frame(compress(heartbeat), 65) for _ in range(37)))
            for _ in range(37):
                assert_reply(a.receive(), "1")


def check_rejections(port):
    for packet, code in [
        (frame(b"bad", 73), 1002),  # control flags
        (frame(b"bad", 97), 1002),  # RSV2
        (frame(b"", 65, fin=False) + frame(b"", 64), 1002),
        (frame(b"", 65, fin=False) + frame(b"", 65), 1002),
        (frame(b"", 65), 1007),
        (frame(b"\x07", 65), 1007),  # invalid DEFLATE block type
        (frame(compress(b"\xff"), 65), 1007),  # invalid text after expansion
        (frame(compress(b"x" * 65537), 66), 1009),
        (frame(b"\x00\x00\x00\xff\xff" * 140 + b"\x00", 65), 1008),
        (frame(b"\x00" * 40000, 66, fin=False) + frame(b"\x00" * 30000, 0)[:4], 1009),
    ]:
        with DeflateClient(port, "invalid") as client:
            check_close(client, packet, code)


def check_frame_sizes(binary):
    payload = encode([None, "wire", "phoenix", "heartbeat", {"body": "x" * 4096}])
    packed = compress(payload)
    cap = len(packed) - 1
    assert 1 < cap < 125
    with listener(binary, BLOOD_DEFLATE="1", BLOOD_WS_FRAME_BYTES=str(cap)) as (port, _):
        with DeflateClient(port, "split") as client:
            client.sock.sendall(frame(packed[:cap], 65, fin=False) + frame(packed[cap:], 0))
            assert_reply(client.receive(), "wire")
        for oversized in (frame(packed, 65)[:2], frame(b"", 65, fin=False) + frame(packed, 0)[:2],
                          frame(payload)[:4]):
            with DeflateClient(port, "large") as client:
                check_close(client, oversized, 1009)


def main(binary):
    check_frame_sizes(binary)
    with listener(binary, BLOOD_DEFLATE="0") as (port, _):
        with Client(port, "default", extensions=OFFER) as client:
            assert client.extensions is None
            check_close(client, frame(b"\x00", 65), 1002)
    with listener(binary, BLOOD_DEFLATE="1") as (port, _):
        check_negotiation(port)
        check_echo(port)
        check_rejections(port)
    with listener(binary, BLOOD_DEFLATE="2") as (port, _):
        with DeflateClient(port, "receive") as client:
            join(client)
            query, response = binary_echo(b"\x80" * 2000)
            client.send(compress(query), 66)
            assert client.receive(2) == response and not client.compressed
    print("WebSocket deflate negotiated independent messages and bounded compressed, expanded and fragmented input.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
