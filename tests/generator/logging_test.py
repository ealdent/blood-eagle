"""Generated access logs, including backpressure while stderr is stalled."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic, sleep

from extras import poll
from fresh import HOST, command, describe, eagle, request

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "chat"))
from listener import Client, assert_reply


def create(root, revision, socket_app):
    flags = ["--rev", revision] if revision else []
    layout = ["--split"] if socket_app else []
    eagle(root, "new", "traceapp", *flags, *layout)
    app = root / "traceapp"
    source = app / "apps/traceapp" if socket_app else app
    policy = source / "access_log.blood"
    assert "--sockets" in eagle(root, "help", "gen.logger")
    eagle(app, "gen.logger", "--sockets", code=2)
    eagle(app, "gen.logger", "--dry-run")
    assert not policy.exists()
    eagle(app, "gen.logger")
    eagle(app, "gen.logger", code=2)
    custom = policy.read_text().replace("CAPACITY: u64 = 256", "CAPACITY: u64 = 24")
    assert custom != policy.read_text()
    policy.write_text(custom)
    if socket_app:
        eagle(app, "gen.channel", "Room")
        socket_policy = source / "socket_log.blood"
        eagle(app, "gen.logger", "--sockets", "--dry-run")
        assert not socket_policy.exists()
        eagle(app, "gen.logger", "--sockets")
        eagle(app, "gen.logger", "--sockets", code=2)
        custom_socket = socket_policy.read_text() + "\n// Keep this policy.\n"
        socket_policy.write_text(custom_socket)
        eagle(app, "gen.release", "--docker")
        assert socket_policy.read_text() == custom_socket
        assert describe(app, "doctor", "--modules", "--json")["ok"]
    eagle(app, "gen.json", "Shelf", "Book", "books", "title")
    assert policy.read_text() == custom
    eagle(app, "deps")
    eagle(app, "check", "--frozen")
    eagle(app, "build", "--frozen")
    binary = app / "build/traceapp"
    json.loads(command(app, binary, "config"))
    return app, binary, socket_app


@contextmanager
def running(app, binary, threads, stderr=subprocess.PIPE):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_BIND=HOST,
               BLOOD_WORKERS="2", BLOOD_THREADS=str(threads), BLOOD_DB_PATH=str(app / "test.sqlite"))
    with subprocess.Popen([binary, "serve"], cwd=app, env=env,
                          stdout=subprocess.PIPE, stderr=stderr) as proc:
        try:
            until = monotonic() + 10
            while proc.poll() is None and monotonic() < until:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(.02)
            else:
                raise AssertionError("generated logger failed at startup")
            yield proc, port
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def exercise(app, binary, socket_app, threads, broken=False):
    private = "not-for-the-log"
    with running(app, binary, threads) as (proc, port):
        size = fcntl.fcntl(proc.stderr, fcntl.F_SETPIPE_SZ, 4096)
        if broken:
            # Losing a reader must not terminate the application on the
            # request log write or the later final loss report.
            proc.stderr.close()
            for _ in range(6):
                assert request(port, "GET", "/health")[0] == 200
            proc.terminate()
            assert proc.wait(timeout=15) == 0
            return
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + private,
                   "Cookie": "test=" + private}
        assert request(port, "POST", "/api/books?token=" + private,
                       json.dumps({"title": private}), headers)[0] == 201
        assert request(port, "GET", "/api/books/927314")[0] == 404
        assert request(port, "GET", "/" + private)[0] == 404
        # Keep stderr full until this last health response has completed.
        count = (size // 100) + 96
        for _ in range(count):
            assert request(port, "GET", "/health")[0] == 200
        proc.terminate()
        output, stream = proc.communicate(timeout=15)
        assert proc.returncode == 0
    for data in [output, stream]:
        assert private.encode() not in data
    lines = [json.loads(line) for line in stream.splitlines()]
    report = lines.pop()
    assert report["event"] == "access_log.loss" and report["sink"] == 0
    stats = report["queue"]
    assert stats["full"] > 0 and stats["invalid"] == stats["closed"] == stats["queued"] == 0
    assert stats["accepted"] == stats["drained"] == len(lines)
    assert stats["accepted"] + stats["full"] == count + 3
    created, missing, outside = [event["fields"] for event in lines[:3]]
    assert created["status"] == 201 and created["route"] == "/api/books"
    assert missing["status"] == 404 and missing["route"].startswith("/api/books/")
    assert "927314" not in missing["route"]
    assert outside["status"] == 404 and outside["route"] == ""
    assert lines[0]["level"] == "info" and lines[1]["level"] == "warn"
    assert created["worker_timed"] and missing["worker_timed"]
    # Both listeners now admit /health directly from the route table.
    assert lines[-1]["fields"]["worker_timed"] is False
    assert lines[-1]["fields"]["route"] == "/health"


def realtime(app, binary, threads):
    private = "unlogged-name"
    topic = "room:hidden-label"
    payload = {"text": "unlogged-body"}
    with TemporaryFile() as log:
        with running(app, binary, threads, log) as (proc, port):
            with Client(port, private) as ws:
                ws.send(["1", "1", topic, "phx_join", {}])
                assert_reply(ws.receive(), "1")
                ws.send(["1", "2", topic, "echo", payload])
                assert_reply(ws.receive(), "2")
                ws.send(["3", "3", "unknown:hidden-label", "phx_join", {}])
                assert_reply(ws.receive(), "3", "error")
                status, token, _ = poll(port, "name=" + private + "&token=null")
                assert status == 410 and token
                session = "token=" + token
                for event, ref, body in [("phx_join", "4", {}), ("echo", "5", payload), ("phx_leave", "6", {})]:
                    assert poll(port, session, ["4", ref, topic, event, body])[0] == 200
                    assert_reply(poll(port, session)[2][0], ref)
                assert request(port, "GET", "/health")[0] == 200
                proc.terminate()
                assert proc.wait(timeout=15) == 0
        log.seek(0)
        data = log.read()
    for secret in [private, "hidden-label", "unlogged-body", token]:
        assert secret.encode() not in data
    lines = [json.loads(line) for line in data.splitlines()]
    assert all(row.get("target") == "eagle" for row in lines)
    events = [row["msg"] for row in lines]
    assert "endpoint.stop" in events and "channel.dispatch" not in events
    assert "socket.failure" in events
    drains = [row["fields"] for row in lines if row["msg"] == "socket.drain"]
    assert drains[0]["phase"] == "started" and drains[0]["total"] == 1
    assert drains[-1]["phase"] == "complete" and drains[-1]["forced"] == 0
    for transport in ["websocket", "longpoll"]:
        group = [row for row in lines if row["fields"].get("transport") == transport]
        joined = next(row["fields"] for row in group if row["msg"] == "channel.join")
        assert set(joined) == {"transport", "peer_id", "channel_id", "cause", "observed_ms"}
        assert joined["peer_id"] > 0 and joined["channel_id"] > 0
        assert any(row["msg"] == "channel.leave" and row["fields"]["channel_id"] == joined["channel_id"]
                   for row in group)
        assert any(row["msg"] == "socket.connect" and row["fields"]["peer_id"] == joined["peer_id"]
                   for row in group)
        assert any(row["msg"] == "socket.disconnect" and row["fields"]["peer_id"] == joined["peer_id"]
                   for row in group)


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    for socket_app in ([False, True] if "--both" in sys.argv else ["--socket" in sys.argv]):
        with TemporaryDirectory() as scratch:
            built = create(Path(scratch), revision, socket_app)
            for threads in [4, 1]:
                exercise(*built, threads)
                if socket_app:
                    realtime(*built[:2], threads)
            exercise(*built, 4, broken=True)
            print("Verified private, bounded generated access logs", "socket" if socket_app else "http")
