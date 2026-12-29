"""Exercise raw WebSocket control events, bounded probes and cleanup."""

import struct
import sys

sys.dont_write_bytecode = True
from deflate import DeflateClient, compress
from listener import Client, TOPIC, assert_reply, encode, frame, http_request, join, listener, poll


def beat(ref):
    return [None, ref, "phoenix", "heartbeat", {}]


def probe(client, sequence):
    packet = client.receive(9)
    assert packet == struct.pack(">I", sequence), packet
    return packet


def check_control_hooks(binary):
    with listener(binary) as (port, _), Client(port, "default") as client:
        client.send(b"close", 9)
        assert client.receive(10) == b"close"
        client.send(b"close", 10)
        client.send(beat("default"))
        assert_reply(client.receive(), "default")

    with listener(binary, BLOOD_WS_CONTROLS="1") as (port, _):
        for opcode in (9, 10):
            with Client(port, "control") as client:
                for payload in (b"", bytes(range(125)), b"\xff\xfe\x00"):
                    client.send(payload, 9)
                    assert client.receive(10) == payload
                client.send(b"close", opcode)
                if opcode == 9:
                    assert client.receive(10) == b"close"
                assert client.receive(8) == struct.pack(">H", 1008)


def check_compressed(binary, settings):
    with listener(binary, **settings, BLOOD_DEFLATE="1", BLOOD_WS_CONTROLS="1") as (port, _):
        with DeflateClient(port, "compressed") as client:
            packet = compress(encode(beat("fragment")))
            client.sock.sendall(frame(packet[:4], 65, fin=False))
            body = probe(client, 1)
            assert not client.compressed
            # An uncompressed Pong may interrupt a compressed message.
            client.sock.sendall(frame(body, 10) + frame(b"\xff", 9) + frame(packet[4:], 0))
            assert client.receive(10) == b"\xff" and not client.compressed
            assert_reply(client.receive(), "fragment")
            client.send(probe(client, 2), 10)
            client.send(beat("healthy"))
            assert_reply(client.receive(), "healthy")


def check_lost_peer(binary, settings):
    with listener(binary, **settings) as (port, _):
        status, token, _ = poll(port, "name=observer")
        assert status == 410 and token
        session = "token=" + token
        assert poll(port, session, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
        reply, state = poll(port, session)[2]
        assert_reply(reply, "1")
        assert set(state[4]) == {"observer"}
        with Client(port, "sleepy") as sleepy:
            assert set(join(sleepy)) == {"observer", "sleepy"}
            entered, = poll(port, session)[2]
            record = entered[4]["joins"]["sleepy"]
            first = probe(sleepy, 1)
            sleepy.send(first, 10)
            probe(sleepy, 2)
            # Stale Pong, client Ping and normal data cannot satisfy probe 2.
            sleepy.sock.sendall(frame(first, 10) + frame(b"alive", 9) + frame(beat("late")))
            assert sleepy.receive(10) == b"alive"
            assert_reply(sleepy.receive(), "late")
            assert http_request(port, "/health")[:2] == (200, b"ok")
            assert poll(port, session, beat("independent"))[0] == 200
            healthy, = poll(port, session)[2]
            assert_reply(healthy, "independent")
            assert sleepy.receive(8) == struct.pack(">H", 1001)
        departed, = poll(port, session)[2]
        assert departed[3] == "presence_diff" and departed[4]["leaves"] == {"sleepy": record}
        with Client(port, "sleepy") as fresh:
            current = join(fresh)
            assert current["sleepy"] != record
            assert set(current) == {"observer", "sleepy"}


def verify(binary):
    settings = dict(BLOOD_WS_PING_MS="400", BLOOD_WS_PONG_MS="1400")
    check_control_hooks(binary)
    check_compressed(binary, settings)
    check_lost_peer(binary, settings)
    with listener(binary, **settings) as (port, process), Client(port, "drain") as client:
        probe(client, 1)
        process.terminate()
        assert client.receive(8) == struct.pack(">H", 1001)
        assert process.wait(timeout=5) == 0
    print("WebSocket Ping and Pong hooks, probe deadlines, fragmented compression, Presence cleanup and drain passed.")


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
