"""Measure how generated Pulse editors send one or two binary fields."""

import argparse
from base64 import b64encode
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from push import fresh, ROOT


def create(directory, revision=None):
    flags = ["--rev", revision] if revision else []
    fresh.eagle(directory, "new", "folder", "--workspace", *flags)
    app = directory / "folder"
    for model, extra in [("Note", []), ("Scan", ["--phoenix"])]:
        fresh.eagle(app, "gen.pulse", "Archive", model, model.lower() + "s", "title", "photo:binary",
                    "proof:redact:optional:binary", "--uploads", "photo,proof",
                    "--javascript", "--forms", "--pages", *extra)
    fresh.command(app, "npm", "--prefix", "pulse_client", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    fresh.command(app, "npm", "--prefix", "pulse_client", "run", "build")
    return app


def chunk_size(app):
    source = (app / "apps/folder/registry.blood").read_text()
    return int(source.split("chunk_bytes: ")[1].split(",")[0])


def run(app, server, rounds=8, chunk=None):
    if chunk is None:
        chunk = chunk_size(app)
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "files.db"
        with fresh.listener(app, server, BLOOD_THREADS="2", BLOOD_WORKERS="4", BLOOD_DB_PATH=str(db)) as port:
            report = subprocess.run(
                ["node", str(Path(__file__).with_suffix(".mjs")), str(rounds), str(chunk)],
                check=True, stdout=subprocess.PIPE, timeout=120 + 45 * rounds,
                env=dict(os.environ, BLOOD_PORT=str(port)),
            )
            samples = json.loads(report.stdout)
        photo = b64encode(bytes(range(256)) * 48).decode()
        proof = b64encode(bytes(reversed(range(256))) * 48).decode()
        with closing(sqlite3.connect(db)) as conn:
            for table, modes in (("notes", ["native", "http"]), ("scans", ["socket", "poll"])):
                rows = conn.execute(f"SELECT title, photo, proof, version FROM {table}").fetchall()
                expected = [(f"{mode}-{count}-{i}", photo, proof if count == 2 else None, 1)
                            for mode in modes for count in (1, 2) for i in range(rounds + 1)]
                assert sorted(rows) == sorted(expected), table
    return {
        "revision": json.loads((app / "eagle.json").read_text())["revision"],
        "compiler": fresh.command(app, "blood", "--version").strip(),
        "server_sha256": sha256(server.read_bytes()).hexdigest(),
        "eagle_sha256": sha256(fresh.EAGLE.read_bytes()).hexdigest(),
        "http_workers": 4, "threads": 2, "rounds": rounds, "file_bytes": 12288, "chunk_bytes": chunk, **samples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eagle", nargs="?", type=Path, default=ROOT / "build/eagle")
    parser.add_argument("--rev")
    parser.add_argument("--rounds", type=int, default=8)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--chunk-bytes", type=int, choices=[4096, 12288])
    mode.add_argument("--compare", action="store_true", help="Reopen fresh databases in 12, 4, 4, 12 KiB order")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 11:
        parser.error("Use 1 to 11 rounds so that every row fits one page")
    fresh.EAGLE = args.eagle.resolve()
    with TemporaryDirectory() as tmp:
        project = create(Path(tmp), args.rev)
        fresh.eagle(project, "deps")
        original = chunk_size(project)
        path = project / "apps/folder/registry.blood"
        source = path.read_text()
        old = f"chunk_bytes: {original},"
        assert source.count(old) == 1
        order = [12288, 4096, 4096, 12288] if args.compare else [args.chunk_bytes or original]
        builds = {}
        for size in dict.fromkeys(order):
            path.write_text(source.replace(old, f"chunk_bytes: {size},"))
            binary = project / f"server-{size}"
            fresh.command(project, "blood", "build", "folder.main", "--dev", "--frozen", "--all-errors", "-o", binary)
            builds[size] = binary
        path.write_text(source)
        reports = [run(project, builds[size], args.rounds, size) for size in order]
        print(json.dumps(reports if args.compare else reports[0], indent=2))
