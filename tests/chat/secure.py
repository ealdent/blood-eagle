"""Verify HTTPS, WSS and long-poll on one TLS 1.3 port with a temporary identity."""

import base64
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager, ExitStack
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

sys.dont_write_bytecode = True
from drain import connected, next_batch
from listener import Client, HOST, TOPIC, assert_reply, encode, join
from retention import verify as verify_retention


def certificate(root):
    cert, key = root / "localhost.pem", root / "key.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-nodes", "-sha256", "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
        "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "keyUsage=critical,digitalSignature",
        "-addext", "extendedKeyUsage=serverAuth", "-keyout", key, "-out", cert,
    ], check=True, timeout=15, stderr=subprocess.PIPE)
    return cert, key


@contextmanager
def serving(binary, cert, key, token, delay=0, *, shutdown=False, **settings):
    with socket.socket() as unused:
        unused.bind((HOST, 0))
        port = unused.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_THREADS="4", BLOOD_SOCKET_TOKEN=token,
               BLOOD_DELAY_MS=str(delay), **settings)
    with subprocess.Popen([str(Path(binary).resolve()), cert, key], env=env) as child:
        try:
            until = time.monotonic() + 15
            while child.poll() is None and time.monotonic() < until:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(0.03)
            else:
                raise AssertionError(f"TLS listener exited with {child.poll()}")
            yield port, child.pid
        finally:
            if child.poll() is None and not shutdown:
                child.terminate()
            try:
                assert child.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                child.kill()
                raise


def context(cert):
    trust = ssl.create_default_context(cafile=str(cert))
    trust.minimum_version = ssl.TLSVersion.TLSv1_3
    trust.set_alpn_protocols(["http/1.1"])
    return trust


def request(conn, path="/health", body=None, headers=None):
    conn.request("GET" if body is None else "POST", path, body, headers or {})
    result = conn.getresponse()
    data = result.read()
    assert result.status == 200, (result.status, path)
    return data, result.headers


def offered(token):
    return "phoenix, base64url.bearer.phx." + base64.b64encode(token.encode()).decode().rstrip("=")


def exercise(port, trust, token):
    protocols = offered(token)
    verify_retention(port, tls=trust, protocols=protocols)

    def connection():
        return http.client.HTTPSConnection("localhost", port, timeout=10, context=trust)

    # A same-host cleartext origin cannot start a TLS application session.
    plain = f"http://localhost:{port}"
    with Client(port, "reader", tls=trust, protocols=protocols, origin=plain, status=403):
        pass
    with closing(connection()) as conn:
        conn.request("GET", "/socket/longpoll?name=reader", headers={"Origin": plain, "X-Phoenix-AuthToken": token})
        response = conn.getresponse()
        assert response.status == 403 and response.read() == b""
    with socket.create_connection((HOST, port), timeout=10) as stalled, closing(connection()) as conn:
        assert request(conn)[0] == b"ok"
        wire = conn.sock
        assert wire.version() == "TLSv1.3" and wire.selected_alpn_protocol() == "http/1.1"
        # Both request and response cross many TLS records.
        body = bytes(range(256)) * 800
        assert request(conn, "/echo", body)[0] == body
        assert request(conn)[0] == b"ok" and conn.sock is wire
        with Client(port, "reader", tls=trust, protocols=protocols) as ws:
            assert set(join(ws)) == {"reader"}
            path = "/socket/longpoll?vsn=2.0.0&name=writer"
            status = json.loads(request(conn, path, headers={"X-Phoenix-AuthToken": token})[0])
            assert status["status"] == 410
            headers = {"X-Phoenix-LongPoll-Token": status["token"], "Content-Type": "application/json"}
            assert json.loads(request(conn, path, encode(["1", "1", TOPIC, "phx_join", {}]), headers)[0])["status"] == 200
            assert set(ws.receive()[4]["joins"]) == {"writer"}
            messages = json.loads(request(conn, path, headers=headers)[0])["messages"]
            assert_reply(json.loads(messages[0]), "1")
            assert set(json.loads(messages[1])[4]) == {"reader", "writer"}
            with closing(connection()) as slow, ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(request, slow, "/rooms/books")
                until = time.monotonic() + 5
                while time.monotonic() < until:
                    if request(conn)[1]["X-Room-Lookups"] == "1":
                        break
                else:
                    raise AssertionError("could not overlap HTTPS requests")
                ws.send(["1", "2", TOPIC, "message", {"body": "still responsive"}])
                assert_reply(ws.receive(), "2")
                pushed = ws.receive()
                remote = json.loads(request(conn, path, headers=headers)[0])["messages"]
                assert json.loads(remote[0]) == pushed
                assert not future.done(), "a blocked HTTP worker held the TLS listener"
                assert json.loads(future.result()[0])["topic"] == TOPIC
            ws.send(b"\x03\xe8", 8)
            assert ws.receive(8) == b"\x03\xe8"
            # suppress_ragged_eofs=False requires close_notify for clean EOF.
            assert ws.incoming.read(1) == b""
        assert stalled.recv(1) == b"", "idle handshake did not time out"
        assert request(conn)[0] == b"ok"


def paced(binary, cert, key, token):
    settings = dict(BLOOD_DRAIN_MS="2400", BLOOD_WS_DRAIN_BATCH="2", BLOOD_WS_DRAIN_INTERVAL_MS="300")
    with serving(binary, cert, key, token, shutdown=True, **settings) as (port, pid), ExitStack() as stack:
        trust = context(cert)
        waiting = connected(stack, port, 5, tls=trust, protocols=offered(token))
        path = "/socket/longpoll?vsn=2.0.0&name=reader"

        def get(headers):
            with closing(http.client.HTTPSConnection("localhost", port, timeout=4, context=trust)) as conn:
                return json.loads(request(conn, path, headers=headers)[0])

        opened = get({"X-Phoenix-AuthToken": token})
        assert opened["status"] == 410 and opened["token"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            polls = [pool.submit(get, {"X-Phoenix-LongPoll-Token": opened["token"]}) for _ in range(2)]
            done, running = wait(polls, timeout=4, return_when=FIRST_COMPLETED)
            assert len(done) == len(running) == 1
            assert done.pop().result() == dict(status=500, token="", messages=[])
            started = time.monotonic()
            os.kill(pid, signal.SIGTERM)
            assert running.pop().result(timeout=4) == dict(status=410, token="", messages=[])
            while waiting:
                next_batch(waiting, check_eof=True)
            elapsed = time.monotonic() - started
            assert elapsed >= .5, elapsed


def main(binary):
    with TemporaryDirectory() as directory:
        cert, key = certificate(Path(directory))
        token = secrets.token_urlsafe(32)
        with serving(binary, cert, key, token, delay=1500) as (port, _):
            exercise(port, context(cert), token)
        paced(binary, cert, key, token)
        print("Passed TLS 1.3 keep-alive, multi-record echo, WSS, long poll, slow HTTP isolation and staged clean shutdown.")


if __name__ == "__main__":
    main(sys.argv[1])
