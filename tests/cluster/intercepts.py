"""Exercise local and remote Phoenix broadcast policies on both transports."""

import sys

sys.dont_write_bytecode = True
from harness import TOPIC, Client, Nodes, PollClient, assert_reply, diff, joined, refs


def subscribe(client, mode, owners):
    client.send(["1", "1", TOPIC, "phx_join", {"delivery": mode}])
    assert_reply(client.receive(), "1")
    initial = client.receive()
    assert initial[:4] == ["1", None, TOPIC, "presence_state"]
    state = refs(initial[4])
    while len(state) < len(owners):
        added, removed = diff(client)
        assert added and not removed
        state.update(added)
    assert sorted(int(key.split(".")[0]) for key in state) == sorted(owners)
    assert all("mode" not in meta and "reader" not in meta for _, meta in state.values())


def change(client, mode, status="ok"):
    client.send(["1", "pref", TOPIC, "preferences", {"delivery": mode}])
    assert_reply(client.receive(), "pref", status)


def typing(sender, *readers):
    # A subsequent ordinary broadcast serves as the sentinel for suppression.
    sender.send(["1", "typing", TOPIC, "typing", {}])
    for reader in readers:
        assert reader.receive() == [None, None, TOPIC, "typing", {}]


def sibling_delivery(source, remote, nearby):
    """Skip the sender's channel while keeping its authorized sibling."""
    topic = "alerts:books"
    for client in source, remote, nearby:
        client.send(["panel", "panel", topic, "phx_join", {}])
        assert_reply(client.receive(), "panel")
        client.send(["panel", "bad", topic, "recommend", {}])
        assert_reply(client.receive(), "bad", "error")

    # Ordinary sender exclusion suppresses both local channels, but does
    # not suppress the sibling of another socket on the same listener.
    source.send(["1", "skip", TOPIC, "typing", {}])
    for client in remote, nearby:
        assert client.receive() == [None, None, TOPIC, "typing", {}]
        assert client.receive() == ["panel", None, topic, "typing", {}]

    # This event reaches the other socket on this owner. The following
    # cluster post forms an ordered barrier on the remote listener.
    local = {"book": 19}
    source.send(["1", "local", TOPIC, "recommend_local", local])
    assert_reply(source.receive(), "local")
    assert source.receive() == ["panel", None, topic, "recommend", local]
    assert nearby.receive() == [None, None, TOPIC, "recommend", local]
    assert nearby.receive() == ["panel", None, topic, "recommend", local]
    post = {"book": 29}
    source.send(["1", "offer", TOPIC, "recommend", post])
    assert_reply(source.receive(), "offer")
    assert source.receive() == ["panel", None, topic, "recommend", post]
    for client in remote, nearby:
        assert client.receive() == [None, None, TOPIC, "recommend", post]
        assert client.receive() == ["panel", None, topic, "recommend", post]

    # A private option on the poll subscriber affects only its alerts
    # channel. The main room and the neighboring panel still get typing.
    remote.send(["panel", "hide", topic, "include_typing", {"enabled": False}])
    assert_reply(remote.receive(), "hide")
    remote.send(["panel", "wrong", topic, "include_typing", {"enabled": "true"}])
    assert_reply(remote.receive(), "wrong", "error")
    source.send(["1", "typing", TOPIC, "typing", {}])
    assert remote.receive() == [None, None, TOPIC, "typing", {}]
    assert nearby.receive() == [None, None, TOPIC, "typing", {}]
    assert nearby.receive() == ["panel", None, topic, "typing", {}]

    # The new panel must receive exactly one copy addressed to its own
    # reference. An earlier panel on this socket cannot retain a route.
    remote.send(["new", "new", topic, "phx_join", {}])
    assert remote.receive()[:4] == ["panel", "panel", topic, "phx_close"]
    assert_reply(remote.receive(), "new")
    source.send(["1", "typing", TOPIC, "typing", {}])
    for client in remote, nearby:
        ref = "new" if client is remote else "panel"
        assert client.receive() == [None, None, TOPIC, "typing", {}]
        assert client.receive() == [ref, None, topic, "typing", {}]
    remote.send(["1", "other", TOPIC, "recommend", post])
    assert_reply(remote.receive(), "other")
    assert remote.receive() == ["new", None, topic, "recommend", post]
    for client in source, nearby:
        assert client.receive() == [None, None, TOPIC, "recommend", post]
        assert client.receive() == ["panel", None, topic, "recommend", post]
    for client in source, remote, nearby:
        ref = "new" if client is remote else "panel"
        client.send([ref, "end", topic, "phx_leave", {}])
        assert_reply(client.receive(), "end")
        assert client.receive()[:4] == [ref, ref, topic, "phx_close"]


def policies(binary, *, protection=None):
    with Nodes(binary, 2, protection=protection) as nodes:
        with Client(nodes.start(1), "source") as source:
            joined(source, [1])
            remote = PollClient(nodes.start(2), "remote")
            subscribe(remote, "private", [1, 2])
            diff(source)
            with Client(nodes.http[1], "nearby") as nearby:
                subscribe(nearby, "muted", [1, 1, 2])
                diff(source)
                diff(remote)
                sibling_delivery(source, remote, nearby)
                post = {"body": "Shared 🦅", "extra": [3, 5]}
                source.send(["1", "send", TOPIC, "message", post])
                assert_reply(source.receive(), "send")
                assert source.receive() == [None, None, TOPIC, "message", post]
                assert remote.receive() == ["1", None, TOPIC, "addressed",
                                            {"reader": "remote", "message": post}]
                typing(source, remote, nearby)

                # A member must have opted in at join. Changing one member
                # affects neither another device nor its local presence.
                change(source, "private", "error")
                change(remote, "muted")
                change(nearby, "private")
                change(nearby, "unknown", "error")
                remote.send(["1", "other", TOPIC, "message", post])
                assert_reply(remote.receive(), "other")
                assert source.receive() == [None, None, TOPIC, "message", post]
                assert nearby.receive() == ["1", None, TOPIC, "addressed",
                                            {"reader": "nearby", "message": post}]
                typing(source, remote, nearby)

                change(remote, "private")
                change(nearby, "normal")
                raw = bytes(range(256)) * 17
                push = bytes([0, 1, 1, len(TOPIC), 7]) + b"1b" + TOPIC.encode() + b"message" + raw
                source.send(push, 2)
                assert_reply(source.receive(), "b")
                broadcast = bytes([2, len(TOPIC), 7]) + TOPIC.encode() + b"message" + raw
                assert source.receive(2) == nearby.receive(2) == broadcast
                addressed = bytes([0, 1, len(TOPIC), 9]) + b"1" + TOPIC.encode() + b"addressed" + raw
                assert remote.receive(2) == addressed

                # Explicit leave and a same-reference join discard the rule.
                remote.send(["1", "leave", TOPIC, "phx_leave", {}])
                assert_reply(remote.receive(), "leave")
                assert remote.receive()[3] == "phx_close"
                diff(source)
                diff(nearby)
                joined(remote, [1, 1, 2])
                diff(source)
                diff(nearby)
                source.send(["1", "back", TOPIC, "message", post])
                assert_reply(source.receive(), "back")
                expected = [None, None, TOPIC, "message", post]
                assert remote.receive() == nearby.receive() == source.receive() == expected


if __name__ == "__main__":
    policies(sys.argv[1])
    print("Per-membership Phoenix delivery passed across both transports and nodes.")
