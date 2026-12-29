"""Compare page changes in one generated app with the same indexed rows."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from push import create, fresh, ROOT, User


def run(app, server, rounds=12, count=20):
    with TemporaryDirectory() as tmp, fresh.listener(
        app, server, BLOOD_THREADS="2", BLOOD_WORKERS="4",
        BLOOD_DB_PATH=str(Path(tmp) / "press.sqlite3"),
    ) as port:
        user = User(port)
        before = {}
        for resource in ("books", "notes"):
            for index in range(count):
                fields = {"title": f"Field record {index:02}", "body": f"Contents of row {index:02}"}
                user.call("POST", resource, fields, status=201)
            before[resource] = user.call("GET", resource)[0]["entries"]
            assert len(before[resource]) == count
        report = subprocess.run(
            ["node", str(Path(__file__).with_suffix(".mjs")), str(rounds), str(count)],
            check=True, stdout=subprocess.PIPE, timeout=90 + 45 * (rounds + 2),
            env=dict(os.environ, BLOOD_PORT=str(port)), text=True,
        )
        result = json.loads(report.stdout)
        for resource, rows in before.items():
            assert user.call("GET", resource)[0]["entries"] == rows
    return {
        "revision": json.loads((app / "eagle.json").read_text())["revision"],
        "compiler": fresh.command(app, "blood", "--version").strip(),
        "server_sha256": sha256(server.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "rows": count, "http_workers": 4, "threads": 2, "rounds": rounds,
        **result,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", nargs="?", type=Path, default=ROOT / "build/eagle")
    parser.add_argument("--rev")
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--rows", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.rounds <= 50 or not 1 <= args.rows <= 50:
        parser.error("Use 1 to 50 rounds and 1 to 50 rows")
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp), args.rev, phoenix=True, pages=True)
        fresh.eagle(project, "deps")
        binary = project / "server"
        fresh.command(project, "blood", "build", "press.main", "--dev", "--frozen", "--all-errors", "-o", binary)
        print(json.dumps(run(project, binary, args.rounds, args.rows), indent=2))
