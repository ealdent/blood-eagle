"""Read-only channel observations on a live loopback listener."""

import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from drain import connected, next_batch
from listener import Client, assert_reply, http_request, join, listener, poll

PAGE = "/_inspect"
DATA = "/_inspect.json"
METRICS = "/metrics"
PROTECTED = (PAGE, DATA, METRICS, "/_inspect/peers/1", "/_inspect/memberships/1",
             "/_inspect/peers/1/view", "/_inspect/memberships/1/view")


def read(port, key, path=DATA):
    status, body, headers = http_request(port, path, headers={"Authorization": "Bearer " + key})
    assert status == 200 and headers["Cache-Control"] == "no-store"
    return body.decode()


def read_peer(port, key, peer, expected=200, *, membership=False):
    resource = "memberships" if membership else "peers"
    path = f"/_inspect/{resource}/{peer}"
    auth = {"Authorization": "Bearer " + key}
    status, body, headers = http_request(port, path, headers=auth)
    assert status == 202 and not body and headers["Cache-Control"] == "no-store"
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        time.sleep(.025)
        status, body, headers = http_request(port, path, headers=auth)
        assert headers["Cache-Control"] == "no-store"
        if status == 202:
            continue
        assert status == expected
        sample = json.loads(body)
        assert sample["sampled_ms"] > 0
        return sample["result"]
    raise AssertionError("individual socket lookup did not finish")


def sample_until(port, key, ready):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        sample = json.loads(read(port, key))
        if ready(sample):
            return sample
        time.sleep(0.02)
    raise AssertionError(f"expected socket inventory was not observed, counts {sample['counts']}")


def authentication(binary):
    env = dict(os.environ, BLOOD_OBSERVE="1", BLOOD_INSPECT_TOKEN="short")
    bad = subprocess.run([str(Path(binary).resolve())], env=env, capture_output=True, timeout=5)
    assert bad.returncode == 2 and b"BLOOD_INSPECT_TOKEN" in bad.stderr
    with listener(binary, BLOOD_OBSERVE="0") as (port, _):
        for path in PROTECTED:
            assert http_request(port, path)[0] == 404


def inspect(binary):
    key, token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with listener(binary, BLOOD_INSPECT_TOKEN=key, BLOOD_SOCKET_TOKEN=token, BLOOD_OBSERVE="1") as (port, _):
        for path in PROTECTED:
            for headers in ({}, {"Authorization": "Bearer " + token}):
                status, body, response = http_request(port, path, headers=headers)
                assert status == 401 and not body and response["Cache-Control"] == "no-store"
            status, _, _ = http_request(port, path, "POST", headers={"Authorization": "Bearer " + key})
            assert status == 405
        basic = base64.b64encode(("operator:" + key).encode()).decode()
        assert http_request(port, PAGE, headers={"Authorization": "Basic " + basic})[0] == 200

        for resource in ("peers", "memberships"):
            for value in ("0", "invalid"):
                path = f"/_inspect/{resource}/{value}"
                assert http_request(port, path, headers={"Authorization": "Bearer " + key})[0] == 400
        empty_page = read(port, key, PAGE)
        path = "/_inspect/memberships/100/view"
        auth = {"Authorization": "Bearer " + key}
        status, body, headers = http_request(port, path, headers=auth)
        assert status == 202 and headers["Refresh"] == "1; url=" + path + "?once"
        assert b"next turn" in body and headers["Cache-Control"] == "no-store"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            status, body, headers = http_request(port, path + "?once", headers=auth)
            assert "Refresh" not in headers and headers["Cache-Control"] == "no-store"
            if status == 404:
                assert b"This ID was absent" in body
                break
            assert status == 202
            time.sleep(.025)
        else:
            raise AssertionError("missing membership lookup never completed")
        for label in ("No local sockets", "No local memberships", "No events recorded", 'class="be-eagle"',
                      'class="be-illustration"'):
            assert label in empty_page, label

        def new_poll():
            status, data, _ = http_request(
                port, "/socket/longpoll?vsn=2.0.0&name=SensitivePoll&private=SensitiveQuery",
                headers={"X-Phoenix-AuthToken": token, "Cookie": "token=SensitiveCookie"},
            )
            assert status == 200
            return json.loads(data)

        with Client(port, "SensitiveDenied", status=403):
            pass
        with Client(port, "SensitiveOrigin", origin="https://wrong.invalid", status=403):
            pass
        protocol = "phoenix, base64url.bearer.phx." + base64.b64encode(token.encode()).decode().rstrip("=")
        topic = "room:SensitiveTopic"
        with Client(port, "SensitiveReader", protocols=protocol) as client:
            join(client, "SensitiveJoin", topic)
            session = new_poll()
            assert session["status"] == 410
            query = "token=" + session["token"]
            assert poll(port, query, ["2", "2", topic, "phx_join", {}])[0] == 200
            assert_reply(poll(port, query)[2][0], "2")
            assert client.receive()[3] == "presence_diff"
            client.send(["SensitiveJoin", "3", topic, "message", {"body": "SensitiveBody"}])
            assert_reply(client.receive(), "3")
            assert client.receive()[3] == "message"
            assert poll(port, query)[2][0][3] == "message"
            assert poll(port, query, ["SensitiveBatch"])[0] == 400
            active = sample_until(port, key, lambda s: s["inventory"]["memberships"] == 2)
            counts = active["counts"]
            assert counts["connects"] == counts["joins"] == 2
            assert counts["dispatches"] == 1 and counts["failures"] == 3
            inventory = active["inventory"]
            assert inventory["connected"] == inventory["subscribed"] == 2
            assert inventory["channels"] == 1 and not inventory["truncated"]
            assert len({row["channel"] for row in inventory["joins"]}) == 1
            assert {s["id"] for s in inventory["sockets"]} == {m["peer"] for m in inventory["joins"]}
            assert {row["transport"] for row in inventory["sockets"]} == {"LongPoll", "WebSocket"}
            events = [row["event"] for row in active["recent"]]
            assert {e["cause"] for e in events if e["operation"] == "Failure"} == {"Denied", "Origin", "Batch"}
            assert {e["channel"] for e in events if e["operation"] in ("Join", "Dispatch")} == {
                inventory["joins"][0]["channel"]
            }
            readers = {row["transport"]: row["id"] for row in inventory["sockets"]}
            memberships = {}
            for peer in readers.values():
                detail = read_peer(port, key, peer)
                assert detail["status"] == "Connected" and not detail["truncated"]
                assert detail["socket"]["id"] == peer and detail["socket"]["memberships"] == 1
                assert detail["pending_joins"] == 0 and len(detail["joins"]) == 1
                assert detail["joins"][0]["channel"] == inventory["joins"][0]["channel"]
                number = detail["joins"][0]["membership"]
                memberships[number] = peer
                match = read_peer(port, key, number, membership=True)
                assert match["socket"]["id"] == peer and match["joins"] == detail["joins"]
                assert match["status"] == "Connected" and not match["truncated"]
                for private in (key, token, "Sensitive", session["token"], protocol, basic):
                    assert private not in json.dumps([detail, match])
            assert len(memberships) == 2 and min(memberships) > 0
            for _ in range(7):
                assert new_poll()["status"] == 410
            assert new_poll()["status"] == 500
            for path in (PAGE, DATA, METRICS):
                raw = read(port, key, path)
                for private in (key, token, "Sensitive", session["token"], protocol, basic):
                    assert private not in raw, f"private field leaked at {path}"
            page = read(port, key, PAGE)
            assert "Socket inventory" in page and "Local sockets" in page and "<script" not in page
            metrics = read(port, key, METRICS)
            assert 'blood_eagle_channel_events_total{operation="overload"} 1\n' in metrics
            assert 'blood_eagle_channel_events_total{operation="dispatch"} 1\n' in metrics
            assert poll(port, query, ["2", "4", topic, "phx_leave", {}])[0] == 200
            assert client.receive()[3] == "presence_diff"
            client.send(["SensitiveJoin", "5", topic, "phx_leave", {}])
            assert_reply(client.receive(), "5")
        idle = sample_until(port, key, lambda s: s["inventory"]["connected"] == 8
                            and s["inventory"]["memberships"] == 0)
        assert idle["counts"]["leaves"] == 2 and idle["counts"]["disconnects"] == 1
        assert idle["counts"]["overloads"] == 1 and not idle["inventory"]["joins"]
        gone = read_peer(port, key, readers["WebSocket"], 404)
        assert gone["status"] == "Absent" and not gone["truncated"] and not gone["joins"]
        # Both readers left the topic. The LongPoll socket itself is still connected.
        for number in memberships:
            assert read_peer(port, key, number, 404, membership=True) == gone
        live = read_peer(port, key, readers["LongPoll"])
        assert live["status"] == "Connected" and live["socket"]["memberships"] == 0
        for _ in range(35):
            assert new_poll()["status"] == 500
        bounded = sample_until(port, key, lambda s: s["counts"]["overloads"] == 36)
        assert len(bounded["recent"]) == 32 and bounded["counts"]["dropped"] == 0
        assert {row["event"]["cause"] for row in bounded["recent"]} == {"Capacity"}


def draining(binary):
    key = secrets.token_urlsafe(32)
    for interrupted in (False, True):
        interval = 5000 if interrupted else 200
        options = dict(BLOOD_INSPECT_TOKEN=key, BLOOD_OBSERVE="1", BLOOD_DRAIN_MS="18000",
                       BLOOD_WS_DRAIN_BATCH="2", BLOOD_WS_DRAIN_INTERVAL_MS=str(interval))
        with listener(binary, capture_output=True, **options) as (port, process), ExitStack() as stack:
            waiting = connected(stack, port, 5)
            status, token, _ = poll(port, "name=SensitivePoll")
            assert status == 410 and token
            active = sample_until(port, key, lambda s: s["inventory"]["connected"] == 6)
            assert active["counts"]["connects"] == 6
            process.terminate()
            if interrupted:
                while len(waiting) > 3:
                    next_batch(waiting)
                assert len(waiting) == 3
                process.terminate()
            else:
                while waiting:
                    next_batch(waiting)
            assert process.wait(timeout=4) == 0
            raw = process.stdout.read().decode()
            assert key not in raw and token not in raw and "SensitivePoll" not in raw
            report = json.loads(raw)
            elapsed = report.pop("elapsed_ms")
            if not interrupted:
                assert elapsed >= 350
            assert report == {
                "phase": "Interrupted" if interrupted else "Complete", "total": 5,
                "already_closing": 0, "groups": 3, "batch_size": 2, "interval_ms": interval,
                "released": 2 if interrupted else 5, "forced": 3 if interrupted else 0,
            }, report


if __name__ == "__main__":
    authentication(sys.argv[1])
    inspect(sys.argv[1])
    draining(sys.argv[1])
    print("Passed protected inventory, peer lookup, lifecycle, redaction, bounded history and shutdown reports.")
