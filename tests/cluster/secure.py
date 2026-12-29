"""Verify TLS peer identity, authenticated delivery and snapshot recovery on loopback."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import socket
import ssl
import struct
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from harness import Client, HOST, TOPIC, Nodes, diff, joined
from identities import hostname, identities
from convergence import concurrent
from intercepts import policies
from peers import graceful, send_burst_then_finish, three_processes, visibility, wire
from snapshot import large_snapshot
from routes import partitioned


ALPN = "blood-eagle-mesh/1"


def auth(node, password):
    fields = b"\0" + str(node).encode("ascii") + b"\0" + password
    return struct.pack("!H", len(fields)) + fields


def read_exact(stream, n):
    data = b""
    while len(data) < n:
        part = stream.recv(n - len(data))
        assert part, "peer closed before delivery"
        data += part
    return data


def packet(stream):
    size = struct.unpack("!I", read_exact(stream, 4))[0]
    assert 34 <= size <= 262_144 + 34
    data = read_exact(stream, size - 4)
    _, kind, topic_len, event_len, node, _, seq = struct.unpack("!BBHHQQQ", data[:30])
    assert node == 2
    return kind, seq, data[30:30 + topic_len], data[30 + topic_len + event_len:]


def rejected(stream):
    try:
        assert stream.recv(1) == b"", "an unauthenticated stream received application data"
    except (ConnectionResetError, ssl.SSLError):
        pass


def client(port, base, *, alpn=True, strict=False):
    ctx = ssl.create_default_context(cafile=str(base / "1" / "ca.pem"))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    if alpn:
        ctx.set_alpn_protocols([ALPN])
    with closing(socket.create_connection((HOST, port), timeout=8)) as raw:
        secure = ctx.wrap_socket(raw, server_hostname=hostname(2), suppress_ragged_eofs=not strict)
        if alpn:
            assert secure.selected_alpn_protocol() == ALPN
        assert secure.version() == "TLSv1.3"
        return secure


def authenticated_client(binary, base):
    password = (base / "1" / "peer-2.pass").read_bytes()
    fields = auth(1, password)
    with Nodes(binary, 2, protection=base) as nodes:
        with Client(nodes.start(2), "reader") as observer:
            joined(observer, [2])
            port = nodes.peers[2]
            with socket.create_connection((HOST, port), timeout=8) as plain:
                plain.sendall(wire(0))
                # A TLS alert is acceptable. A mesh hello would be plaintext.
                try:
                    assert plain.recv(1) in (b"", b"\x15")
                except ConnectionResetError:
                    pass
            try:
                with client(port, base, alpn=False) as unnegotiated:
                    rejected(unnegotiated)
            except ssl.SSLError:
                pass
            for invalid in (auth(1, secrets.token_urlsafe(24).encode("ascii")), auth(3, password)):
                with client(port, base) as mismatch:
                    mismatch.sendall(invalid + wire(0))
                    rejected(mismatch)
            # A valid lower node cannot supply an inconsistent mesh hello.
            with client(port, base) as mismatch:
                mismatch.sendall(fields + wire(0, node=3))
                rejected(mismatch)
            with client(port, base) as stream:
                # Authentication spans records. The final record includes
                # the mesh hello and the first two ordinary publications.
                stream.sendall(fields[:1])
                stream.sendall(fields[1:11])
                change = {"joins": {"remote": {"metas": [{"phx_ref": "1.42.1"}]}}, "leaves": {}}
                stream.sendall(fields[11:] + wire(0) + wire(1, "", change) + wire(2, "message", {"ok": True}))
                assert packet(stream) == (1, 0, b"", b"")
                kind, seq, topic, body = packet(stream)
                assert (kind, seq, topic) == (2, 1, TOPIC.encode())
                assert b'"reader"' in body and password not in body
                remote = {"1.42.1": ("remote", {"phx_ref": "1.42.1"})}
                assert diff(observer) == (remote, {})
                assert observer.receive() == [None, None, TOPIC, "message", {"ok": True}]
                send_burst_then_finish(stream, observer, 3)
            assert diff(observer) == ({}, remote)
        stats = nodes.stop(2)
        assert stats["connected"] == stats["disconnected"] == 1, stats
        assert stats["rejected"] >= 3 and stats["gaps"] == 0, stats


def clean_shutdown(binary, base):
    fields = auth(1, (base / "1" / "peer-2.pass").read_bytes())
    with Nodes(binary, 2, protection=base) as nodes:
        nodes.start(2)
        port = nodes.peers[2]
        with client(port, base, strict=True) as stream:
            stream.sendall(fields + wire(0))
            assert packet(stream) == (1, 0, b"", b"")
            # The listener must reply to our authenticated close before EOF.
            with stream.unwrap():
                pass
        with client(port, base, strict=True) as stream:
            stream.sendall(fields + wire(0))
            assert packet(stream) == (1, 0, b"", b"")
            stats = nodes.stop(2)
            # With ragged EOF disabled, a plain TCP close raises SSLEOFError.
            while stream.recv(1024):
                pass
            assert stats["connected"] == 2 and stats["rejected"] == 0, stats


def invalid_configuration(binary, base):
    broken = base / "broken"
    shutil.copytree(base / "1", broken)
    with Nodes(binary, 3) as nodes:
        members = ",".join(f"{n}={p}" for n, p in nodes.peers.items() if n != 1)
        env = dict(os.environ, BLOOD_PORT=str(nodes.http[1]), BLOOD_NODE="1", BLOOD_PEERS=members,
                   BLOOD_PEER_PORT=str(nodes.peers[1]), BLOOD_MESH_TLS=str(broken))
        env.pop("BLOOD_PEER_IP", None)
        env.pop("BLOOD_MESH_ROUTES", None)
        for value in ((broken / "peer-2.pass").read_bytes(), b"short"):
            (broken / "peer-3.pass").write_bytes(value)
            server = subprocess.run([str(Path(binary).resolve())], env=env, capture_output=True, timeout=8)
            assert server.returncode != 0
            assert value not in server.stdout and value not in server.stderr


def server_identity(binary, base, wrong):
    # Supply a wrong test name or an untrusted test root, then bring up
    # the actual configured owner and observe automatic reconnection.
    with Nodes(binary, 2, protection=base) as nodes:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((HOST, nodes.peers[2]))
            listener.settimeout(10)
            listener.listen(2)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_3
            ctx.set_alpn_protocols([ALPN])
            ctx.load_cert_chain(wrong / "listener.pem", wrong / "listener.key")
            nodes.start(1)
            with listener.accept()[0] as raw:
                raw.settimeout(8)
                try:
                    with ctx.wrap_socket(raw, server_side=True) as stream:
                        rejected(stream)
                except (ssl.SSLError, ConnectionResetError):
                    pass
        with Client(nodes.http[1], "first") as first:
            joined(first, [1])
            with Client(nodes.start(2), "second") as second:
                together = joined(second, [1, 2])
                added, removed = diff(first)
                assert len(added) == 1 and not removed
                assert set(added) <= set(together)
        stats = nodes.stop(1)
        assert stats["connected"] == 1 and stats["rejected"] >= 1, stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as root:
        credentials = identities(root)
        untrusted = identities(credentials / "other", 2)
        invalid_configuration(args.binary, credentials)
        authenticated_client(args.binary, credentials)
        clean_shutdown(args.binary, credentials)
        server_identity(args.binary, credentials, credentials / "3")
        server_identity(args.binary, credentials, untrusted / "2")
        print("TLS 1.3 name, trust, protocol, credential and orderly shutdown checks passed")
        graceful(args.binary, protection=credentials)
        visibility(args.binary, protection=credentials)
        policies(args.binary, protection=credentials)
        concurrent(args.binary, protection=credentials)
        large_snapshot(args.binary, protection=credentials)
        three_processes(args.binary, protection=credentials)
        partitioned(args.binary, credentials)
        print("Protected JSON, binary, multi-page snapshots, abrupt loss and rejoin passed")
        if args.browser:
            from browser import browser
            browser(args.binary, protection=credentials)
