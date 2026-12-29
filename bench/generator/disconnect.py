"""Measure unrelated requests while a generated app waits for a locked table."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, sleep

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "generator"))
import fresh
import linked_reads as flow


def timed(port, path):
    start = perf_counter_ns()
    status, _, data = fresh.request(port, "GET", path)
    end = perf_counter_ns()
    assert status == 200 and data
    return start, end


def trial(db, port, events, pool, hold_ms, leave, linked, workers, dispatch):
    previous = len(events())
    with closing(HTTPConnection(fresh.HOST, port, timeout=8)) as client:
        with flow.block_table(db):
            client.request("GET", "/api/books")
            flow.await_count(db, flow.WAITING, 1)
            marked = perf_counter_ns()
            if leave:
                client.close()
            # The original channel adapter sent both routes to workers.
            waiting = {route: pool.submit(timed, port, path) for route, path in
                       (("home", "/"), ("health", "/health"))}
            sleep(hold_ms / 1000)
            releasing = perf_counter_ns()
        if not leave:
            response = client.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["entries"]
        out = {"client": "closed" if leave else "open", "hold_ms": round((releasing - marked) / 1e6, 4)}
        for route, future in waiting.items():
            start, end = future.result()
            out[route + "_ms"] = round((end - start) / 1e6, 4)
            out[route + "_start_ms"] = round((start - marked) / 1e6, 4)
            out[route + "_finish_ms"] = round((end - marked) / 1e6, 4)
            out[route + "_started_late"] = start >= releasing
            out[route + "_before_release"] = end < releasing
    flow.completion(events, previous + 2)
    rows = events()[previous:]
    by_route = {event["route"]: event for event in rows}
    assert len(rows) == len(by_route) == 3
    assert by_route["/"]["worker_timed"]
    health = by_route["/health"]
    assert health["worker_timed"] is (dispatch == "socket_workers")
    out["health_worker_timed"] = health["worker_timed"]
    out["health_worker_delay_ms"] = health["worker_delay_ms"]
    read = by_route["/api/books"]
    assert read["status"] == (499 if linked and leave else 200) and read["worker_timed"]
    if linked and leave:
        assert read["stage"] == "storage.abandoned" and not read["output_bytes"]
    elif workers == 1:
        assert not out["home_before_release"]
    out["read_status"] = read["status"]
    out["read_handler_ms"] = round(read["elapsed_ns"] / 1e6, 4)
    out["home_worker_delay_ms"] = by_route["/"]["worker_delay_ms"]
    flow.await_count(db, flow.WAITING, 0)
    return out


def summarize(results, condition):
    rows = [item for item in results if item["client"] == condition]
    n = len(rows)
    stats = {"samples": n}
    for key in ("hold_ms", "home_ms", "home_start_ms", "home_finish_ms", "home_worker_delay_ms",
                "health_ms", "health_start_ms", "health_finish_ms", "read_handler_ms"):
        ordered = sorted(item[key] for item in rows)
        stats[key] = {f"p{pct}": ordered[math.ceil(n * pct / 100) - 1] for pct in (50, 95)}
    for path in ("home", "health"):
        for field in ("_started_late", "_before_release"):
            label = path + field
            stats[label] = sum(item[label] for item in rows)
    return stats


def check(report):
    """Check timings, dispatch outcomes and summaries without a database."""
    samples = report["samples"]
    workers = report["http_workers"]
    linked = report["linked_reads"]
    dispatch = report.get("dispatch", "http")
    if dispatch not in ("http", "socket_workers", "socket_routes"):
        raise ValueError("unknown listener adapter")
    if type(workers) is not int or workers not in (1, 2, 4, 8) or type(linked) is not bool:
        raise ValueError("invalid worker or reader policy")
    if type(report["hold_ms"]) is not int or not 25 <= report["hold_ms"] <= 1000:
        raise ValueError("invalid requested lock duration")
    if not 2 <= len(samples) <= 400 or len(samples) % 2 or len(report["quick_samples"]) != 50:
        raise ValueError("incomplete sample set")
    for row in report["quick_samples"]:
        if not all(math.isfinite(row[k]) and row[k] >= 0 for k in ("total_ms", "handler_ms")):
            raise ValueError("invalid unlocked read time")
    for i, row in enumerate(samples):
        state = ("open", "closed", "closed", "open")[i % 4]
        abandoned = linked and state == "closed"
        if row["client"] != state or row["read_status"] != (499 if abandoned else 200):
            raise ValueError(f"unexpected reader outcome at sample {i}")
        if not all(math.isfinite(row[k]) and row[k] >= 0 for k in ("read_handler_ms", "home_worker_delay_ms")):
            raise ValueError(f"invalid worker timing at sample {i}")
        if not abandoned and workers == 1 and row["home_before_release"]:
            raise ValueError(f"home completed during an exclusive wait at sample {i}")
        if "dispatch" in report:
            queued = dispatch == "socket_workers"
            if row["health_worker_timed"] is not queued:
                raise ValueError(f"unexpected health policy at sample {i}")
            if queued and not abandoned and workers == 1 and row["health_before_release"]:
                raise ValueError(f"health completed during an exclusive wait at sample {i}")
            delay = row["health_worker_delay_ms"]
            if not math.isfinite(delay) or delay < 0 or (not queued and delay):
                raise ValueError(f"unexpected health delay at sample {i}")
        hold = row["hold_ms"]
        if not math.isfinite(hold) or hold < report["hold_ms"]:
            raise ValueError(f"invalid lock hold at sample {i}")
        for route in ("home", "health"):
            start = row[route + "_start_ms"]
            end = row[route + "_finish_ms"]
            # Start, finish and elapsed are rounded independently to 0.1 us.
            if not (0 <= start <= end and math.isfinite(end) and math.isclose(
                    end - start, row[route + "_ms"], rel_tol=0, abs_tol=.0002)):
                raise ValueError(f"invalid {route} time at sample {i}")
            if ((start != hold and row[route + "_started_late"] is not (start > hold))
                    or (end != hold and row[route + "_before_release"] is not (end < hold))):
                raise ValueError(f"invalid {route} event order at sample {i}")
    expected = {state: summarize(samples, state) for state in ("open", "closed")}
    if expected != report["summary"]:
        raise ValueError("summary does not match measured samples")
    return expected


def quick_reads(port, events):
    # Same endpoint, connection setup and data, now without the table lock.
    prior = len(events())
    responses = []
    for _ in range(55):
        start, end = timed(port, "/api/books")
        responses.append(round((end - start) / 1e6, 4))
    flow.completion(events, prior + len(responses) - 1)
    rows = events()[prior:]
    assert len(rows) == len(responses)
    assert all(r["status"] == 200 and r["route"] == "/api/books" for r in rows)
    return [{"total_ms": elapsed, "handler_ms": round(r["elapsed_ns"] / 1e6, 4)}
            for elapsed, r in zip(responses[5:], rows[5:])]


def measure(project, binary, pairs, hold_ms, workers=1):
    ledger = json.loads((project / "eagle.json").read_bytes())
    linked = ledger.get("linked_reads", False)
    registry = (project / "apps/shelf/registry.blood").read_text()
    dispatch = "http"
    if any(feature["kind"] == "socket" for feature in ledger["features"]):
        dispatch = "socket_workers" if "priv layer SocketPages:" in registry else "socket_routes"
        if dispatch == "socket_routes":
            assert "channelhttp.serve_" in registry
    with flow.postgres() as db:
        version = db.sql("SHOW server_version").split()[0]
        options = "&options=-c%20lock_timeout%3D15000%20-c%20statement_timeout%3D20000"
        env = dict(BLOOD_DATABASE_URL=db.url + options, BLOOD_SESSION_KEY=fresh.eagle(project, "gen.secret").strip())
        observations = []
        with flow.running(project, binary, workers=workers, **env) as (port, events), ThreadPoolExecutor(max_workers=2) as jobs:
            flow.basic(port)
            flow.completion(events, 3)
            quick = quick_reads(port, events)
            for i in range(pairs + 2):
                for leave in ((False, True) if i % 2 == 0 else (True, False)):
                    sample = trial(db, port, events, jobs, hold_ms, leave, linked, workers, dispatch)
                    if i >= 2:
                        observations.append(sample)
        flow.await_count(db, flow.CONNECTIONS, 0)
    return {
        "dispatch": dispatch, "linked_reads": linked, "quick_warmup": 5, "quick_samples": quick,
        "platform": platform.platform(),
        "blood": subprocess.check_output(["blood", "--version"], text=True).strip(),
        "postgres": version,
        "framework_revision": ledger["revision"],
        "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "profile": "dev",
        "http_workers": workers, "max_in_flight": 8, "runtime_threads": 4,
        "database_workers": ledger["database_workers"], "database_wait_ms": ledger["database_wait_ms"],
        "warmup_pairs": 2, "hold_ms": hold_ms,
        "summary": {state: summarize(observations, state) for state in ("open", "closed")},
        "samples": observations,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path, nargs="?")
    parser.add_argument("--check", type=Path, nargs="+", help="validate saved reports offline")
    parser.add_argument("--rev")
    parser.add_argument("--deadline-only", action="store_true", help="omit --linked-reads for the control run")
    parser.add_argument("--channels", action="store_true", help="share the listener with scoped presence and an event pool")
    parser.add_argument("--workers", type=int, choices=[1, 2, 4, 8], default=1)
    parser.add_argument("--pairs", type=int, default=20)
    parser.add_argument("--hold-ms", type=int, default=150)
    args = parser.parse_args()
    if args.check:
        for path in args.check:
            summary = check(json.loads(path.read_bytes()))
            print(f"{path} passed {sum(row['samples'] for row in summary.values())} trials")
        sys.exit(0)
    if not args.eagle:
        parser.error("supply an eagle binary or use --check")
    if not 1 <= args.pairs <= 200 or not 25 <= args.hold_ms <= 1000:
        parser.error("choose 1–200 pairs and a hold of 25–1000 ms")
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as root:
        linked = not args.deadline_only
        app = flow.create(Path(root), args.rev, pg=True, linked=linked)
        if args.channels:
            # Generate the same service with either CLI. The old CLI uses
            # SocketPages even when the underlying library offers channelhttp.
            fresh.eagle(app, "gen.presence", "Room", "--scope", "--worker")
        report = measure(app, flow.build(app, linked), args.pairs, args.hold_ms, args.workers)
        check(report)
        print(json.dumps(report, indent=2))
