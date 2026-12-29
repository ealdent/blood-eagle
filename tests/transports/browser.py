"""Run three real HTTP listeners and let Chromium enforce the response policy."""

from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from listener import run

with run("http") as allowed, run("http") as other:
    with run("cors", f"http://127.0.0.1:{allowed}") as api:
        subprocess.run(
            ["node", Path(__file__).with_suffix(".mjs"), str(allowed), str(other), str(api)],
            check=True, timeout=90,
        )
