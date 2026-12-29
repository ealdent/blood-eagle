"""Exercise structured logs, field privacy, loss accounting and bounded admission."""

from contextlib import closing
import fcntl
from http.client import HTTPConnection
import json
import os
import socket
import subprocess
import sys
from time import monotonic, sleep

sys.dont_write_bytecode = True
from listener import HOST, BINARY, PRIVATE


def exercise():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_LOG="on")
    with subprocess.Popen([BINARY], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as server:
        try:
            # Keep stderr unread until after all requests. Constrain this
            # test pipe to one page so the writer stalls deterministically.
            size = fcntl.fcntl(server.stderr, fcntl.F_SETPIPE_SZ, 4096)
            deadline = monotonic() + 15
            while server.poll() is None and monotonic() < deadline:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(.025)
            else:
                raise AssertionError("monitor failed to start")
            count = size // 100 + 128
            with closing(HTTPConnection(HOST, port, timeout=5)) as conn:
                def get(path, status):
                    conn.request("GET", path, headers={
                        "X-Extra": PRIVATE, "Cookie": "test=" + PRIVATE, "Authorization": "Bearer " + PRIVATE
                    })
                    response = conn.getresponse()
                    data = response.read()
                    assert response.status == status, (response.status, data[:128])
                    return int(response.getheader("X-Request-Id")), data

                invalid, _ = get("/wait/" + PRIVATE + "?secret=" + PRIVATE, 400)
                missing, _ = get("/" + PRIVATE, 404)
                for _ in range(count):
                    assert get("/health", 200)[1] == b"ok"
                _, stats = get("/metrics.json", 200)
                assert json.loads(stats)["total"]["requests"] == count + 2

            server.terminate()
            output, lines = server.communicate(timeout=10)
            assert server.returncode == 0, (server.returncode, lines[:400])
        finally:
            if server.poll() is None:
                server.kill()
                server.communicate()
    assert PRIVATE.encode() not in lines
    records = [json.loads(line) for line in lines.splitlines()]
    counts = json.loads(output)
    assert counts["drained"] == counts["accepted"] == len(records), counts
    assert counts["queued"] == counts["closed"] == counts["invalid"] == 0, counts
    assert counts["full"] > 0 and counts["accepted"] + counts["full"] == count + 3, counts
    assert all(row["target"] == "eagle" and row["msg"] == "endpoint.stop" for row in records)
    assert [entry["fields"]["request_id"] for entry in records[:2]] == [invalid, missing]
    assert records[0]["fields"]["route"] == "/wait/{ms}" and records[0]["fields"]["status"] == 400
    assert records[1]["fields"]["failure_source"] == "routing"
    assert records[1]["fields"]["failure_status"] == records[1]["fields"]["status"] == 404
    for row in [records[0], records[2]]:
        assert not {"failure_source", "failure_status"}.intersection(row["fields"])
    assert records[0]["fields"]["worker_timed"] is True
    assert records[0]["fields"]["worker_delay_ms"] >= 0
    assert records[2]["fields"]["worker_timed"] is False
    assert records[0]["level"] == records[1]["level"] == "warn"
    assert records[-1]["level"] == "info"
    print("All HTTP requests completed while the log writer stalled", counts)


if __name__ == "__main__":
    exercise()
