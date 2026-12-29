"""Transport cost on localhost with a verified temporary certificate."""

import argparse
from contextlib import closing
import http.client
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from bench import time_requests
from listener import Client, assert_reply
from secure import certificate, context, request, serving


def samples(port, pid, trust, count):
    def connection():
        return http.client.HTTPSConnection("localhost", port, timeout=10, context=trust)

    def fresh(_):
        with closing(connection()) as conn:
            assert request(conn, headers={"Connection": "close"})[0] == b"ok"

    with closing(connection()) as conn, Client(port, "reader", tls=trust) as reader:
        def reused(_):
            assert request(conn)[0] == b"ok"

        def heartbeat(i):
            ref = str(i)
            reader.send([None, ref, "phoenix", "heartbeat", {}])
            assert_reply(reader.receive(), ref)

        for scenario, operation in (("https_fresh", fresh), ("https_reused", reused), ("wss", heartbeat)):
            result = time_requests(operation, count, pid)
            yield {"scenario": scenario, **result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server")
    parser.add_argument("--samples", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.samples <= 900:
        parser.error("samples must be from 1 to 900")
    with TemporaryDirectory() as directory:
        cert, key = certificate(Path(directory))
        with serving(args.server, cert, key, "") as (port, pid):
            cases = list(samples(port, pid, context(cert), args.samples))
    print(json.dumps({
        "driver": "Sequential Python loopback client including TLS and response validation",
        "cases": cases,
    }, indent=2))
