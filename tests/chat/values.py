"""Verify structural input limits across both Phoenix transports."""

import sys

sys.dont_write_bytecode = True
from deflate import DeflateClient, binary_echo, check_close, compress
from listener import Client, TOPIC, assert_reply, encode, frame, listener, poll


def verify(binary):
    with listener(binary, BLOOD_JSON_VALUES="10", BLOOD_POLL_JSON_VALUES="12",
                  BLOOD_DEFLATE="1", BLOOD_LEGACY_JSON="1") as (port, _):
        beat = [None, "2", "phoenix", "heartbeat", {}]
        exact = [None, "3", "phoenix", "heartbeat", {"numbers": [1, 2]}]
        dense = [None, "4", "phoenix", "heartbeat", {"numbers": [1] * 12000}]
        join = ["1", "1", TOPIC, "phx_join", {}]
        request, response = binary_echo(b"\xff\x00" * 8192)

        with Client(port, "plain") as client:
            client.send(exact)
            assert_reply(client.receive(), "3")
            client.send([None, "5", "phoenix", "heartbeat", {"one": ',"\n[]{💡}' * 1000}])
            assert_reply(client.receive(), "5")
            check_close(client, frame(dense), 1009)
        with DeflateClient(port, "compressed") as client:
            client.send(compress(encode(exact)), 65)
            assert_reply(client.receive(), "3")
            check_close(client, frame(compress(encode(dense)), 65), 1009)
        with Client(port, "legacy", version="1.0.0") as client:
            old = {"topic": "phoenix", "event": "heartbeat", "ref": "1", "payload": {}}
            client.send(old)
            assert client.receive()["ref"] == "1"
            check_close(client, frame(dict(old, other=1)), 1009)

        status, token, _ = poll(port, "token=null&name=poll")
        assert status == 410 and token
        session = "token=" + token
        assert poll(port, session, exact)[0] == 200
        assert_reply(poll(port, session)[2][0], "3")
        assert poll(port, session, dense)[0] == 413
        assert poll(port, session, join, beat, beat)[0] == 413
        # A failed trailing line must leave neither membership nor replies.
        assert poll(port, session, beat)[0] == 200
        messages = poll(port, session)[2]
        assert len(messages) == 1
        assert_reply(messages[0], "2")
        assert poll(port, session, join, request, beat)[0] == 200
        messages = poll(port, session)[2]
        assert len(messages) == 4 and messages[2] == response
        assert_reply(messages[0], "1")
        assert messages[1][3] == "presence_state"
        assert_reply(messages[3], "2")
    print("JSON limits applied before dispatch for plain, compressed, legacy and batched frames.")


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
