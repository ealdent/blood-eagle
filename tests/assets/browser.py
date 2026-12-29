"""Exercise development reloads and script-free navigation in a second application."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from listener import SITE, invoke, server

executable = sys.argv[1] if len(sys.argv) > 1 else "build/streaming"
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder) / "public"
    shutil.copytree(SITE, root)
    with server(executable, root, "dev") as port:
        subprocess.run(
            ["node", str(Path(__file__).with_name("reload.mjs")), str(root), str(port)],
            check=True, timeout=90, env=os.environ,
        )
    invoke(executable, root, "digest")
    with server(executable, root, "guides") as port:
        subprocess.run(
            ["node", str(Path(__file__).with_name("guides.mjs")), str(port)],
            check=True, timeout=90, env=os.environ,
        )
