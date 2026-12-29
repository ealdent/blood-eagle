"""Drive the plain HTML library in Chromium with an isolated database."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from listener import running


def exercise(database):
    with running(database) as client:
        subprocess.run(
            ["node", str(Path(__file__).with_suffix(".mjs"))],
            env=dict(os.environ, BLOOD_PORT=str(client.port)), timeout=120, check=True,
        )


if "--postgres" in sys.argv[2:]:
    from cluster import postgres
    with postgres() as db:
        exercise(db)
else:
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder) / "browser.sqlite3")
