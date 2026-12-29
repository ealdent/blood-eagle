"""Verify authenticated per-peer topic routes against real Phoenix clients."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from harness import TOPIC, Client, Nodes, PollClient, assert_reply, join
from identities import identities


EDITION = TOPIC + ":7"
SYNC = TOPIC + ":0"


def change(client, topic, name, kind="joins"):
    packet = client.receive()
    assert packet[:4] == [None, None, topic, "presence_diff"], packet
    assert set(packet[4][kind]) == {name}, packet
    assert not packet[4]["leaves" if kind == "joins" else "joins"], packet


def synchronize(client, expected):
    found = set(join(client, topic=SYNC))
    while found != expected:
        assert found < expected, (found, expected)
        packet = client.receive()
        assert packet[:4] == [None, None, SYNC, "presence_diff"], packet
        assert not packet[4]["leaves"]
        added = set(packet[4]["joins"])
        assert added and found.isdisjoint(added)
        found.update(added)


def publish(client, topic, label):
    generation = "1" if topic == TOPIC else "2"
    client.send([generation, label, topic, "message", {"body": label}])
    assert_reply(client.receive(), label)
    packet = client.receive()
    assert packet == [None, None, topic, "message", {"body": label}], packet
    return packet


def invalid_tables(binary, base):
    binary = str(Path(binary).resolve(strict=True))
    with Nodes(binary, 2, protection=base) as nodes:
        env = dict(os.environ, BLOOD_NODE="1", BLOOD_PORT=str(nodes.http[1]),
                   BLOOD_PEER_PORT=str(nodes.peers[1]), BLOOD_PEERS="2=" + str(nodes.peers[2]))
        env.pop("BLOOD_MESH_TLS", None)
        env.pop("BLOOD_PEER_IP", None)
        env.pop("BLOOD_MESH_ROUTES", None)
        for override in ({"BLOOD_PEER_IP": "127.0.0.2"},
                         {"BLOOD_PEERS": f"2=127.0.0.3:{nodes.peers[2]}"}):
            refused = subprocess.run([binary], env={**env, **override}, capture_output=True, timeout=5)
            assert refused.returncode != 0, override
        env["BLOOD_MESH_ROUTES"] = json.dumps([{"node": 2, "all": True}])
        assert subprocess.run([binary], env=env, capture_output=True, timeout=5).returncode != 0
        env["BLOOD_MESH_TLS"] = str(base / "1")
        for value in ([], [{"node": 3}], [{"node": 2}, {"node": 2}],
                      [{"node": 2, "all": True, "exact": [TOPIC]}], [{"node": 2, "prefixes": [""]}]):
            env["BLOOD_MESH_ROUTES"] = json.dumps(value)
            result = subprocess.run([binary], env=env, capture_output=True, timeout=5)
            assert result.returncode != 0, value


def partitioned(binary, base):
    invalid_tables(binary, base)
    exercise_routes(binary, base, distinct_ips=False)
    if sys.platform.startswith("linux"):
        exercise_routes(binary, base, distinct_ips=True)
        print("Three explicit TLS loopback addresses shared one port and released all listeners.")


def exercise_routes(binary, base, distinct_ips):
    # All pairs share a synchronization topic. Peer 2 deliberately offers
    # more to peer 1 than peer 1 accepts, exercising inbound filtering too.
    routes = {
        1: [{"node": 2, "exact": [TOPIC, SYNC]}, {"node": 3, "prefixes": [TOPIC + ":"]}],
        2: [{"node": 1, "all": True}, {"node": 3, "exact": [SYNC]}],
        3: [{"node": 1, "prefixes": [TOPIC + ":"]}, {"node": 2, "exact": [SYNC]}],
    }
    with Nodes(binary, 3, protection=base, routes=routes, distinct_ips=distinct_ips) as nodes, ExitStack() as clients:
        first = nodes.start(1)
        owner = clients.enter_context(Client(first, "owner"))
        assert set(join(owner)) == {"owner"}
        assert set(join(owner, ref="2", topic=EDITION)) == {"owner"}
        a = clients.enter_context(Client(first, "a"))
        synchronize(a, {"a"})

        second = nodes.start(2)
        b = clients.enter_context(Client(second, "b"))
        synchronize(b, {"a", "b"})
        change(a, SYNC, "b")

        def start_third(name):
            port = nodes.start(3)
            sync = clients.enter_context(Client(port, name))
            synchronize(sync, {"a", "b", name})
            change(a, SYNC, name)
            change(b, SYNC, name)
            return port

        third = start_third("c")
        poll = PollClient(second, "poll")
        assert set(join(poll)) == {"owner", "poll"}
        change(owner, TOPIC, "poll")
        assert set(join(poll, ref="2", topic=EDITION)) == {"poll"}

        def check_edition(port, name):
            peer = clients.enter_context(Client(port, name))
            assert set(join(peer)) == {name}
            assert set(join(peer, ref="2", topic=EDITION)) == {"owner", name}
            change(owner, EDITION, name)
            return peer

        peer = check_edition(third, "editor")
        # The next allowed packet on the same FIFO detects both leakage
        # and a sequence gap without guessing at a network timeout.
        publish(poll, EDITION, "outside receiver policy")
        assert publish(poll, TOPIC, "shared book") == owner.receive()
        publish(peer, TOPIC, "outside sender policy")
        assert publish(peer, EDITION, "shared edition") == owner.receive()
        assert publish(owner, TOPIC, "sent to second") == poll.receive()
        assert publish(owner, EDITION, "sent to third") == peer.receive()
        assert publish(owner, TOPIC, "still second only") == poll.receive()

        nodes.stop(3, crash=True)
        change(owner, EDITION, "editor", "leaves")
        change(a, SYNC, "c", "leaves")
        change(b, SYNC, "c", "leaves")
        peer = check_edition(start_third("d"), "back")
        assert publish(owner, EDITION, "after recovery") == peer.receive()
        assert publish(owner, TOPIC, "final") == poll.receive()
        stats = nodes.stop(1)
        assert stats["connected"] >= 3 and stats["excluded_in"] >= 2 and stats["excluded_out"] >= 2, stats
        assert not stats["gaps"] and not stats["overflow"], stats
    if distinct_ips:
        nodes.assert_released()
    print("Authenticated routes filtered local and remote broadcasts, snapshots and restart diffs.")


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        partitioned(Path(sys.argv[1]), identities(root))
