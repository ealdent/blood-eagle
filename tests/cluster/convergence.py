"""Verify ordering and presence convergence with simultaneous socket and poll users."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import sys
from threading import Barrier

sys.dont_write_bytecode = True
from harness import Client, Nodes, PollClient, TOPIC, assert_reply, diff, http_request, joined, poll, refs


def parallel(clients, task):
    start = Barrier(len(clients))

    def run(item):
        start.wait(timeout=8)
        return task(*item)

    with ThreadPoolExecutor(max_workers=len(clients)) as workers:
        return list(workers.map(run, clients.items()))


def agree(states):
    first = states[0]
    assert all(state == first for state in states), states
    return first


def origin(reference):
    return int(reference.split(".", 1)[0])


def update_public_state(state, client):
    # A tracked update replaces a reference and includes its predecessor.
    # Different owners can interleave, but each client's set must converge.
    known = dict(state)
    client.send(["1", "away", TOPIC, "away", {}])
    acknowledged = False
    replaced = set()
    for _ in range(len(state) + 1):
        packet = client.receive()
        if packet[3] == "phx_reply":
            assert not acknowledged
            assert_reply(packet, "away")
            acknowledged = True
            continue
        assert packet[:4] == [None, None, TOPIC, "presence_diff"], packet
        added = refs(packet[4]["joins"])
        removed = refs(packet[4]["leaves"])
        assert len(added) == len(removed) == 1
        new, (name, meta) = next(iter(added.items()))
        old, before = next(iter(removed.items()))
        assert old in state and old not in replaced and before == known.pop(old)
        assert origin(new) == origin(old) and new not in known and name == before[0]
        assert meta["phx_ref_prev"] == old and meta["status"] == "away"
        replaced.add(old)
        known[new] = name, meta
    assert acknowledged and replaced == set(state)
    return known


def publish(clients, sender, client, batch):
    # One sender per connection. Schedule all owners at once. Compare the
    # per-owner stream, since unrelated owners have no global sequence.
    def value(device, index):
        return {"sender": list(device), "batch": batch, "index": index, "body": "🦅" * 256}

    count = 3
    for index in range(count):
        client.send(["1", str(index), TOPIC, "message", value(sender, index)])
    replies = []
    order = {}
    for _ in range((len(clients) + 1) * count):
        packet = client.receive()
        if packet[3] == "phx_reply":
            assert_reply(packet, str(len(replies)))
            replies.append(packet[1])
            continue
        assert packet[:4] == [None, None, TOPIC, "message"], packet[:4]
        data = packet[4]
        device, index = tuple(data["sender"]), data["index"]
        assert device in clients and data == value(device, index)
        order.setdefault(device[0], []).append((device, index))
    assert len(replies) == count
    for device in clients:
        seen = [i for who, i in order[device[0]] if who == device]
        assert seen == list(range(count)), (device, seen)
    return order


def concurrent(binary, *, protection=None):
    with Nodes(binary, 3, protection=protection) as nodes, ExitStack() as stack:
        clients = {}

        def add(owner):
            port = nodes.start(owner)
            for i in range(4):
                name = "reader" + str(i % 2)
                client = PollClient(port, name) if i < 2 else stack.enter_context(Client(port, name))
                clients[owner, i] = client

        for owner in [1, 2, 3]:
            add(owner)
        owners = [key[0] for key in clients]
        state = agree(parallel(clients, lambda _, c: joined(c, owners)))
        updated = agree(parallel(clients, lambda _, c: update_public_state(state, c)))
        assert len(updated) == len(clients) and not set(updated).intersection(state)

        # A non-tracked observer never fetches its next mailbox. Put it
        # beyond 128 packets while all other clients keep draining.
        port = nodes.http[2]
        idle = PollClient(port, "slow")
        idle.send(["1", "1", TOPIC, "phx_join", {"observe": True}])
        assert_reply(idle.receive(), "1")
        assert refs(idle.receive()[4]) == updated
        for batch in range(4):
            agree(parallel(clients, lambda who, c: publish(clients, who, c, batch)))
            assert http_request(port, "/health")[:2] == (200, b"ok")
        assert poll(port, idle.query)[0] == 410

        # Lose one process with four active devices. Only its references
        # should disappear. New membership on the same ports has a new epoch.
        nodes.stop(2, crash=True)
        clients = {who: c for who, c in clients.items() if who[0] != 2}
        lost = {ref: item for ref, item in updated.items() if origin(ref) == 2}
        for client in clients.values():
            assert diff(client) == ({}, lost)
        add(2)

        def restore(who, c):
            if who[0] == 2:
                return joined(c, owners)
            seen = {ref: item for ref, item in updated.items() if origin(ref) != 2}
            while len(seen) < len(owners):
                added, removed = diff(c)
                assert added and not removed and not seen.keys() & added.keys()
                assert all(origin(ref) == 2 for ref in added)
                seen.update(added)
            return seen

        restored = agree(parallel(clients, restore))
        assert not restored.keys() & lost.keys()
        agree(parallel(clients, lambda who, c: publish(clients, who, c, 4)))


if __name__ == "__main__":
    concurrent(sys.argv[1])
    print("Concurrent joins, updates, ordered delivery, slow-reader eviction and abrupt restart passed.")
