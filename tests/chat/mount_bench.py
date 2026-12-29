"""Compare path matching or browser origin policies on one chat executable."""

import argparse
from contextlib import closing
import http.client
import json
import sys

sys.dont_write_bytecode = True
from bench import time_requests, web_samples
from listener import Client, HOST, assert_reply, encode, http_request, listener


def measure(binary, samples, *, origins=False, mount_origins=False):
    # In origin mode hold the paths, request Origin and application
    # constant across both policies. Reverse the order on the second pair.
    for choice in (False, True, True, False):
        enabled = mount_origins or (choice and not origins)
        settings = {"BLOOD_NAMED_SOCKETS": str(int(enabled)), "BLOOD_HTTP_REQUESTS": "100000"}
        case = {"mounts": enabled}
        origin = None
        if origins or mount_origins:
            origin = "https://east.catalog.invalid:8443"
        if mount_origins:
            # Both paths accept the same request. Only the reader mount
            # lookup differs from inheriting the listener's exact list.
            case["reader_origin"] = "override" if choice else "inherited"
            settings["BLOOD_SOCKET_ORIGIN"] = origin
            if choice:
                settings["BLOOD_READER_ORIGIN"] = origin
        elif origins:
            case["origin"] = "subdomain" if choice else "exact"
            if choice:
                settings["BLOOD_SOCKET_SUBDOMAINS"] = "https://catalog.invalid:8443"
            else:
                settings["BLOOD_SOCKET_ORIGIN"] = origin
        headers = {"Origin": origin} if origin else {}
        with listener(binary, **settings) as (port, process):
            yield {**case, **web_samples(port, samples, process.pid, True)}
            targets = [("literal", "/socket")]
            if enabled:
                targets.append(("capture", "/readers/reader/socket"))
            for kind, prefix in targets:
                def upgrade(_):
                    with Client(port, "reader", path=prefix + "/websocket", origin=origin) as client:
                        client.send(b"\x03\xe8", 8)
                        assert client.receive(8) == b"\x03\xe8"

                yield {**case, "target": kind, "scenario": "upgrade_close",
                       **time_requests(upgrade, samples, process.pid)}

                path = prefix + "/longpoll"
                status, raw, _ = http_request(port, path + "?vsn=2.0.0&name=reader&token=null", headers=headers)
                opened = json.loads(raw)
                token = opened["token"]
                assert status == 200 and opened["status"] == 410 and token
                query = path + "?vsn=2.0.0&token=" + token
                packet = encode([None, "2", "phoenix", "heartbeat", {}])
                with closing(http.client.HTTPConnection(HOST, port, timeout=5)) as conn:
                    def heartbeat(_):
                        conn.request("POST", query, packet, headers)
                        assert json.loads(conn.getresponse().read())["status"] == 200
                        conn.request("GET", query, headers=headers)
                        result = json.loads(conn.getresponse().read())
                        assert result["status"] == 200 and len(result["messages"]) == 1
                        assert_reply(json.loads(result["messages"][0]), "2")

                    yield {**case, "target": kind, "scenario": "poll_heartbeat",
                           **time_requests(heartbeat, samples, process.pid)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("--samples", type=int, default=100)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--origins", action="store_true", help="compare exact and subdomain origin checks")
    choice.add_argument("--mount-origins", action="store_true", help="compare inherited and mount-specific rules")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    print(json.dumps(list(measure(args.binary, args.samples, origins=args.origins, mount_origins=args.mount_origins))))
