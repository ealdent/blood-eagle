"""Check long-poll output limits independently from the POST batch budget."""

import base64
import json
import sys

sys.dont_write_bytecode = True
from deflate import binary_echo
from listener import Client, TOPIC, assert_reply, http_request, join, listener, poll


def page(port, token, *, maximum=512, packets=2):
    status, data, headers = http_request(port, "/socket/longpoll?vsn=2.0.0&token=" + token)
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert len(data) <= maximum, len(data)
    envelope = json.loads(data)
    assert envelope["status"] == 200 and envelope["token"] == token
    assert 0 < len(envelope["messages"]) <= packets
    return [json.loads(m) if isinstance(m, str) else base64.b64decode(m["binary"])
            for m in envelope["messages"]]


def verify(binary):
    settings = dict(BLOOD_POLL_REPLY_PACKETS="2", BLOOD_POLL_REPLY_BYTES="512", BLOOD_POLL_SESSIONS="1")
    with listener(binary, **settings) as (port, _), Client(port, "witness") as witness:
        status, token, _ = poll(port, "name=reader")
        assert status == 410 and token
        session = "token=" + token
        beats = [[None, str(i), "phoenix", "heartbeat", {}] for i in range(11)]
        assert poll(port, session, *beats)[0] == 200
        responses = [page(port, token) for _ in range(6)]
        assert [len(items) for items in responses] == [2, 2, 2, 2, 2, 1]
        for sent, received in zip(beats, sum(responses, []), strict=True):
            assert_reply(received, sent[1])

        assert poll(port, session, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
        reply, state = page(port, token)
        assert_reply(reply, "1")
        assert "reader" in state[4]
        assert set(join(witness)) == {"reader", "witness"}
        assert "witness" in page(port, token)[0][4]["joins"]

        # POST admits all three frames at once. Each reply must fit the
        # JSON body limit after base64 expansion. Neither pair fits.
        echoes = [binary_echo(bytes([i]) * (210 + i)) for i in range(3)]
        assert poll(port, session, *(request for request, _ in echoes))[0] == 200
        for _, expected in echoes:
            assert page(port, token) == [expected]

        # A small acknowledgement precedes an indivisible broadcast.
        # A second reader still receives the broadcast and exact leave.
        body = {"body": '😃"\\' * 120}
        assert poll(port, session, ["1", "large", TOPIC, "message", body])[0] == 200
        reply, = page(port, token)
        assert_reply(reply, "large")
        assert poll(port, session) == (500, "", [])
        assert poll(port, session) == (410, "", [])
        assert witness.receive()[4]["body"] == body["body"]
        assert "reader" in witness.receive()[4]["leaves"]
        assert poll(port, "name=replacement")[0] == 410
        witness.send(beats[0])
        assert_reply(witness.receive(), beats[0][1])
    print("Long-poll GET pages kept FIFO replies, bounded binary encoding and isolated overload.")


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
