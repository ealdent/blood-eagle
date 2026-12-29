"""Run the session demo in isolated browsers with each Phoenix proof transport."""

from pathlib import Path
import os
import subprocess
import sys

sys.dont_write_bytecode = True
from listener import listener


def verify(binary):
    for mode in ("header", "query"):
        with listener(binary, BLOOD_SESSION_PROOF=mode) as (port, _):
            subprocess.run(
                ["node", str(Path(__file__).with_name("session_client.mjs"))],
                env=dict(os.environ, BLOOD_PORT=str(port), BLOOD_SESSION_PROOF=mode),
                timeout=70,
                check=True,
            )


if __name__ == "__main__":
    verify(sys.argv[1] if len(sys.argv) > 1 else "build/session-demo")
