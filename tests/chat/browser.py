"""Verify the pinned Phoenix client against an isolated chat server."""

import os
from pathlib import Path
import secrets
import subprocess
import sys

sys.dont_write_bytecode = True
from listener import listener

token = secrets.token_urlsafe(24)
with listener(sys.argv[1] if len(sys.argv) > 1 else "build/chat", BLOOD_SOCKET_TOKEN=token,
              BLOOD_NAMED_SOCKETS="1") as (port, process):
    subprocess.run(
        ["node", str(Path(__file__).with_name("phoenix.mjs")), "--reader-limits"],
        env=dict(os.environ, BLOOD_PORT=str(port), BLOOD_SOCKET_TOKEN=token), timeout=45, check=True,
    )

for mode in ("1", "2"):
    with listener(sys.argv[1] if len(sys.argv) > 1 else "build/chat", BLOOD_LEGACY_JSON=mode,
                  BLOOD_POLL_REPLY_PACKETS="1") as (port, process):
        subprocess.run(
            ["node", str(Path(__file__).with_name("legacy.mjs")), mode],
            env=dict(os.environ, BLOOD_PORT=str(port)), timeout=45, check=True,
        )
