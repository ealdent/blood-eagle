"""Multi-process fixture for the loopback example. Python standard library only."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time


sys.dont_write_bytecode = True
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "chat"))
from listener import Client, HOST, TOPIC, assert_reply, encode, http_request, join, poll  # noqa: E402,F401


class Nodes:
    def __init__(self, binary, count, *, protection=None, routes=None, distinct_ips=False, poll_peers=None):
        self.protection = protection
        self.routes = routes or {}
        self.poll_peers = poll_peers or {}
        self.binary = str(Path(binary).resolve(strict=True))
        with ExitStack() as ports:
            def reserve():
                probe = ports.enter_context(socket.socket())
                probe.bind((HOST, 0))
                return probe.getsockname()[1]

            self.http = {idx: reserve() for idx in range(1, count + 1)}
            self.peer_ips = {}
            if distinct_ips:
                assert protection is not None
                # On Linux all of 127/8 is loopback. Put every TLS listener
                # on the first HTTP port to catch a wildcard or ignored bind.
                self.peer_ips = {n: f"127.0.0.{n + 1}" for n in self.http}
                self.peers = {n: self.http[1] for n in self.http}
                for n, address in self.peer_ips.items():
                    ports.enter_context(socket.socket()).bind((address, self.peers[n]))
            else:
                self.peers = {idx: reserve() for idx in self.http}
        self.processes = {}

    def start(self, node):
        assert node not in self.processes

        def endpoint(n):
            port = self.peers[n]
            return f"{self.peer_ips[n]}:{port}" if self.peer_ips else str(port)

        members = ",".join(f"{n}={endpoint(n)}" for n in self.peers if n != node)
        env = dict(os.environ, BLOOD_PORT=str(self.http[node]), BLOOD_NODE=str(node),
                   BLOOD_PEER_PORT=str(self.peers[node]), BLOOD_PEERS=members)
        env.pop("BLOOD_PEER_IP", None)
        if self.peer_ips:
            env["BLOOD_PEER_IP"] = self.peer_ips[node]
        env.pop("BLOOD_MESH_TLS", None)
        env.pop("BLOOD_MESH_ROUTES", None)
        env.pop("BLOOD_POLL_PEERS", None)
        if node in self.poll_peers:
            env["BLOOD_POLL_PEERS"] = ",".join(map(str, self.poll_peers[node]))
        if node in self.routes:
            env["BLOOD_MESH_ROUTES"] = json.dumps(self.routes[node])
        if self.protection is not None:
            env["BLOOD_MESH_TLS"] = str(self.protection / str(node))
        server = subprocess.Popen([self.binary], env=env, stdout=subprocess.PIPE)
        self.processes[node] = server
        until = time.monotonic() + 6
        while server.poll() is None and time.monotonic() < until:
            try:
                assert http_request(self.http[node], "/health")[:2] == (200, b"ok")
                return self.http[node]
            except ConnectionRefusedError:
                time.sleep(0.01)
        raise AssertionError(f"node {node} failed to start ({server.poll()})")

    def stop(self, node, *, crash=False):
        server = self.processes.pop(node)
        if crash:
            server.kill()
        elif server.poll() is None:
            server.terminate()
        try:
            output = server.communicate(timeout=6)[0]
        except subprocess.TimeoutExpired:
            server.kill()
            server.communicate()
            raise
        if crash:
            assert server.returncode < 0
            return None
        assert server.returncode == 0, (node, server.returncode)
        return json.loads(output)

    def assert_released(self):
        assert not self.processes and self.peer_ips
        addresses = [(HOST, port) for port in self.http.values()]
        addresses += [(ip, self.peers[node]) for node, ip in self.peer_ips.items()]
        with ExitStack() as ports:
            for address in addresses:
                probe = ports.enter_context(socket.socket())
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                probe.bind(address)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        with ExitStack() as running:
            for node in self.processes:
                running.callback(self.stop, node)


class PollClient:
    def __init__(self, port, name):
        self.port = port
        status, token, messages = poll(port, "name=" + name + "&token=null")
        assert status == 410 and not messages
        self.query = "token=" + token
        self.inbox = []

    def send(self, message, opcode=1):
        assert poll(self.port, self.query, message)[0] == 200

    def receive(self, expected=1):
        until = time.monotonic() + 5
        while not self.inbox:
            self.inbox.extend(poll(self.port, self.query)[2])
            assert time.monotonic() < until, "timed out waiting for a long-poll frame"
        message = self.inbox.pop(0)
        assert isinstance(message, bytes) == (expected == 2), message
        return message


def refs(groups):
    return {meta["phx_ref"]: (name, meta) for name, group in groups.items() for meta in group["metas"]}


def diff(client):
    packet = client.receive()
    assert packet[:4] == [None, None, TOPIC, "presence_diff"], packet
    return refs(packet[4]["joins"]), refs(packet[4]["leaves"])


def joined(client, nodes):
    """A link may come up before or after this client's initial snapshot."""
    devices = refs(join(client))
    while len(devices) < len(nodes):
        added, removed = diff(client)
        assert added and not removed and devices.keys().isdisjoint(added)
        devices.update(added)
    assert sorted(int(k.split(".")[0]) for k in devices) == sorted(nodes), devices
    return devices


def assert_join(client, devices, node):
    added, removed = diff(client)
    assert len(added) == 1 and not removed
    key = next(iter(added))
    assert key.startswith(str(node) + ".") and devices[key] == added[key]
    return key
