"""Use the unmodified Phoenix JS client on both transports."""

import os
from pathlib import Path
import secrets
import subprocess
import sys

sys.dont_write_bytecode = True
from listener import listener


if __name__ == "__main__":
    token = secrets.token_urlsafe(32)
    admin = secrets.token_urlsafe(32)
    budget = {"BLOOD_WORK_PER_TOPIC": "2"}
    with listener(sys.argv[1], **budget, BLOOD_SOCKET_TOKEN=token, BLOOD_WORK_ADMIN=admin, BLOOD_WORK_TIMEOUT_MS="5000",
                  BLOOD_WORK_CONNECTS="1", BLOOD_POLL_RECEIVE_IDLE_MS="3000", BLOOD_POLL_DISPATCH="8",
                  BLOOD_POLL_PENDING_JSON_VALUES="0") as (port, _):
        env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_SOCKET_TOKEN=token, BLOOD_WORK_ADMIN=admin, **budget)
        subprocess.run(["node", Path(__file__).with_name("worker_client.mjs")], env=env, check=True, timeout=45)
