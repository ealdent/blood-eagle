from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from listener import check_expiry, running

with running() as port, running(activity="off") as quiet, running(4, delay=150, failures="on") as timed:
    check_expiry(timed)
    subprocess.run(["node", Path(__file__).with_suffix(".mjs"), str(port), str(quiet), str(timed)],
                   check=True, timeout=120)
