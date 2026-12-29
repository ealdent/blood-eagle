"""Verify approved subprotocols and bounded private connection metadata."""

import base64
import json
import secrets
import sys

sys.dont_write_bytecode = True
from listener import Client, http_request, join, listener


def verify(binary):
    reader = [("X-Reader", "ada")]
    with listener(binary, BLOOD_CONNECT_INFO="0") as (port, _):
        # A custom application header is ignored without opt-in.
        with Client(port, "sam", extra_headers=reader, protocols="other", expected_protocol=None) as client:
            assert set(join(client)) == {"sam"}
    with listener(binary, BLOOD_CONNECT_INFO="1") as (port, _):
        with Client(port, "ada", extra_headers=reader, protocols="phoenix, books.v2",
                    expected_protocol="books.v2") as client:
            assert set(join(client)) == {"ada"}
        with Client(port, "ada", protocols=None, expected_protocol=None):
            pass
        for names in ("unsupported", "phoenix, phoenix", "PHOENIX", "space here", "z," * 32 + "phoenix"):
            with Client(port, "ada", protocols=names, status=400):
                pass
        # The demo application requires the matching field for books.v2.
        with Client(port, "ada", protocols="books.v2", status=403):
            pass
        with Client(port, "sam", extra_headers=reader, status=403):
            pass
        with Client(port, "ada", extra_headers=reader + [("x-reader", "ada")], status=400):
            pass
        # 8+3 bytes for x-reader and 10+107 bytes for tracestate.
        with Client(port, "ada", extra_headers=reader + [("TraceState", "x" * 107)]):
            pass
        with Client(port, "ada", extra_headers=reader + [("TraceState", "x" * 108)], status=400):
            pass
        path = "/socket/longpoll?vsn=2.0.0&name=ada"
        status, _, headers = http_request(port, path, "OPTIONS")
        assert status == 204
        names = headers["Access-Control-Allow-Headers"].lower().split(", ")
        assert names[-3:] == ["x-reader", "traceparent", "tracestate"]
        assert "x-other" not in names
        status, data, _ = http_request(port, path, headers={"X-Reader": "other"})
        assert status == 200 and json.loads(data)["status"] == 403
        status, data, _ = http_request(port, path, headers={"X-Reader": "ada"})
        assert status == 200 and json.loads(data)["status"] == 410
        assert http_request(port, path, headers={"Traceparent": "t" * 129})[0] == 400
    token = secrets.token_urlsafe(32)
    credential = "base64url.bearer.phx." + base64.b64encode(token.encode()).decode().rstrip("=")
    with listener(binary, BLOOD_CONNECT_INFO="2", BLOOD_SOCKET_TOKEN=token) as (port, _):
        with Client(port, "ada", protocols=None, status=400):
            pass
        with Client(port, "ada", protocols=credential, status=400):
            pass
        with Client(port, "ada", protocols="phoenix, " + credential) as client:
            assert set(join(client)) == {"ada"}
        # The selected application protocol and credential are independent.
        with Client(port, "ada", protocols="phoenix, " + credential + ", books.v2",
                    extra_headers=reader, expected_protocol="books.v2") as client:
            assert set(join(client)) == {"ada"}
    print("WebSocket protocol preference, Phoenix credentials and private header admission passed.")


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "build/chat")
