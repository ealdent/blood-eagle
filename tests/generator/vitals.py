"""Check the private Vitals dashboard on standalone and combined applications."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

from fields import User
from fresh import command, describe, eagle, listener
from resources import Inputs
from pulse_push import join, socket_for


REPORTS = {"/vitals": "page", "/vitals/metrics.json": "snapshot", "/vitals/metrics": "prometheus"}
SOCKET_REPORTS = {"/vitals/sockets": "socket_page", "/vitals/sockets/metrics.json": "socket_snapshot",
                  "/vitals/sockets/metrics": "socket_prometheus"}
OPERATOR = "operator@example.test"


def create(root, revision=None, combined=False, *, route_workers=False, admission=False, failures=False):
    layout = ["--split", "--typed", "--binary-id", "--db-workers", "2", "--db-wait-ms", "1200",
              "--linked-reads"] if combined else ["--workspace"]
    if route_workers:
        layout.extend(["--route-workers", "1"])
    if revision:
        layout.extend(["--rev", revision])
    eagle(root, "new", "shop", *layout)
    app = root / "shop"
    ledger = app / "eagle.json"
    saved = ledger.read_bytes()
    eagle(app, "gen.vitals", code=2)
    assert ledger.read_bytes() == saved
    eagle(app, "gen.auth", "Accounts", "User", "users",
          *(["--persistent", "--default-scope"] if combined else []))
    before = ledger.read_bytes()
    preview = describe(app, "plan", "--source", "gen.vitals")
    assert ledger.read_bytes() == before and "vitals_allowed" in json.dumps(preview)
    flags = ["--admission"] if admission else []
    if failures:
        flags.append("--failures")
    eagle(app, "gen.vitals", *([] if combined else flags))
    eagle(app, "gen.vitals", code=2)
    eagle(app, "gen.vitals", "--sockets", code=2)
    if combined:
        original = app / "apps/shop/request_vitals.blood"
        edited = original.read_text() + "\n// Application-owned operator policy.\n"
        original.write_text(edited)
        eagle(app, "gen.pulse", "Library", "Book", "books", "title", "--push", "--javascript")
        eagle(app, "gen.channel", "Room", "--worker")
        eagle(app, "gen.vitals", "--sockets", *flags)
        assert original.read_text() == edited
        eagle(app, "gen.vitals", "--sockets", code=2)
        eagle(app, "gen.logger", "--sockets")
        eagle(app, "gen.release", "--docker")
    if admission:
        eagle(app, "gen.vitals", "--admission", code=2)
    if failures:
        saved = ledger.read_bytes()
        eagle(app, "gen.vitals", "--failures", code=2)
        assert ledger.read_bytes() == saved
        # Change only this fixture's app-owned handler. A hook turns the
        # reported refusal into a redirect, leaving its original cause intact.
        source = app / ("apps/shop/app.blood" if combined else "app.blood")
        before = source.read_text()
        anchor = "        tx.response = match route.id {"
        assert before.count(anchor) == before.count("    fn leave(step:") == 1
        source.write_text(before.replace(anchor, '''        if route.id == 2 && req.header("X-Test-Report") == .Some("reject") {
            tx.reject(http.Response.empty(403))
            return
        }
''' + anchor).replace("    fn leave(step:", '''    fn before_send(_req: http.Request, mut tx: endpoint.Exchange) {
        if tx.failure == .Some(.Rejected(403)) {
            tx.response = http.Response.status(303).with_header("Location", "/")
        }
    }
    fn leave(step:'''))
    assert describe(app, "doctor", "--modules", "--json")["ok"]
    assert "request_vitals.blood" in eagle(app, "guide")
    return app


def check(user, path, status, headers=None):
    body, received = user.issue("GET", path, headers=headers, status=status)
    assert received["Cache-Control"] == "private, no-store"
    assert received["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "Cookie" in received["Vary"]
    if status != 200:
        assert not body
    else:
        assert OPERATOR.encode() not in body and b"reader@example.test" not in body
        assert b"discard_this_value" not in body
    return body, received


def check_sockets(viewer, port):
    with socket_for(port, viewer) as connection:
        join(connection)
        deadline = time.monotonic() + 5
        while True:
            body, headers = check(viewer, "/vitals/sockets/metrics.json", 200)
            assert headers["Content-Type"].startswith("application/json")
            report = json.loads(body)
            if report["inventory"]["memberships"] == 1:
                break
            assert time.monotonic() < deadline, report["counts"]
            time.sleep(0.03)
        assert report["counts"]["joins"] == 1 and len(report["recent"]) <= 32
        assert report["inventory"]["sockets"][0]["transport"] == "WebSocket"
        html, _ = check(viewer, "/vitals/sockets", 200)
        assert b"Socket inventory" in html and b"WebSocket" in html and b"<script" not in html
        text, headers = check(viewer, "/vitals/sockets/metrics", 200)
        assert b'blood_eagle_channel_events_total{operation="join"} 1\n' in text
        assert b"blood_eagle_sockets 1\n" in text and "version=0.0.4" in headers["Content-Type"]
        for output in [html, body, text]:
            assert b"pulse/book" not in output
            for cookie in viewer.cookies.values():
                assert cookie.value.encode() not in output


def inspect(app, binary, reports):
    report = describe(app, "routes", "--check", "--app", binary)
    assert report["verified"] == report["checked"] and not report["errors"]
    for path, operation in reports.items():
        info = describe(app, "inspect", "GET", path, "--app", binary)
        assert info["handler"] == "vitals." + operation
        assert "vitals_allowed" in json.dumps(info) and "request_account" in json.dumps(info)


def exercise(app, binary, combined):
    declarations = json.loads((app / "eagle.json").read_text())["features"]
    admission = any("admission" in f.get("options", []) for f in declarations if f["kind"] == "vitals")
    failures = any("failures" in f.get("options", []) for f in declarations if f["kind"] == "vitals")
    reports = REPORTS | SOCKET_REPORTS if combined else REPORTS
    inspect(app, binary, reports)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        mail = root / "outbox"
        env = dict(BLOOD_MAIL_PATH=str(mail), BLOOD_AUTH_PATH=str(root / "journal"),
                   BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(),
                   BLOOD_DB_PATH=str(root / "shop.sqlite3"), BLOOD_THREADS="2", BLOOD_WORKERS="3")
        bad = "wrong-format-value"
        clean_env = dict(os.environ, **env)
        clean_env.pop("BLOOD_VITALS_EMAIL", None)
        malformed = subprocess.run([binary, "serve"], cwd=app, capture_output=True, timeout=10,
                                   env=dict(clean_env, BLOOD_VITALS_EMAIL=bad))
        assert malformed.returncode != 0
        assert b"BLOOD_VITALS_EMAIL" in malformed.stderr and bad.encode() not in malformed.stderr
        if combined:
            release = dict(env, BLOOD_PUBLIC_ORIGIN="https://example.test")
            eagle(app, "release.check", "--app", binary, **release, BLOOD_VITALS_EMAIL=OPERATOR)
            eagle(app, "release.check", "--app", binary, **release, BLOOD_VITALS_EMAIL=bad, code=2)
        # An unset policy hides all surfaces. The flag does not affect health.
        with listener(app, binary, **env) as port:
            client = User(port)
            client.issue("GET", "/health")
            for path in reports:
                check(client, path, 404)
        enabled = dict(env, BLOOD_VITALS_EMAIL="Operator@EXAMPLE.test")
        with listener(app, binary, **enabled) as port:
            viewer, reader = User(port), User(port)
            for path in reports:
                check(reader, path, 401)
            reader.login("reader@example.test", mail)
            viewer.login(OPERATOR, mail)
            for path in reports:
                check(reader, path, 403)
                check(viewer, path, 403, {"Origin": "https://unrelated.example"})
            viewer.issue("GET", "/health?private=discard_this_value")
            if failures:
                viewer.issue("GET", "/discard_this_value", status=404)
                viewer.issue("GET", "/health", headers={"X-Test-Report": "reject"}, status=303)
            page, _ = check(viewer, "/vitals", 200)
            assert b"be-voyage" in page and b"GET /health" in page and b"<script" not in page
            snapshot, headers = check(viewer, "/vitals/metrics.json", 200)
            assert headers["Content-Type"].startswith("application/json")
            state = json.loads(snapshot)
            assert state["active"] >= 1 and sum(state["duration"]) == state["total"]["requests"]
            rows = {row["route"]: row["counts"] for row in state["routes"] if row["method"] == "GET"}
            assert rows["/health"]["worker_samples"] == 0
            assert rows["/vitals"]["worker_samples"] >= 1 and rows["/vitals"]["client_errors"] >= 2
            text, headers = check(viewer, "/vitals/metrics", 200)
            assert b"blood_eagle_requests_total " in text and "version=0.0.4" in headers["Content-Type"]
            assert (b'href="/vitals/sockets"' in page) == combined
            assert ("failures" in state["total"]) == (b"Reported failures" in page) == failures
            assert (b"blood_eagle_failures_total{" in text) == failures
            if failures:
                assert state["unlabelled_failures"]["routing"] >= 1
                assert rows["/health"]["client_errors"] == 0
                assert rows["/health"]["failures"] == {"routing": 0, "rejected": 1, "fallback": 0}
                assert rows["/vitals"]["failures"]["rejected"] == 0
                assert b"Routing 0 " in page and b"Rejected 1 " in page
                assert b'blood_eagle_route_failures_total{method="GET",route="/health",source="rejected"} 1\n' in text
            assert ("admission" in state) == (b"Worker refusals" in page) == admission
            assert (b"blood_eagle_worker_refusals_total " in text) == admission
            assert ("occupancy" in state) == (b"Worker requests in flight" in page) == admission
            assert (b"blood_eagle_worker_peak_in_flight " in text) == admission
            if admission:
                assert state["admission"]["refused"] == 0
                assert state["occupancy"]["peak_in_flight"] >= 1
            if combined:
                check_sockets(viewer, port)
            viewer.token = Inputs(viewer.issue("GET", "/users/settings")[0]).values["_csrf_token"]
            viewer.form("/users/log-out", {}, 303)
            for path in reports:
                check(viewer, path, 401)
        if os.environ.get("EAGLE_BROWSER") == "1":
            browser_mail = root / "browser-post"
            with listener(app, binary, **dict(enabled, BLOOD_MAIL_PATH=str(browser_mail))) as port:
                if failures:
                    User(port).issue("GET", "/health", headers={"X-Test-Report": "reject"}, status=303)
                else:
                    User(port).issue("GET", "/health")
                subprocess.run(["node", str(Path(__file__).with_suffix(".mjs"))],
                               env=dict(os.environ, BLOOD_PORT=str(port), TEST_MAILBOX=str(browser_mail),
                                        FAILURE_REPORTS="1" if failures else "0",
                                        SOCKET_REPORTS="1" if combined else "0"),
                               timeout=90, check=True)


if __name__ == "__main__":
    revision = sys.argv[sys.argv.index("--rev") + 1] if "--rev" in sys.argv else None
    combined = "--combined" in sys.argv
    os.environ.pop("BLOOD_VITALS_EMAIL", None)
    with TemporaryDirectory() as tmp:
        target = create(Path(tmp), revision, combined, admission="--admission" in sys.argv,
                        route_workers="--route-workers" in sys.argv, failures="--failures" in sys.argv)
        eagle(target, "deps")
        eagle(target, "test")
        server = target / "server"
        command(target, "blood", "build", "shop.main", "--dev", "--frozen", "--all-errors", "-o", server)
        exercise(target, server, combined)
        print("Validated private Vitals routes, authorization, process counters and bounded exports")
