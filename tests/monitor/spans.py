"""Exercise real dispatch spans on inline, worker and unmatched requests."""

import json
import os
import socket
import subprocess
import sys
from contextlib import closing
from http.client import HTTPConnection
from tempfile import TemporaryFile
from time import monotonic, sleep

sys.dont_write_bytecode = True
from listener import BINARY, HOST, PRIVATE

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
SPAN = "00f067aa0ba902b7"
HEADER = f"00-{TRACE}-{SPAN}-01"


def exercise(mode, repeat=0, logging="off"):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_LOG=logging, BLOOD_SPANS=mode)
    with TemporaryFile() as output, subprocess.Popen([BINARY], env=env, stdout=output,
                                                     stderr=subprocess.PIPE) as server:
        try:
            deadline = monotonic() + 12
            while server.poll() is None and monotonic() < deadline:
                try:
                    with socket.create_connection((HOST, port), timeout=1):
                        break
                except ConnectionRefusedError:
                    sleep(.02)
            else:
                raise AssertionError("span monitor failed to start")
            with closing(HTTPConnection(HOST, port, timeout=5)) as conn:
                for path, status, duplicate in [
                    ("/health", 200, False),
                    ("/wait/7", 303, False),
                    (f"/unknown/{PRIVATE}", 404, True),
                ] + [("/health", 200, False)] * repeat:
                    conn.putrequest("GET", f"{path}?q={PRIVATE}")
                    conn.putheader("traceparent", HEADER)
                    if duplicate:
                        conn.putheader("Traceparent", HEADER)
                    conn.putheader("Cookie", f"sid={PRIVATE}")
                    conn.endheaders()
                    reply = conn.getresponse()
                    reply.read()
                    assert reply.status == status
                    assert reply.getheader("traceparent") is None
        finally:
            server.terminate()
            _, err = server.communicate(timeout=12)
            assert server.returncode == 0, err
        output.seek(0)
        raw = output.read()
        assert PRIVATE.encode() not in raw + err
        rows = [json.loads(line) for line in raw.splitlines()]
        if logging == "on":
            counts = rows.pop(0)
            events = [json.loads(line) for line in err.splitlines()]
            assert counts["drained"] == counts["accepted"] == len(events) == 3
            assert [event["fields"]["request_id"] for event in events] == [1, 2, 3]
            assert all(event["msg"] == "endpoint.stop" for event in events)
        else:
            assert not err
        if mode == "off":
            assert not rows
            return
        dropped = rows.pop()["span_records_dropped"]
        if repeat:
            assert 0 < len(rows) <= 256 and dropped > 0, (len(rows), dropped)
            return
        assert len(rows) == 6 and dropped == 0
        for i, (route, status) in enumerate([("/health", 200), ("/wait/{ms}", 303), ("unmatched", 404)]):
            start, stop = rows[2*i:2*i+2]
            assert start["kind"] == "span_begin" and stop["kind"] == "span_end"
            assert start["msg"] == "endpoint.dispatch" and start["target"] == "eagle.endpoint"
            assert start["fields"] == {"request_id": i + 1, "method": "GET", "route": route}
            assert stop["fields"]["status"] == status and stop["duration_ns"] >= 0
            if route == "unmatched":
                assert stop["fields"]["failure_source"] == "routing"
                assert stop["fields"]["failure_status"] == 404
            else:
                assert "failure_source" not in stop["fields"] and "failure_status" not in stop["fields"]
            assert start["span_id"] == stop["span_id"] and start["trace_id"] == stop["trace_id"]
            if mode == "upstream" and i != 2:
                assert start["trace_id"] == TRACE and start["parent_id"] == SPAN
                assert start["span_id"] != SPAN
            else:
                assert "parent_id" not in start and start["trace_id"] != TRACE
        assert len({r["span_id"] for r in rows}) == 3


if __name__ == "__main__":
    for policy in ("off", "local", "upstream"):
        exercise(policy)
    exercise("upstream", logging="on")
    exercise("upstream", repeat=150)
    print("Checked dispatch spans, trust policy, duplicate headers, privacy and bounded storage.")
