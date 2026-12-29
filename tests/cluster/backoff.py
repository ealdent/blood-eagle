"""Dial spacing, local progress during a peer outage and owner resync."""

from contextlib import ExitStack
import os
import socket
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

sys.dont_write_bytecode = True

from harness import Client, HOST, Nodes, PollClient, assert_join, assert_reply, joined
from identities import identities
from peers import post


def outage(binary, protection=None):
    with patch.dict(os.environ, BLOOD_MESH_BACKOFF_MS="800"), ExitStack() as stack:
        nodes = stack.enter_context(Nodes(binary, 2, protection=protection))
        with socket.socket() as waiting:
            waiting.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            waiting.bind((HOST, nodes.peers[2]))
            waiting.listen(4)
            waiting.settimeout(8)
            observer = stack.enter_context(Client(nodes.start(1), "first"))
            joined(observer, [1])
            previous = 0
            # Accept TCP without starting the peer protocol. Every failed
            # handshake must extend the window, including TLS failures.
            for delay in [0, 100, 150, 300, 600, 600]:
                with waiting.accept()[0] as stream:
                    if previous:
                        elapsed = (time.monotonic() - previous) * 1000
                        assert elapsed >= delay - 20, (elapsed, delay)
                    stream.settimeout(5)
                    assert stream.recv(1)
                    reference = str(delay)
                    observer.send([None, reference, "phoenix", "heartbeat", {}])
                    assert_reply(observer.receive(), reference)
                    previous = time.monotonic()
        # A new authenticated owner receives a current snapshot and a live
        # public broadcast. Poll and socket clients need no extra setup.
        second = PollClient(nodes.start(2), "second")
        state = joined(second, [1, 2])
        assert_join(observer, state, 2)
        post(observer, second)
        post(second, observer)


if __name__ == "__main__":
    outage(sys.argv[1])
    with TemporaryDirectory() as root:
        outage(sys.argv[1], identities(root, 2))
    print("Loopback and TLS reconnect delays, heartbeat isolation and snapshot rejoin passed")
