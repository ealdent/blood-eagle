"""Foreground process used only by the development watcher integration test."""

import json
import os
from pathlib import Path
import signal
import sys
import time


def main(mode, *args):
    log = Path(mode + ".jsonl")

    def record(event):
        with log.open("a") as out:
            print(json.dumps([event, os.getpid(), time.monotonic_ns(), args]), file=out)

    def stop(*_):
        record("stop")
        raise SystemExit(0)

    initial = not log.exists()
    signal.signal(signal.SIGTERM, signal.SIG_IGN if mode == "stuck" else stop)
    record("start")
    if mode == "once":
        return 0
    if mode == "fail" or (mode == "retry" and initial):
        return 3
    while True:
        signal.pause()


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
