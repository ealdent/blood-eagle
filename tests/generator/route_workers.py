"""Exercise a generated HTTP route queue while a worker is deliberately parked."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from http.client import HTTPSConnection
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

sys.dont_write_bytecode = True
import fresh
from fresh import command, describe, eagle, listener, request


def create(root, revision=None, *, sockets=False, docker=False, tls=False, admission=False, keyed=True):
    flags = ["--rev", revision] if revision else []
    if keyed:
        flags.extend(["--route-workers", "1"])
    eagle(root, "new", "gate", "--no-welcome", "--max-worker-delay-ms", "0", *flags)
    app = root / "gate"
    # Hold the home route until the test explicitly releases it. This tests
    # the capacity boundary without racing against a time-to-completion.
    path = app / "app.blood"
    src = path.read_text()
    src = src.replace("needs { Features }", "needs { Features, std.sys.Fs, std.tasks.Tasks }")
    src = src.replace("    ]\n    table.append_move", '''        routes.Route {
            id: 3, method: .Get, pattern: "/other", handler: "other",
        },
    ]
    table.append_move''')
    src = src.replace(r'1 => http.Response.ok("Welcome to gate!\n"),', '''1 => slow_home(),
            3 => http.Response.ok("other"),''')
    assert "1 => slow_home()," in src and 'pattern: "/other"' in src
    if keyed:
        # Let the public bucket through the global pool without a per-key
        # limit. A route ID alone cannot predict which case applies.
        src = src.replace('id: 3, method: .Get, pattern: "/other", handler: "other",',
                          '''id: 3, method: .Get, pattern: "/other", handler: "other",
        },
        routes.Route {
            id: 4, method: .Get, pattern: "/bucket/{id}", handler: "other",''')
        src = src.replace('3 => http.Response.ok("other"),', '3 | 4 => http.Response.ok("other"),')
        src = src.replace('_req: http.Request) -> Option<u64> { .Some(route_id.to_u64()) }',
                          '''req: http.Request) -> Option<u64> {
        if route_id == 4 {
            if req.param(0) == .Some("public") { return .None }
            return .Some(1)
        }
        .Some(route_id.to_u64())
    }''')
        assert "route_id == 4" in src and 'pattern: "/bucket/{id}"' in src
    path.write_text(src + '''
priv fn slow_home() -> http.Response needs { std.sys.Fs, std.tasks.Tasks } {
    std.sys.Fs.write("started", std.bytes.of_str("yes")) ?? return http.Response.status(500)
    for _ in 0..3000 {
        if std.sys.Fs.exists("release") ?? false { return http.Response.ok("free") }
        std.tasks.sleep(std.time.millis(5)) ?? return http.Response.status(500)
    }
    http.Response.status(504)
}
''')
    if sockets:
        eagle(app, "gen.channel", "Room", "--worker")
    if admission:
        eagle(app, "gen.auth", "Accounts", "User", "users")
        eagle(app, "gen.vitals", "--admission")
    if tls:
        eagle(app, "gen.https")
    if docker:
        eagle(app, "gen.release", "--docker")
    return app


def build(app):
    eagle(app, "deps")
    binary = app / "server"
    command(app, "blood", "build", "gate.main", "--dev", "--frozen", "--all-errors", "-o", binary)
    return binary


def config(app, binary):
    env = dict(BLOOD_WORKERS="3", BLOOD_MAX_IN_FLIGHT="5")
    report = describe(app, "config", "--app", binary, **env)
    assert report["route_workers"] == report["route_max_in_flight"] == 1
    report = describe(app, "config", "--app", binary, BLOOD_ROUTE_WORKERS="2", **env)
    assert report["route_workers"] == report["route_max_in_flight"] == 2
    report = describe(app, "config", "--app", binary, "--explain",
                      BLOOD_ROUTE_MAX_IN_FLIGHT="3", **env)
    fields = {row["key"]: row for row in report["inputs"]}
    assert fields["BLOOD_ROUTE_WORKERS"]["value"] == 1
    assert fields["BLOOD_ROUTE_MAX_IN_FLIGHT"]["value"] == 3
    assert fields["BLOOD_ROUTE_MAX_IN_FLIGHT"]["source"] == "environment"
    for parallel, total in [("0", "1"), ("4", "4"), ("1", "6"), ("1", "0"), ("3", "2"), ("x", "1")]:
        command(app, binary, "config", BLOOD_ROUTE_WORKERS=parallel, BLOOD_ROUTE_MAX_IN_FLIGHT=total,
                code=2, **env)


def check_refusals(operator, capacity, *, busy):
    import json
    from vitals import check

    data, _ = check(operator, "/vitals/metrics.json", 200)
    report = json.loads(data)
    assert report["admission"]["refused"] == (2 if capacity in (1, 4) else 1)
    if capacity == 1:
        bucket = next(s for s in report["routes"] if s["route"] == "/bucket/{id}")
        assert bucket["refused"] == 1 and bucket["counts"]["requests"] == 1
        assert b"hidden-value" not in data
    assert report["admission"]["last"] == {
        "in_flight": capacity, "max_in_flight": capacity, "retry_after_secs": 1,
    }
    row = next(s for s in report["routes"] if s["route"] == "/")
    assert row["refused"] == 1 and row["counts"]["server_errors"] == 0
    # Offers count until collection, including queued requests. The
    # diagnostic request itself may have started before it is counted.
    tickets = report["occupancy"]
    pending = capacity if busy else 0
    assert pending <= tickets["in_flight"] <= pending + 1, tickets
    assert capacity <= tickets["peak_in_flight"] <= 4, tickets
    # Queued requests and refusals must not inflate either activity gauge.
    active = int(busy)
    assert row["activity"] == {"active": active, "peak": 1}
    assert row["counts"]["requests"] == (0 if busy else capacity + 1)
    page = check(operator, "/vitals", 200)[0]
    assert b'Active / peak</th>' in page and f'data-label="Active / peak">{active} / 1</td>'.encode() in page
    assert f'Worker refusals {report["admission"]["refused"]}'.encode() in page
    assert b'data-label="Refused">1</td>' in page
    text = check(operator, "/vitals/metrics", 200)[0]
    assert b"blood_eagle_worker_peak_in_flight " in text
    assert b'blood_eagle_route_worker_refusals_total{method="GET",route="/"} 1\n' in text
    assert f'blood_eagle_route_active{{method="GET",route="/"}} {active}\n'.encode() in text
    assert b'blood_eagle_route_peak_active{method="GET",route="/"} 1\n' in text


def expire_h2(app, binary, certs, context, env):
    """A held HTTP/1 request, a queued HTTP/2 stream and a refusal share a route limit."""
    release = app / "release"
    started = app / "started"
    started.unlink(missing_ok=True)
    release.unlink(missing_ok=True)
    limits = dict(env, BLOOD_ROUTE_MAX_IN_FLIGHT="2", BLOOD_MAX_WORKER_DELAY_MS="500")
    with listener(app, binary, **limits) as port:
        slow = HTTPSConnection("localhost", port, context=context, timeout=15)
        try:
            slow.request("GET", "/")
            assert slow.sock.selected_alpn_protocol() == "http/1.1"
            until = monotonic() + 5
            while not started.exists():
                assert monotonic() < until
                sleep(.005)
            subprocess.run(["node", str(Path(__file__).with_suffix(".mjs")), str(certs / "ca.pem"),
                            str(port), str(release.resolve())], check=True, timeout=12)
            response = slow.getresponse()
            assert response.status == 200 and response.read() == b"free"
        finally:
            release.touch()
            slow.close()


def capacity_probe(app, binary, config, env):
    def probe(method, path):
        return describe(app, "inspect", method, path, "--capacity", "--app", binary, **env)

    regular = probe("GET", "/")
    assert regular["lane"] == "worker" and regular["pool"] == "application", regular
    reserved = config.get("vitals_workers", 0)
    assert regular["limit"] == {"workers": config["workers"] - reserved,
                                "max_in_flight": config["max_in_flight"] - config.get("vitals_max_in_flight", 0)}
    assert regular["max_worker_delay_ms"] == config["max_worker_delay_ms"]
    if reserved:
        private = probe("GET", "/vitals/metrics.json")
        assert private["pool"] == "vitals" and not private.get("per_key")
        assert private["limit"] == {"workers": 1, "max_in_flight": 1}
        assert private["max_worker_delay_ms"] == config["max_worker_delay_ms"]
    if "route_workers" in config:
        expected = {"workers": config["route_workers"], "max_in_flight": config["route_max_in_flight"]}
        assert regular["per_key"] == expected
        path = "/bucket/hidden-value?token=not-public"
        capped = probe("HEAD", path)
        assert capped["pattern"] == "/bucket/{id}" and capped["per_key"] == expected, capped
        assert "hidden-value" not in str(capped) and "not-public" not in str(capped)
        uncapped = probe("GET", "/bucket/public")
        assert uncapped["limit"] == regular["limit"] and not uncapped.get("per_key"), uncapped
        human = eagle(app, "inspect", "GET", path, "--app", binary, "--capacity", "--table", **env)
        assert "Per key" in human and "/bucket/{id}" in human and "hidden-value" not in human
    else:
        assert not regular.get("per_key")
    for method, path, status in [("GET", "/health", 200), ("GET", "/absent", 404), ("PUT", "/health", 405)]:
        inline = probe(method, path)
        assert inline["status"] == status and inline["lane"] == "inline", inline
        assert not inline.get("limit") and not inline.get("max_worker_delay_ms")
    invalid = dict(env, BLOOD_MAX_IN_FLIGHT="0")
    eagle(app, "inspect", "GET", "/health", "--capacity", "--app", binary, code=1, **invalid)


def exercise(app, binary):
    config(app, binary)
    certs = None
    context = None
    if (app / "secure_transport.blood").is_file():
        certs = app / "build/cert"
        if not certs.exists():
            eagle(app, "gen.cert", "localhost")
        context = ssl.create_default_context(cafile=str(certs / "ca.pem"))
        context.set_alpn_protocols(["http/1.1"])
    for capacity in ((1, 2) if certs else (1, 2, 4)):
        started = app / "started"
        release = app / "release"
        started.unlink(missing_ok=True)
        release.unlink(missing_ok=True)
        env = dict(BLOOD_THREADS="2", BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="4")
        dashboard = (app / "request_vitals.blood").is_file()
        if dashboard:
            from vitals import OPERATOR
            mail = app / f"mail-{capacity}"
            env.update(BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(), BLOOD_VITALS_EMAIL=OPERATOR,
                       BLOOD_MAIL_PATH=str(mail))
        if certs:
            env.update(BLOOD_TLS_CERT=str(certs / "cert.pem"), BLOOD_TLS_KEY=str(certs / "key.pem"))
        if capacity > 1:
            env["BLOOD_ROUTE_MAX_IN_FLIGHT"] = str(capacity)
        report = describe(app, "config", "--app", binary, "--explain", **env)
        checked = describe(app, "config", "--app", binary, **env)
        if capacity == 2:
            capacity_probe(app, binary, checked, env)
            assert not started.exists()
        outside = fresh.check_budget(report, checked)["outside_one_key"]
        assert outside == {"workers": 1, "max_in_flight": 4 - capacity}
        with listener(app, binary, **env) as port, ThreadPoolExecutor(max_workers=capacity + 1) as callers:
            def get(path, timeout=5):
                if context is None:
                    return request(port, "GET", path, timeout=timeout)
                conn = HTTPSConnection("localhost", port, context=context, timeout=timeout)
                try:
                    conn.connect()
                    assert conn.sock.selected_alpn_protocol() == "http/1.1"
                    conn.request("GET", path)
                    response = conn.getresponse()
                    return response.status, response.headers, response.read()
                finally:
                    conn.close()

            def slow():
                return get("/", timeout=20)

            if dashboard and context is None:
                from vitals import User, check
                operator = User(port)
                check(operator, "/vitals/metrics.json", 401)
                operator.login(OPERATOR, mail)
            first = callers.submit(slow)
            try:
                until = monotonic() + 10
                while not started.exists():
                    assert not first.done() and monotonic() < until
                    sleep(0.005)
                others = [callers.submit(slow) for _ in range(capacity)]
                done, parked = wait(others, timeout=5, return_when=FIRST_COMPLETED)
                assert len(done) == 1 and len(parked) == capacity - 1
                status, headers, _ = done.pop().result()
                assert status == 503 and headers["Retry-After"] == "1"
                if certs:
                    subprocess.run(["node", str(Path(__file__).with_suffix(".mjs")), str(certs / "ca.pem"),
                                    str(port)], check=True, timeout=10)
                if outside["max_in_flight"]:
                    assert get("/other")[::2] == (200, b"other")
                else:
                    # A free worker alone cannot admit another request.
                    assert get("/other")[0] == 503
                if capacity == 1:
                    # The inspected private key shares the slow home route.
                    # The public capture selects no key on that same route.
                    assert get("/bucket/hidden-value")[0] == 503
                    assert get("/bucket/public")[::2] == (200, b"other")
                assert get("/health")[::2] == (200, b"ok")
                if dashboard and context is None and outside["max_in_flight"]:
                    check_refusals(operator, capacity, busy=True)
                assert not first.done() and not any(p.done() for p in parked)
            finally:
                release.touch()
            for ready in [first, *parked]:
                assert ready.result(timeout=5)[::2] == (200, b"free")
            assert get("/")[::2] == (200, b"free")
            if dashboard:
                if context is None:
                    check_refusals(operator, capacity, busy=False)
                else:
                    # The HTTPS suite signs in via Chromium.
                    assert get("/vitals/metrics.json")[0] == 401
    if certs:
        expire_h2(app, binary, certs, context, env)
    print("Verified independent HTTP workers, queue admission, overload, release and inline health")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path)
    parser.add_argument("--rev")
    parser.add_argument("--sockets", action="store_true")
    parser.add_argument("--docker", action="store_true")
    parser.add_argument("--https", action="store_true")
    parser.add_argument("--admission", action="store_true")
    args = parser.parse_args()
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as tmp:
        app = create(Path(tmp), args.rev, sockets=args.sockets, docker=args.docker, tls=args.https,
                     admission=args.admission)
        exercise(app, build(app))
