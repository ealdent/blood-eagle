"""Compare generated default and push-enabled lists on the same application listener."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "generator"))
import fresh
from fields import User


def create(directory, revision=None, *, phoenix=False, pages=False):
    flags = ["--rev", revision] if revision else []
    fresh.eagle(directory, "new", "press", "--workspace", *flags)
    app = directory / "press"
    second = ["--phoenix", "--push"] if phoenix else []
    for model, extra in [("Book", ["--push"]), ("Note", second)]:
        resource = ["Library", model, model.lower() + "s"]
        editor = ["body:optional", "--forms", "--pages"] if pages else []
        fresh.eagle(app, "gen.pulse", *resource, "title", *editor, "--javascript", *extra)
        fresh.eagle(app, "gen.json", *resource)
    if phoenix:
        fresh.command(app, "npm", "--prefix", "pulse_client", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
        fresh.command(app, "npm", "--prefix", "pulse_client", "run", "build")
    return app


def run(app, server, samples=16, idle=65, *, phoenix=False):
    with TemporaryDirectory() as tmp, fresh.listener(
        app, server, BLOOD_THREADS="2", BLOOD_WORKERS="4",
        BLOOD_DB_PATH=str(Path(tmp) / "press.sqlite3"),
    ) as port:
        writer = User(port)
        for index in range(20):
            for model in ("books", "notes"):
                writer.call("POST", model, {"title": f"Volume {index:02}"}, status=201)
        report = subprocess.run(
            ["node", str(Path(__file__).with_suffix(".mjs")), str(samples), str(idle)],
            check=True, stdout=subprocess.PIPE, timeout=idle + 35 * (samples + 2) + 60,
            env=dict(os.environ, BLOOD_PORT=str(port), EAGLE_PHOENIX=str(int(phoenix))), text=True,
        )
        result = json.loads(report.stdout)
        for model in ("books", "notes"):
            assert len(writer.call("GET", model)[0]["entries"]) == 20 + samples + 2
    return {
        "revision": json.loads((app / "eagle.json").read_text())["revision"],
        "compiler": fresh.command(app, "blood", "--version").strip(),
        "server_sha256": sha256(server.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "initial_rows": 20, "http_workers": 4, "threads": 2, "samples": samples, "idle_seconds": idle, **result,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", type=Path)
    parser.add_argument("--rev")
    parser.add_argument("--phoenix", action="store_true", help="compare HTTP vs LiveSocket with write notifications on both lists")
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--idle", type=int, default=65)
    args = parser.parse_args()
    if not 1 <= args.samples <= 28 or not 6 <= args.idle <= 180:
        parser.error("Use 1 to 28 samples and 6 to 180 idle seconds")
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp), args.rev, phoenix=args.phoenix)
        fresh.eagle(project, "deps")
        binary = project / "server"
        fresh.command(project, "blood", "build", "press.main", "--dev", "--frozen", "--all-errors", "-o", binary)
        print(json.dumps(run(project, binary, args.samples, args.idle, phoenix=args.phoenix), indent=2))
