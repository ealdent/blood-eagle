"""Exercise generated test identities on one HTTP/1.1, HTTP/2 and channel listener."""

import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory

from fresh import check_budget, command, describe, eagle, listener
import vitals


def create(root, revision=None, layout="basic", *, route_workers=False, admission=False, reserve=False):
    if layout == "combined":
        project = vitals.create(root, revision, True, route_workers=route_workers, admission=admission)
        if reserve:
            eagle(project, "gen.vitals", "--reserve-worker")
    else:
        assert not (admission or reserve), "admission reporting requires --layout combined"
        args = ["--rev", revision] if revision else []
        if route_workers:
            args.extend(["--route-workers", "1"])
        if layout == "linked":
            args.extend(["--workspace", "--max-worker-delay-ms", "5000", "--db-wait-ms", "1200", "--linked-reads"])
        eagle(root, "new", "shop", *args)
        project = root / "shop"
    ledger = project / "eagle.json"
    saved = ledger.read_bytes()
    preview = describe(project, "plan", "--source", "gen.https")
    assert "read_https_identity" in json.dumps(preview) and ledger.read_bytes() == saved
    eagle(project, "gen.https")
    eagle(project, "gen.https", code=2)
    if layout == "basic":
        eagle(project, "gen.release")
    if layout == "linked":
        eagle(project, "gen.json", "Library", "Book", "books", "title")
    if layout == "channels":
        eagle(project, "gen.channel", "Room")
    assert describe(project, "doctor", "--modules", "--json")["ok"]
    assert "secure_transport.blood" in eagle(project, "guide")
    return project


def rejected(app, server, env, mode, status):
    result = subprocess.run([server, mode], capture_output=True, timeout=10, cwd=app,
                            env=dict(os.environ, **env))
    assert result.returncode == status and b"BLOOD_TLS_KEY" in result.stderr
    assert b"private-test-key" not in result.stderr + result.stdout
    assert b"BEGIN " not in result.stderr + result.stdout


def exercise(app, binary, layout):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        eagle(root, "gen.cert", "localhost")
        certs = root / "build/cert"
        ca = certs / "ca.pem"
        env = dict(BLOOD_TLS_CERT=str(certs / "cert.pem"), BLOOD_TLS_KEY=str(certs / "key.pem"),
                   BLOOD_MAIL_PATH=str(root / "outbox"), BLOOD_AUTH_PATH=str(root / "journal"),
                   BLOOD_VITALS_EMAIL="operator@example.test", BLOOD_DB_PATH=str(root / "shop.sqlite3"),
                   BLOOD_THREADS="2", BLOOD_WORKERS="3", BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip())
        config = describe(app, "config", "--app", binary, **env)
        assert "pem" not in json.dumps(config) and config["workers"] == 3
        features = json.loads((app / "eagle.json").read_text())["features"]
        if any("reserve_worker" in f.get("options", []) for f in features):
            assert config["vitals_workers"] == config["vitals_max_in_flight"] == 1
        broken = dict(env, BLOOD_TLS_KEY=str(root / "private-test-key"))
        # Inspection reports the source of an input without opening its path.
        explanation = eagle(app, "config", "--app", binary, "--explain", **broken)
        inspected = eagle(app, "inspect", "GET", "/?name=hidden", "--capacity", "--app", binary, **broken)
        for key in ("BLOOD_VITALS_EMAIL", "BLOOD_TLS_KEY", "BLOOD_TLS_CERT", "BLOOD_AUTH_PATH",
                    "BLOOD_MAIL_PATH", "BLOOD_DB_PATH", "BLOOD_SESSION_KEY"):
            assert broken[key] not in explanation and broken[key] not in inspected
        assert "hidden" not in inspected
        report = json.loads(explanation)
        budget = check_budget(report, config)
        home = json.loads(inspected)
        assert home["limit"] == budget["application"] and home.get("per_key") == budget["per_key"]
        assert home.get("max_worker_delay_ms") == config.get("max_worker_delay_ms")
        if budget["vitals"]:
            for route in ("/vitals", "/vitals/sockets/metrics.json"):
                preview = describe(app, "inspect", "GET", route, "--capacity", "--app", binary, **broken)
                assert preview["pool"] == "vitals" and preview["limit"] == budget["vitals"]
                assert not preview.get("per_key")
        assert report["tls"] and report["protocols"] == ["http/1.1", "h2"]
        assert report["channels"] == (layout in ("channels", "combined"))
        fields = {item["key"]: item for item in report["inputs"]}
        assert fields["BLOOD_WORKERS"]["value"] == config["workers"]
        capped = "route_workers" in json.loads((app / "eagle.json").read_text())
        assert ("BLOOD_ROUTE_WORKERS" in fields) == ("route_workers" in config) == capped
        if capped:
            assert config["route_workers"] == fields["BLOOD_ROUTE_WORKERS"]["value"] == 1
            assert config["route_max_in_flight"] == fields["BLOOD_ROUTE_MAX_IN_FLIGHT"]["value"] == 1
        assert fields["BLOOD_RESPONSE_MS"]["value"] == config["response_ms"]
        assert fields["BLOOD_TLS_KEY"]["redacted"] and fields["BLOOD_TLS_KEY"]["value"] is None
        assert fields["BLOOD_TLS_KEY"]["source"] == "environment"
        assert ("BLOOD_VITALS_EMAIL" in fields) == (layout == "combined")
        if layout == "linked":
            assert config["max_worker_delay_ms"] == 5000
            assert fields["BLOOD_MAX_WORKER_DELAY_MS"] == dict(
                key="BLOOD_MAX_WORKER_DELAY_MS", source="default", value=5000, redacted=False)
        else:
            assert "max_worker_delay_ms" not in config and "BLOOD_MAX_WORKER_DELAY_MS" not in fields
        if layout == "combined":
            assert fields["BLOOD_VITALS_EMAIL"]["redacted"] and fields["BLOOD_SESSION_KEY"]["redacted"]
            assert fields["BLOOD_DB_WORKERS"]["value"] == 2
            assert report["database"] == "sqlite"
        rejected(app, binary, broken, "serve", 1)
        rejected(app, binary, dict(env, BLOOD_TLS_CERT=""), "serve", 1)
        rejected(app, binary, dict(env, BLOOD_PUBLIC_ORIGIN="http://localhost:4000"), "serve", 1)
        if layout in ("basic", "combined"):
            rejected(app, binary, broken, "release.check", 2)
        if layout == "combined":
            assert not (root / "journal").exists() and not (root / "shop.sqlite3").exists()
            (root / "journal").mkdir(mode=0o700)
            (root / "outbox").mkdir(mode=0o700)
        if layout in ("basic", "combined"):
            eagle(app, "release.check", "--app", binary, **env, BLOOD_PUBLIC_ORIGIN="https://localhost")
        context = ssl.create_default_context(cafile=ca)
        context.set_alpn_protocols(["http/1.1"])
        with listener(app, binary, **env) as port:
            # The same port must never serve a plaintext application response.
            with socket.create_connection(("127.0.0.1", port), timeout=5) as plain:
                plain.sendall(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                try:
                    assert not plain.recv(256).startswith(b"HTTP/")
                except ConnectionResetError:
                    pass
            client = http.client.HTTPSConnection("localhost", port, context=context, timeout=10)
            try:
                client.connect()
                assert client.sock.version() == "TLSv1.3"
                assert client.sock.selected_alpn_protocol() == "http/1.1"
                for path, accept in [("/health", "*/*"), ("/", "text/plain"), ("/", "text/html"), ("/health", "*/*")]:
                    client.request("GET", path, headers={"Accept": accept})
                    response = client.getresponse()
                    assert response.status == 200, (path, response.status)
                    text = response.read()
                    if path == "/health":
                        assert text == b"ok"
                    elif accept == "text/plain":
                        assert text == b"Welcome to shop!\n"
                    else:
                        assert b"be-voyage" in text
            finally:
                client.close()
            subprocess.run(["node", str(Path(__file__).with_suffix(".mjs")), str(certs), str(port), layout],
                           env=dict(os.environ, BLOOD_PORT=str(port), TEST_MAILBOX=env["BLOOD_MAIL_PATH"],
                                    TEST_ADMISSION="on" if any(f["kind"] == "vitals" and "admission" in f.get("options", [])
                                                               for f in features) else "off"),
                           timeout=120, check=True)
        assert "key.pem" not in json.dumps(describe(app, "routes", "--app", binary))


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    selected = sys.argv[sys.argv.index("--layout") + 1] if "--layout" in sys.argv else "basic"
    assert selected in ("basic", "linked", "channels", "combined")
    os.environ.pop("BLOOD_PUBLIC_ORIGIN", None)
    with TemporaryDirectory() as tmp:
        target = create(Path(tmp), revision, selected, route_workers="--route-workers" in sys.argv,
                        admission="--admission" in sys.argv, reserve="--reserve-worker" in sys.argv)
        eagle(target, "deps")
        eagle(target, "test")
        server = target / "server"
        command(target, "blood", "build", "shop.main", "--dev", "--frozen", "--all-errors", "-o", server)
        exercise(target, server, selected)
        print("Verified generated HTTPS over HTTP/1.1 and HTTP/2 for", selected)
