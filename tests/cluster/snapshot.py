"""Rebuild more presence topics than the regular link queue can admit."""

from contextlib import ExitStack
import sys

sys.dont_write_bytecode = True
from harness import Client, Nodes, TOPIC, assert_reply, join
from listener import frame


ROOMS = 270
PER_READER = 30
CHECK = (0, ROOMS // 2, ROOMS - 1)


def topic(index):
    return f"{TOPIC}:{index}"


def populate(stack, port):
    owners = []
    for start in range(0, ROOMS, PER_READER):
        reader = stack.enter_context(Client(port, "owner"))
        group = range(start, min(start + PER_READER, ROOMS))
        reader.sock.sendall(b"".join(frame(["1", "1", topic(i), "phx_join", {}]) for i in group))
        for index in group:
            assert_reply(reader.receive(), "1")
            state = reader.receive()
            assert state[:4] == ["1", None, topic(index), "presence_state"]
            assert list(state[4]) == ["owner"]
            owners.append(reader)
    return owners


def arrives(client, index, key):
    change = client.receive()
    assert change[:4] == [None, None, topic(index), "presence_diff"], change[:4]
    return change[4][key]


def verify(stack, port, owners, updated):
    seen = {}
    for index in CHECK:
        reader = stack.enter_context(Client(port, "observer"))
        state = join(reader, topic=topic(index))
        if "owner" not in state:
            state = arrives(reader, index, "joins")
        devices = state["owner"]["metas"]
        assert len(devices) == 1
        if updated and index == CHECK[-1]:
            assert devices[0]["status"] == "away"
        seen[index] = devices[0]["phx_ref"]
        assert "observer" in arrives(owners[index], index, "joins")
        event = {"edition": index}
        owners[index].send(["1", "2", topic(index), "message", event])
        assert_reply(owners[index].receive(), "2")
        assert owners[index].receive() == reader.receive() == [None, None, topic(index), "message", event]
    return seen


def large_snapshot(binary, *, protection=None):
    with Nodes(binary, 2, protection=protection) as nodes, ExitStack() as connected:
        owners = populate(connected, nodes.start(1))
        original = verify(connected, nodes.start(2), owners, updated=False)
        nodes.stop(2, crash=True)
        for index in CHECK:
            assert "observer" in arrives(owners[index], index, "leaves")
        # A local update made while disconnected must be in the new snapshot.
        index = CHECK[-1]
        owners[index].send(["1", "3", topic(index), "away", {}])
        assert_reply(owners[index].receive(), "3")
        changed = arrives(owners[index], index, "joins")["owner"]["metas"][0]
        assert changed["phx_ref_prev"] == original[index]
        original[index] = changed["phx_ref"]
        rebuilt = verify(connected, nodes.start(2), owners, updated=True)
        assert rebuilt == original
        stats = nodes.stop(1)
        assert stats["connected"] == 2 and stats["overflow"] == stats["gaps"] == 0, stats
        assert stats["queued"] >= 2 * ROOMS


if __name__ == "__main__":
    large_snapshot(sys.argv[1])
    print("Rebuilt 270 occupied topics before and after peer loss, including an offline update.")
