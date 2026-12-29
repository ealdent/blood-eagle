"""Cross-owner long polling over private authenticated Blood peer links."""

import argparse
from concurrent.futures import as_completed, ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True

from harness import Client, HOST, Nodes, TOPIC, assert_join, assert_reply, encode, http_request, joined
from identities import identities


PEERS = {1: [2], 2: [1]}
PUBLIC = "readers.example"
HEARTBEAT = [None, "beat", "phoenix", "heartbeat", {}]


def poll(port, token="", *messages, host=PUBLIC, headers=None, name="reader"):
    path = f"/socket/longpoll?vsn=2.0.0&name={name}"
    if token:
        path += "&token=" + token
    body = b"\n".join(m if isinstance(m, bytes) else encode(m) for m in messages)
    status, data, head = http_request(
        port, path, "POST" if messages else "GET", body if messages else None,
        {"Host": host, "Origin": "http://" + host, "Content-Type": "application/x-ndjson", **(headers or {})},
    )
    if status != 200:
        return status, "", []
    assert head["Cache-Control"] == "no-store" and head["Vary"] == "Origin"
    assert head["Access-Control-Allow-Origin"] == "http://" + host
    envelope = json.loads(data)
    if envelope["messages"]:
        assert envelope["token"] == (token or headers["X-Phoenix-LongPoll-Token"])
    return envelope["status"], envelope["token"], [json.loads(m) for m in envelope["messages"]]


def open_at(port, owner):
    status, token, messages = poll(port)
    assert status == 410 and token.startswith(str(owner) + ".") and not messages
    assert len(token.split(".")[1]) == 32
    return token


def ready(edge, remote):
    # A healthy link sends an unknown token to the configured owner, which
    # must return no token instead of opening a session on the caller.
    until = time.monotonic() + 8
    while time.monotonic() < until:
        reply = poll(edge, str(remote) + "." + "q" * 32)
        if reply == (410, "", []):
            return
        assert reply[0] in (500, 503), reply[0]
        time.sleep(0.03)
    raise AssertionError("private link did not become ready")


def admission(binary, identities_dir):
    with Nodes(binary, 2) as nodes:
        for protected, grant in ((False, "2"), (True, "7"), (True, "2,2"), (True, "")):
            env = dict(os.environ, BLOOD_NODE="1", BLOOD_PORT=str(nodes.http[1]),
                       BLOOD_PEER_PORT=str(nodes.peers[1]), BLOOD_PEERS=f"2={nodes.peers[2]}",
                       BLOOD_POLL_PEERS=grant)
            env.pop("BLOOD_MESH_TLS", None)
            if protected:
                env["BLOOD_MESH_TLS"] = str(identities_dir / "1")
            denied = subprocess.run([nodes.binary], env=env, capture_output=True, timeout=5)
            assert denied.returncode != 0

    # A grant on just one endpoint never sends a private request. Public
    # replication must keep working over that very same authenticated link.
    for grant in (1, 2):
        with Nodes(binary, 2, protection=identities_dir, poll_peers={grant: PEERS[grant]}) as nodes:
            ports = {1: nodes.start(1), 2: nodes.start(2)}
            with Client(ports[1], "publisher") as first, Client(ports[2], "observer") as second:
                joined(first, [1])
                devices = joined(second, [1, 2])
                assert_join(first, devices, 2)
                assert poll(ports[grant], f"{3 - grant}." + "q" * 32)[0] == 500
                first.send(["1", "2", TOPIC, "message", {"body": "public"}])
                assert_reply(first.receive(), "2")
                assert first.receive() == second.receive() == [None, None, TOPIC, "message", {"body": "public"}]


def capacity(binary, identities_dir):
    with Nodes(binary, 2, protection=identities_dir, poll_peers=PEERS) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        ready(b, 1)
        # The seventeenth concurrent GET exceeds the per-peer quota. The
        # other sixteen must still be able to POST through that same peer.
        tokens = [open_at(a, 1) for _ in range(17)]
        start = threading.Barrier(len(tokens), timeout=6)

        def wait(token):
            start.wait()
            return poll(b, token)

        with ThreadPoolExecutor(max_workers=len(tokens)) as pool:
            pending = {pool.submit(wait, token): token for token in tokens}
            refused = next(as_completed(pending, timeout=5))
            assert refused.result() == (500, "", [])
            available = pending.pop(refused)
            for token in pending.values():
                assert poll(b, token, HEARTBEAT)[0] == 200
            for future in pending:
                reply, = future.result(timeout=5)[2]
                assert_reply(reply, "beat")
            assert poll(b, available, HEARTBEAT)[0] == 200
            reply, = poll(b, available)[2]
            assert_reply(reply, "beat")


def shared(binary, identities_dir):
    with Nodes(binary, 3, protection=identities_dir, poll_peers=PEERS) as nodes:
        a, b, other = nodes.start(1), nodes.start(2), nodes.start(3)
        ready(a, 2)
        ready(b, 1)
        token = open_at(a, 1)
        # This peer has the same public topology but no poll grant.
        assert poll(other, token) == (410, "", [])
        assert poll(a, "3." + "b" * 32) == (410, "", [])
        assert poll(b, token, HEARTBEAT, host="different.example")[0] == 403
        assert poll(b, token, HEARTBEAT, b"bad")[0] == 400
        assert poll(b, token, b"x" * 65536)[0] == 413
        assert poll(b, token, HEARTBEAT, headers={"X-Phoenix-LongPoll-Token": "another"})[0] == 400
        assert poll(a, token) == (204, token, [])
        assert poll(b, token, HEARTBEAT)[0] == 200
        reply, = poll(a, token)[2]
        assert_reply(reply, "beat")

        join = ["1", "1", TOPIC, "phx_join", {}]
        assert poll(b, token, join)[0] == 200
        auth = {"X-Phoenix-LongPoll-Token": token}
        reply, state = poll(b, headers=auth)[2]
        assert_reply(reply, "1")
        assert state[3] == "presence_state" and list(state[4]) == ["reader"]
        assert all(ref["phx_ref"].startswith("1.") for ref in state[4]["reader"]["metas"])

        with ThreadPoolExecutor(max_workers=4) as pool, Client(b, "visitor") as ws:
            waiting = pool.submit(poll, b, token)
            ws.send(join)
            assert_reply(ws.receive(), "1")
            assert ws.receive()[3] == "presence_state"
            update, = waiting.result(timeout=5)[2]
            assert update[3] == "presence_diff" and "visitor" in update[4]["joins"]
            # Confirm that one owner's POST can wake a previously relayed
            # GET. Readiness can race the POST and must never lose a reply.
            waiting = pool.submit(poll, b, token)
            message = ["1", "2", TOPIC, "message", {"body": "edge 🌱"}]
            assert poll(a, token, message)[0] == 200
            events = waiting.result(timeout=5)[2]
            assert len(events) == 2
            assert_reply(events[0], "2")
            assert events[1][3:] == ["message", message[4]]
            assert ws.receive()[3:] == ["message", message[4]]
            held = pool.submit(poll, b, token)
            assert poll(b, token, HEARTBEAT)[0] == 200
            reply, = held.result(timeout=5)[2]
            assert_reply(reply, "beat")
            assert poll(b, token, ["1", "3", TOPIC, "phx_leave", {}])[0] == 200
            reply, close = poll(b, token)[2]
            assert_reply(reply, "3")
            assert close[3] == "phx_close"


def held_request(pool, port, token):
    requests = {pool.submit(poll, port, token) for _ in range(2)}
    rejected = next(as_completed(requests, timeout=5))
    # A refusal confirms that the other GET is parked at the owner, even
    # when one local process starts running much earlier than the other.
    assert rejected.result() == (500, "", [])
    requests.remove(rejected)
    return requests.pop()


def recovery(binary, identities_dir, crash):
    with Nodes(binary, 2, protection=identities_dir, poll_peers=PEERS) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        ready(b, 1)
        token = open_at(a, 1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            parked = held_request(pool, b, token)
            nodes.stop(1, crash=crash)
            result = parked.result(timeout=5)
            assert result[0] in (500, 503) and not result[1] and not result[2]
        assert poll(b, token, HEARTBEAT)[0] in (500, 503)
        a = nodes.start(1)
        ready(b, 1)
        assert poll(b, token) == (410, "", [])
        current = open_at(a, 1)
        assert current != token
        assert poll(b, current, HEARTBEAT)[0] == 200
        reply, = poll(b, current)[2]
        assert_reply(reply, "beat")
        # Losing the forwarding edge releases the owner's waiter. The
        # live owner's original token continues to work on a new link.
        with ThreadPoolExecutor(max_workers=2) as pool:
            parked = held_request(pool, b, current)
            nodes.stop(2, crash=crash)
            try:
                result = parked.result(timeout=5)
                assert result[0] in (500, 503)
            except (OSError, EOFError):
                pass
        b = nodes.start(2)
        ready(b, 1)
        assert poll(b, current, HEARTBEAT)[0] == 200
        reply, = poll(b, current)[2]
        assert_reply(reply, "beat")


@contextmanager
def edge(a, b):
    """Test-only reverse proxy. Keep one public audience and split every token."""
    routed = set()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never print the token or request path.

        def dispatch(self):
            parts = urlsplit(self.path)
            if parts.path != "/socket/longpoll":
                result = 200, b"ready", {"Content-Type": "text/plain"}
            else:
                params = parse_qs(parts.query)
                opening = params.get("token", [""])[0] in ("", "null")
                token = self.headers.get("X-Phoenix-LongPoll-Token", "")
                if token:
                    opening = False
                first = params.get("name") == ["first"]
                port = a if first == opening else b
                routed.add((port, self.command, opening))
                content = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                headers = {k: v for k, v in self.headers.items() if k.lower() in (
                    "origin", "host", "x-phoenix-longpoll-token", "content-type", "x-phoenix-authtoken"
                )}
                result = http_request(port, self.path, self.command, content, headers)
            status, body, headers = result
            self.send_response(status)
            self.send_header("Content-Type", headers["Content-Type"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        do_GET = do_POST = dispatch

    with ThreadingHTTPServer((HOST, 0), Handler) as server:
        task = threading.Thread(target=server.serve_forever, daemon=True)
        task.start()
        try:
            yield server.server_port
            for port in (a, b):
                assert (port, "GET", True) in routed
                assert (port, "GET", False) in routed
                assert (port, "POST", False) in routed
        finally:
            server.shutdown()
            task.join()


def publisher(binary, directory):
    from publisher import post

    key = secrets.token_urlsafe(32)
    with patch.dict(os.environ, BLOOD_PUBLISH_KEY=key, BLOOD_SOCKET_GROUPS="0"), \
            Nodes(binary, 2, protection=directory, poll_peers=PEERS) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        ready(b, 1)
        token = open_at(a, 1)
        assert poll(b, token, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
        reply, state = poll(b, token)[2]
        assert_reply(reply, "1")
        assert state[3] == "presence_state" and list(state[4]) == ["reader"]
        # A worker's local publication goes to its own memberships. A
        # relayed GET does not subscribe the forwarding node to that room.
        post(b, key, "/publish/local", {"index": 0})
        post(a, key, "/publish/local", {"index": 1})
        message, = poll(b, token)[2]
        assert message == [None, None, TOPIC, "message", {"index": 1}]
        post(a, key, "/disconnect/local/reader")
        assert poll(b, token) == (410, "", [])


def browser(binary, directory):
    with Nodes(binary, 2, protection=directory, poll_peers=PEERS) as nodes:
        a, b = nodes.start(1), nodes.start(2)
        ready(a, 2)
        ready(b, 1)
        with edge(a, b) as port:
            test = Path(__file__).resolve().parents[1] / "chat" / "relay_client.mjs"
            subprocess.run(["node", test], timeout=60, check=True, env=dict(os.environ, BLOOD_PORT=str(port)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--publisher", help="also verify publisher_chat with owner-local worker commands")
    args = parser.parse_args()
    with TemporaryDirectory() as root:
        directory = identities(root)
        admission(args.binary, directory)
        shared(args.binary, directory)
        capacity(args.binary, directory)
        recovery(args.binary, directory, True)
        recovery(args.binary, directory, False)
        if args.browser:
            browser(args.binary, directory)
        if args.publisher:
            publisher(args.publisher, directory)
    print("Private poll routing, owner loss, listener shutdown, client isolation and fresh rejoin passed")
