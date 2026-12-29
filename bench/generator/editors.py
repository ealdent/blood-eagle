"""Measure full pages, keyed Pulse edits and stale-client recovery on loopback."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from urllib.parse import urlencode

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "generator"))
from fields import User
import fresh
import pulse_forms
from resources import Inputs


def run(project, binary, samples):
    trials = []
    workers = 4
    threads = 2
    warmup = 3
    with TemporaryDirectory() as scratch:
        settings = {"BLOOD_DB_PATH": str(Path(scratch) / "books.sqlite3"),
                    "BLOOD_WORKERS": str(workers), "BLOOD_THREADS": str(threads)}
        with fresh.listener(project, binary, **settings) as port:
            actor = User(port)
            for i in range(51):
                record, _ = actor.call("POST", "books", {
                    "title": f"Chapter {i:02}", "notes": "First draft", "pin": pulse_forms.SECRET,
                }, status=201)
                if not i:
                    key = str(record["id"])
                    version = record["version"]
            path = pulse_forms.ROOT
            assert key == "1" and version == 1
            url = path + "/events"

            def measure(name, method, target, body=None, sent=None, expected=200):
                start = perf_counter_ns()
                status, headers, raw = fresh.request(port, method, target, body, sent)
                elapsed = perf_counter_ns() - start
                assert status == expected and pulse_forms.SECRET.encode() not in raw
                if current >= 0:
                    trials.append({"sample": current, "case": name, "body_bytes": len(raw),
                                   "elapsed_ns": elapsed, "status": status})
                return headers, raw

            def event(name, action, **extra):
                body = urlencode({**fields, "event": action, **extra})
                _, data = measure(name, "POST", url, body, sent, 409 if name == "stale" else 200)
                patch = json.loads(data)
                assert patch["reset"] == (name == "stale")
                assert patch["version"] == int(fields["version"]) + (0 if name == "stale" else 1)
                fields["version"] = str(patch["version"])
                return {row["key"]: row["markup"] for row in patch["changes"]["write"]}

            for current in range(-warmup, samples):
                _, plain = measure("html_index", "GET", "/office/books")
                assert b"Chapter 49" in plain and b"Chapter 50" not in plain
                headers, initial = measure("pulse_mount", "GET", path)
                assert initial.count(b'data-live-key="record-') == 50
                fields = Inputs(initial).values
                sent = {"Cookie": headers["Set-Cookie"].split(";", 1)[0],
                        "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
                assert event("unchanged", "refresh") == {}
                assert set(event("edit", "edit", value=key)) == {"editor"}
                assert event("open_refresh", "refresh") == {}
                invalid = event("invalid", "update", value=key, record_version=version,
                                **{"book[title]": "", "book[pin]": ""})
                assert set(invalid) == {"editor"} and "errors" in invalid["editor"]
                old = fields["version"]
                title = f"Revision {version + 1:03}"
                attrs = {"value": key, "record_version": version, "book[title]": title,
                         "book[notes]": "Second draft", "book[pin]": ""}
                update = event("update", "update", **attrs)
                assert set(update) == {"editor", "record-" + key} and title in update["record-" + key]
                stale = event("stale", "update", version=old, **attrs)
                assert len(stale) == 52 and title in stale["record-" + key]
                version += 1
                assert actor.call("GET", "books/" + key)[0]["version"] == version
                close = urlencode({**fields, "event": "close"})
                assert fresh.request(port, "POST", url, close, sent)[0] == 204

    summary = {}
    for name in dict.fromkeys(item["case"] for item in trials):
        selected = [row for row in trials if row["case"] == name]
        assert len(selected) == samples
        elapsed = sorted(row["elapsed_ns"] for row in selected)
        sizes = sorted(row["body_bytes"] for row in selected)
        summary[name] = {"min_bytes": sizes[0], "max_bytes": sizes[-1],
                         "p50_ms": round(elapsed[math.ceil(0.5 * samples) - 1] / 1e6, 4),
                         "p95_ms": round(elapsed[math.ceil(0.95 * samples) - 1] / 1e6, 4)}
    return {
        "framework_revision": json.loads((project / "eagle.json").read_bytes())["revision"],
        "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "blood": subprocess.check_output(["blood", "--version"], text=True).strip(),
        "platform": platform.platform(), "workers": workers, "threads": threads, "database_workers": 1,
        "transport": "HTTP/1.1, fresh TCP connection, no TLS, no compression",
        "database": "SQLite file / integer", "books": 51, "page_size": 50,
        "warmups": warmup, "samples": samples, "summary": summary, "events": trials,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path)
    parser.add_argument("--rev")
    parser.add_argument("--samples", type=int, default=30)
    opt = parser.parse_args()
    if not 1 <= opt.samples <= 250:
        parser.error("--samples must be between 1 and 250")
    fresh.EAGLE = opt.eagle.resolve()
    with TemporaryDirectory() as tmp:
        project = pulse_forms.create(Path(tmp), False, opt.rev)
        fresh.eagle(project, "deps")
        binary = project / "server"
        fresh.command(project, "blood", "build", "press.main", "--dev", "--all-errors", "-o", binary)
        print(json.dumps(run(project, binary, opt.samples), indent=2))
