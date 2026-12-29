"""Separate the cost of counting inbound JSON values from materializing them."""

import argparse
from contextlib import closing
import http.client
import json
import sys

sys.dont_write_bytecode = True
from bench import time_requests
from listener import HOST, encode, listener, poll


def operation(port, conn, values, accept):
    status, token, _ = poll(port, "token=null&name=reader")
    assert status == 410 and token
    path = "/socket/longpoll?vsn=2.0.0&token=" + token
    body = encode([None, "1", "phoenix", "heartbeat", {"numbers": [0] * values}])

    def exchange():
        conn.request("POST", path, body, {"Content-Type": "application/x-ndjson"})
        posted = conn.getresponse()
        data = posted.read()
        assert posted.status == 200
        if not accept:
            return data, b""
        conn.request("GET", path)
        pending = conn.getresponse()
        assert pending.status == 200
        return data, pending.read()

    expected = exchange()
    assert json.loads(expected[0])["status"] == (200 if accept else 413)
    if accept:
        assert json.loads(expected[1])["status"] == 200

    def repeat(_):
        assert exchange() == expected

    return repeat


def measure(binary, samples):
    # Each message includes eight values for the envelope, key and array.
    for mode in ("plain", "count", "reject", "reject", "count", "plain"):
        settings = {} if mode == "plain" else {"BLOOD_JSON_VALUES": "12008" if mode == "count" else "64"}
        with listener(binary, BLOOD_HTTP_REQUESTS="100000", **settings) as (port, process):
            for values in (16, 12000):
                if mode == "reject" and values == 16:
                    continue
                with closing(http.client.HTTPConnection(HOST, port, timeout=5)) as conn:
                    request = operation(port, conn, values, mode != "reject")
                    yield {
                        "mode": mode,
                        "values": 8 + values,
                        "requests_per_operation": 1 if mode == "reject" else 2,
                        **time_requests(request, samples, process.pid),
                    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=100)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    print(json.dumps(list(measure(args.binary, args.samples))))
