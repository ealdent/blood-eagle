"""Run the application migration against this exact catalog binary on a fresh port."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile

sys.dont_write_bytecode = True
from listener import listener


if __name__ == "__main__":
    client = Path(__file__).resolve().parents[1] / "examples" / "client"
    with TemporaryFile() as log, listener(log, BLOOD_TRACE="off") as port:
        subprocess.run(["npm", "run", "test:migration"], cwd=client, check=True, timeout=240,
                       env=dict(os.environ, BLOOD_PORT=str(port)))
