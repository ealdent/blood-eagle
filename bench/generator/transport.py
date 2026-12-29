"""Compare one generated application on plain and negotiated encrypted listeners."""

import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "generator"))
import fresh


def build(directory, encrypted, revision):
    directory.mkdir()
    fresh.eagle(directory, "new", "shop", *(["--rev", revision] if revision else []))
    app = directory / "shop"
    if encrypted:
        fresh.eagle(app, "gen.https")
    fresh.eagle(app, "gen.release")
    fresh.eagle(app, "deps")
    binary = app / "fast"
    fresh.command(app, "blood", "build", "shop.main", "--release", "--frozen", "--all-errors", "-o", binary)
    return binary


def run(plain, secure, rounds=6, span=1200, connections=8, handshakes=20, client_cpu=None):
    assert (plain.parent / "app.blood").read_bytes() == (secure.parent / "app.blood").read_bytes()
    ledgers = [json.loads((path.parent / "eagle.json").read_text()) for path in (plain, secure)]
    assert ledgers[0]["revision"] == ledgers[1]["revision"]
    assert [item["kind"] for item in ledgers[0]["features"]] == ["release"]
    assert [item["kind"] for item in ledgers[1]["features"]] == ["https", "release"]
    common = dict(BLOOD_THREADS="2", BLOOD_WORKERS="4", BLOOD_MAX_IN_FLIGHT="16")
    with TemporaryDirectory() as tmp, ExitStack() as group:
        root = Path(tmp)
        fresh.eagle(root, "gen.cert", "localhost")
        folder = root / "build/cert"
        p1 = group.enter_context(fresh.listener(plain.parent, plain, **common))
        p2 = group.enter_context(fresh.listener(
            secure.parent, secure, **common, BLOOD_PUBLIC_ORIGIN="https://localhost",
            BLOOD_TLS_CERT=str(folder / "cert.pem"), BLOOD_TLS_KEY=str(folder / "key.pem"),
        ))
        command = ["node", str(Path(__file__).with_suffix(".mjs")), str(folder)]
        if client_cpu is not None:
            command = ["taskset", "-c", str(client_cpu), *command]
        command += list(map(str, [p1, p2, rounds, span, connections, handshakes]))
        result = json.loads(subprocess.check_output(command, text=True, timeout=rounds * (90 + 12 * span / 1000)))
    if len(result["runs"]) != rounds * 9 or result["html_bytes"] < 1000:
        raise AssertionError("missing runs or unexpected compressed page size")
    summary = []
    for test in ("new", "health", "html"):
        for protocol in ("http", "https", "h2"):
            rows = [r for r in result["runs"] if r["test"] == test and r["protocol"] == protocol]
            assert len(rows) == rounds and {r["round"] for r in rows} == set(range(rounds))
            for row in rows:
                assert 0 < row["median_ms"] <= row["p95_ms"] <= row["max_ms"]
                if test == "new":
                    assert row["count"] == row["opened"] == handshakes
                else:
                    assert row["count"] >= connections and row["elapsed_ms"] >= span
                    assert protocol != "h2" or row["opened"] == 0
            summary.append({
                "test": test, "protocol": protocol,
                "count": sum(r["count"] for r in rows),
                "opened": sum(r["opened"] for r in rows),
                "round_requests_per_s": [round(r["requests_per_s"]) for r in sorted(rows, key=lambda r: r["round"])],
                **{field: median(r[field] for r in rows) for field in ("requests_per_s", "median_ms", "p95_ms")},
            })
    return {
        "revision": ledgers[0]["revision"],
        "affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        "client_cpu": client_cpu,
        "compiler": subprocess.check_output(["blood", "--version"], text=True).strip(),
        "platform": platform.platform(), "environment": common, "rounds": rounds, "duration_ms": span,
        "parallel": connections, "new_connections": handshakes,
        "executable_bytes": {"plain": plain.stat().st_size, "tls": secure.stat().st_size},
        "executables": {key: sha256(file.read_bytes()).hexdigest() for key, file in [("plain", plain), ("tls", secure)]},
        "summary": summary, **result,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--eagle", type=Path, default=ROOT / "build/eagle")
    parser.add_argument("--rev")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--ms", type=int, default=1200)
    parser.add_argument("--parallel", type=int, default=8)
    parser.add_argument("--new", type=int, default=20)
    parser.add_argument("--client-cpu", type=int, help="Pin the Node client to this CPU with Linux taskset")
    options = parser.parse_args()
    if not (1 <= options.rounds <= 30 and 100 <= options.ms <= 10000 and
            1 <= options.parallel <= 16 and 5 <= options.new <= 100):
        parser.error("Choose 1..30 rounds, 100..10000 ms, 1..16 requests in flight and 5..100 new connections.")
    fresh.EAGLE = options.eagle.resolve()
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        binaries = [build(work / label, tls, options.rev) for label, tls in [("plain", False), ("tls", True)]]
        print(json.dumps(run(*binaries, options.rounds, options.ms, options.parallel, options.new, options.client_cpu), indent=2))
