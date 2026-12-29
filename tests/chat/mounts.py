"""Named WebSocket and poll mounts on the same ordinary HTTP listener."""

import sys

sys.dont_write_bytecode = True
from deflate import DeflateClient, check_close, compress
from listener import Client, TOPIC, assert_reply, encode, frame, http_request, join, listener, poll


def verify(binary):
    ws = "/readers/ada/socket/websocket"
    path = "/readers/sam/socket/longpoll"
    with listener(binary, BLOOD_NAMED_SOCKETS="1") as (port, _):
        assert http_request(port, "/health")[:2] == (200, b"ok")
        assert http_request(port, "/readers/sam/socket/missing")[0] == 404
        assert http_request(port, path, "OPTIONS")[0] == 204
        with Client(port, "other", path=ws, status=403):
            pass
        with Client(port, None, path="/readers/not%20valid/socket/websocket", status=403):
            pass
        assert poll(port, "token=null&name=other", path=path) == (403, "", [])
        status, token, _ = poll(port, "token=null&reader=ignored", path=path)
        assert status == 410 and token
        session = "token=" + token
        with Client(port, None, path=ws) as a:
            assert set(join(a)) == {"ada"}
            join_room = ["1", "1", TOPIC, "phx_join", {}]
            for other in ("/socket/longpoll", path.replace("sam", "Sam"), path.replace("sam", "ada")):
                assert poll(port, session, join_room, path=other) == (403, "", [])
                assert poll(port, session, path=other) == (403, "", [])
            assert poll(port, session, join_room, path=path)[0] == 200
            messages = poll(port, session, path=path)[2]
            assert_reply(messages[0], "1")
            assert set(messages[1][4]) == {"ada", "sam"}
            assert set(a.receive()[4]["joins"]) == {"sam"}
            # The default mount can share a topic with the named mount.
            with Client(port, "lee") as b:
                assert set(join(b)) == {"ada", "sam", "lee"}
                assert set(a.receive()[4]["joins"]) == {"lee"}
                assert set(poll(port, session, path=path)[2][0][4]["joins"]) == {"lee"}
                post = ["1", "2", TOPIC, "message", {"body": "shared topic"}]
                assert poll(port, session, post, path=path)[0] == 200
                expected = {"author": "sam", "body": "shared topic"}
                assert a.receive()[4] == b.receive()[4] == expected
        assert http_request(port, "/health")[:2] == (200, b"ok")
    with listener(binary, BLOOD_NAMED_SOCKETS="1", BLOOD_DEFLATE="1", BLOOD_LEGACY_JSON="1") as (port, _):
        # The reader keeps V2 and plain framing even on a listener whose
        # default mount enables legacy JSON and compression together.
        with Client(port, None, path=ws, version="1.0.0", status=400):
            pass
        for method in ("GET", "POST"):
            assert http_request(port, path + "?vsn=1.0.0", method)[0] == 400
        with DeflateClient(port, "v1", version="1.0.0") as old:
            old.send({"topic": "phoenix", "event": "heartbeat", "ref": "1", "payload": {}})
            assert old.receive()["ref"] == "1"
        with DeflateClient(port, None, path=ws, enabled=False, version=None) as reader:
            assert set(join(reader)) == {"ada"}
            with DeflateClient(port, "lee") as public:
                assert set(join(public)) == {"ada", "lee"}
                assert "lee" in reader.receive()[4]["joins"]
                body = "test" * 320
                public.send(["1", "2", TOPIC, "message", {"body": body}])
                assert_reply(public.receive(), "2")
                assert public.receive() == reader.receive() == [
                    None, None, TOPIC, "message", {"author": "lee", "body": body}]
                assert public.compressed and not reader.compressed
                beat = encode([None, "1", "phoenix", "heartbeat", {}])
                check_close(reader, frame(compress(beat), 65), 1002)
    print("Named socket captures, shared topics and exact long-poll path binding passed.")


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
