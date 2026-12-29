"""Run Phoenix's published WebSocket and LongPoll clients against two real nodes."""

import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

sys.dont_write_bytecode = True
from harness import Nodes


def recovery(binary, mode, *, protection=None):
    # Only the receiving owner enables V1 and chooses its failure policy.
    with Nodes(binary, 2, protection=protection) as nodes:
        sender = nodes.start(1)
        with patch.dict(os.environ, BLOOD_LEGACY_JSON=mode):
            receiver = nodes.start(2)
        env = dict(os.environ, BLOOD_PORT=str(sender), BLOOD_REMOTE_PORT=str(receiver))
        test = Path(__file__).resolve().parents[1] / "chat" / "legacy.mjs"
        subprocess.run(["node", test, mode, "--mesh"], env=env, check=True, timeout=120)


def browser(binary, *, protection=None):
    with patch.dict(os.environ, BLOOD_PUBLIC_PROFILES="1"), Nodes(binary, 2, protection=protection) as nodes:
        env = dict(os.environ, BLOOD_NODE_A=str(nodes.start(1)), BLOOD_NODE_B=str(nodes.start(2)))
        test = Path(__file__).resolve().parents[1] / "chat" / "cluster_client.mjs"
        subprocess.run(["node", test], env=env, check=True, timeout=120)
    for mode in ("1", "2"):
        recovery(binary, mode, protection=protection)


if __name__ == "__main__":
    browser(sys.argv[1])
