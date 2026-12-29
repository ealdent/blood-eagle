"""Measure a Phoenix POST and all its long-poll GET pages on one TCP connection."""

import argparse
from contextlib import closing
import http.client
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from bench import time_requests
from listener import HOST, TOPIC, assert_reply, encode, listener, poll


def operation(connection, query, count, max_packets=None, max_bytes=None):
    path = "/socket/longpoll?vsn=2.0.0&" + query
    headers = {"Content-Type": "application/x-ndjson"}
    messages = [
        ["1", str(i), TOPIC, "message", {
            "body": "Review " + str(i),
            "context": {"edition": 3, "pages": [1, 3, 7], "flags": ["print", "ebook"]},
        }]
        for i in range(2, count + 2)
    ]
    body = b"\n".join(encode(message) for message in messages)

    def post():
        connection.request("POST", path, body, headers)
        result = connection.getresponse()
        assert result.status == 200
        return result.read()

    def page():
        connection.request("GET", path)
        result = connection.getresponse()
        assert result.status == 200
        return result.read()

    expected = post()
    assert json.loads(expected)["status"] == 200
    pages, events = [], []
    while len(events) < count * 2:
        data = page()
        batch = json.loads(data)
        assert batch["status"] == 200 and batch["messages"]
        if max_packets is not None:
            assert len(batch["messages"]) <= max_packets
        if max_bytes is not None:
            assert len(data) <= max_bytes
        events.extend(json.loads(event) for event in batch["messages"])
        pages.append(data)
    assert len(events) == count * 2
    for i, message in enumerate(messages):
        assert_reply(events[i * 2], message[1])
        assert events[i * 2 + 1][4] == {"body": message[4]["body"], "author": "reader"}

    def repeat(_i):
        # Compare every page without parsing messages on the timed path.
        assert post() == expected
        for data in pages:
            assert page() == data

    return repeat, {"pages": len(pages), "largest_page_bytes": max(map(len, pages))}


def measure(binary, samples, max_packets=None, max_bytes=None):
    settings = dict(BLOOD_SOCKET_TOKEN="", BLOOD_HTTP_REQUESTS="100000")
    if max_packets is not None:
        settings["BLOOD_POLL_REPLY_PACKETS"] = str(max_packets)
    if max_bytes is not None:
        settings["BLOOD_POLL_REPLY_BYTES"] = str(max_bytes)
    with listener(binary, **settings) as (port, process):
        status, token, _ = poll(port, "name=reader")
        assert status == 410
        query = "token=" + token
        assert poll(port, query, ["1", "1", TOPIC, "phx_join", {}])[0] == 200
        pending = 2  # Join acknowledgement and initial presence.
        while pending > 0:
            status, _, packets = poll(port, query)
            assert status == 200 and packets
            pending -= len(packets)
        assert pending == 0
        with closing(http.client.HTTPConnection(HOST, port, timeout=5)) as connection:
            for count in (1, 16, 48):
                run, output = operation(connection, query, count, max_packets, max_bytes)
                yield {"messages": count, **output, **time_requests(run, samples, process.pid)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--samples", type=int, default=200)
    parser.add_argument("--page-packets", type=int)
    parser.add_argument("--page-bytes", type=int)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    if args.page_packets is not None and not 1 <= args.page_packets <= 65536:
        parser.error("--page-packets must be between 1 and 65536")
    if args.page_bytes is not None and not 256 <= args.page_bytes <= 16_777_216:
        parser.error("--page-bytes must fit the fixture and be between 256 and 16777216")
    print(json.dumps({
        "binary": args.binary.name,
        "driver": "Loopback HTTP keep-alive, NDJSON POST and all GET pages, 12 warmups, reply and broadcast per message",
        "page_packets": args.page_packets,
        "page_bytes": args.page_bytes,
        "cases": list(measure(args.binary, args.samples, args.page_packets, args.page_bytes)),
    }, indent=2))
