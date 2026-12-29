"""A verified operator can observe a saturated pool without competing for its last slot."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

sys.dont_write_bytecode = True
import fresh
from fresh import command, describe, eagle, listener, request
import route_workers
from vitals import OPERATOR, User, check


def create(root, revision=None, *, keyed=True, sockets=False):
    app = route_workers.create(root, revision, admission=True, sockets=sockets, keyed=keyed)
    policy = app / "request_vitals.blood"
    prior = policy.read_bytes()
    args = ["gen.vitals", "--reserve-worker"]
    if sockets:
        args.append("--sockets")
    plan = describe(app, "plan", "--source", *args)
    assert "VitalsWorkers" in json.dumps(plan)
    eagle(app, *args)
    assert prior == policy.read_bytes()
    eagle(app, "gen.vitals", "--reserve-worker", code=2)
    assert describe(app, "doctor", "--modules", "--json")["ok"]
    return app


def expiry(app, binary, keyed):
    """One request runs, one ages out and only the third is refused on arrival."""
    started = app / "started"
    release = app / "release"
    started.unlink(missing_ok=True)
    release.unlink(missing_ok=True)
    with TemporaryDirectory() as tmp:
        mail = Path(tmp) / "outbox"
        env = dict(BLOOD_THREADS="2", BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="3",
                   BLOOD_MAX_WORKER_DELAY_MS="250",
                   BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(),
                   BLOOD_VITALS_EMAIL=OPERATOR, BLOOD_MAIL_PATH=str(mail))
        if keyed:
            env["BLOOD_ROUTE_MAX_IN_FLIGHT"] = "2"
        report = describe(app, "config", "--app", binary, "--explain", **env)
        validated = describe(app, "config", "--app", binary, **env)
        assert fresh.check_budget(report, validated)["max_worker_delay_ms"] == 250
        route_workers.capacity_probe(app, binary, validated, env)
        assert not started.exists()
        with listener(app, binary, **env) as port, ThreadPoolExecutor(max_workers=3) as callers:
            operator = User(port)
            operator.login(OPERATOR, mail)
            first = callers.submit(request, port, "GET", "/", timeout=20)
            try:
                deadline = monotonic() + 10
                while not started.exists():
                    assert monotonic() < deadline and not first.done()
                    sleep(.005)
                peers = [callers.submit(request, port, "GET", "/", timeout=20) for _ in range(2)]
                done, parked = wait(peers, timeout=5, return_when=FIRST_COMPLETED)
                assert len(done) == len(parked) == 1
                status, headers, _ = done.pop().result()
                assert status == 503 and headers["Retry-After"] == "1"
                before = json.loads(check(operator, "/vitals/metrics.json", 200)[0])
                assert before["admission"]["refused"] == 1 and not before.get("expiry")
                # The diagnostic request can start before its own admission
                # increments the count. Both ordinary tickets are held.
                assert 2 <= before["occupancy"]["in_flight"] <= 3, before["occupancy"]
                sleep(.3)
                pending = parked.pop()
                assert not first.done() and not pending.done()
            finally:
                release.touch()
            assert first.result(timeout=5)[::2] == (200, b"free")
            status, headers, _ = pending.result(timeout=5)
            assert status == 503 and headers["Retry-After"] == "1"
            assert headers["Cache-Control"] == "no-store" and "X-Request-Id" not in headers
            report = json.loads(check(operator, "/vitals/metrics.json", 200)[0])
            assert report["expiry"]["count"] == report["admission"]["refused"] == 1
            assert report["occupancy"]["in_flight"] <= 1
            assert report["occupancy"]["peak_in_flight"] == 3
            last = report["expiry"]["last"]
            assert last["delay_ms"] >= last["limit_ms"] == 250 and last["retry_after_secs"] == 1
            main = next(row for row in report["routes"] if row["route"] == "/" and row["method"] == "GET")
            assert main["counts"]["requests"] == main["refused"] == main["expired"] == 1
            assert main["activity"] == {"active": 0, "peak": 1} and main["counts"]["server_errors"] == 0
            assert b"Expired before dispatch 1" in check(operator, "/vitals", 200)[0]
            text = check(operator, "/vitals/metrics", 200)[0]
            assert b'blood_eagle_route_worker_expired_total{method="GET",route="/"} 1\n' in text
            assert request(port, "GET", "/")[::2] == (200, b"free")
    print("Verified one completion, one expiry and one refusal under a single worker budget.")


def exercise(app, binary):
    features = json.loads((app / "eagle.json").read_text())["features"]
    sockets = any(f["kind"] == "socket_vitals" for f in features)
    # No spare capacity after the first ordinary request. The other
    # worker has exactly one permit and serves only diagnostic routes.
    env = dict(BLOOD_THREADS="2", BLOOD_WORKERS="2", BLOOD_MAX_IN_FLIGHT="2")
    config = describe(app, "config", "--app", binary, **env)
    assert config["workers"] == config["max_in_flight"] == 2
    assert config["vitals_workers"] == config["vitals_max_in_flight"] == 1
    report = describe(app, "config", "--app", binary, "--explain", **env)
    assert report["vitals_workers"] == report["vitals_max_in_flight"] == 1
    assert fresh.check_budget(report, config)["application"] == {"workers": 1, "max_in_flight": 1}
    command(app, binary, "config", code=2, **dict(env, BLOOD_WORKERS="1"))
    if "route_workers" in config:
        assert config["route_workers"] == config["route_max_in_flight"] == 1
        for key in ("BLOOD_ROUTE_WORKERS", "BLOOD_ROUTE_MAX_IN_FLIGHT"):
            command(app, binary, "config", code=2, **env, **{key: "2"})

    started = app / "started"
    release = app / "release"
    started.unlink(missing_ok=True)
    release.unlink(missing_ok=True)
    with TemporaryDirectory() as tmp:
        mail = Path(tmp) / "outbox"
        env.update(BLOOD_SESSION_KEY=eagle(app, "gen.secret").strip(),
                   BLOOD_VITALS_EMAIL=OPERATOR, BLOOD_MAIL_PATH=str(mail))
        with listener(app, binary, **env) as port, ThreadPoolExecutor(max_workers=1) as callers:
            operator = User(port)
            operator.login(OPERATOR, mail)
            blocked = callers.submit(request, port, "GET", "/", timeout=20)
            try:
                deadline = monotonic() + 10
                while not started.exists():
                    assert monotonic() < deadline and not blocked.done()
                    sleep(.005)
                for path in ("/other", "/users/log-in"):
                    status, headers, _ = request(port, "GET", path)
                    assert status == 503 and headers["Retry-After"] == "1"
                assert request(port, "GET", "/health")[::2] == (200, b"ok")
                # Authorization still happens inside the diagnostic pool.
                anon = User(port)
                for path in ("/vitals", "/vitals/metrics.json", "/vitals/metrics"):
                    check(anon, path, 401)
                raw = check(operator, "/vitals/metrics.json", 200)[0]
                sample = json.loads(raw)
                routes = {row["route"]: row for row in sample["routes"] if row["method"] == "GET"}
                assert routes["/"]["counts"]["requests"] == 0
                assert sample["occupancy"]["peak_in_flight"] == 2
                assert 1 <= sample["occupancy"]["in_flight"] <= 2
                assert routes["/"]["activity"] == {"active": 1, "peak": 1}
                assert routes["/other"]["refused"] == routes["/users/log-in"]["refused"] == 1
                assert sample["admission"]["last"] == {
                    "in_flight": 1, "max_in_flight": 1, "retry_after_secs": 1,
                }
                assert b"Worker refusals 2" in check(operator, "/vitals", 200)[0]
                assert b"blood_eagle_worker_refusals_total 2\n" in check(operator, "/vitals/metrics", 200)[0]
                if sockets:
                    for path in ("/vitals/sockets", "/vitals/sockets/metrics.json", "/vitals/sockets/metrics"):
                        check(anon, path, 401)
                        check(operator, path, 200)
                assert not blocked.done()
            finally:
                release.touch()
            assert blocked.result(timeout=5)[::2] == (200, b"free")
            assert request(port, "GET", "/other")[::2] == (200, b"other")
            after = json.loads(check(operator, "/vitals/metrics.json", 200)[0])
            main = next(row for row in after["routes"] if row["route"] == "/")
            assert main["activity"] == {"active": 0, "peak": 1} and main["counts"]["requests"] == 1
    print("Verified reserved diagnostic capacity, account checks, refusal limits and recovery.")
    expiry(app, binary, "route_workers" in config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path, nargs="?", default=Path("build/eagle"))
    parser.add_argument("--rev")
    parser.add_argument("--shared", action="store_true", help="Omit per-route limits")
    parser.add_argument("--sockets", action="store_true")
    args = parser.parse_args()
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as directory:
        project = create(Path(directory), args.rev, keyed=not args.shared, sockets=args.sockets)
        exercise(project, route_workers.build(project))
