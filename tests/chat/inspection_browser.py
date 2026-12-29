"""Exercise the protected inventory in Chromium using a disposable local key."""

import os
from pathlib import Path
import secrets
import subprocess
import sys

sys.dont_write_bytecode = True
from inspection import sample_until
from listener import Client, join, listener, poll


def browser(binary):
    key = secrets.token_urlsafe(32)
    with listener(binary, BLOOD_INSPECT_TOKEN=key, BLOOD_SOCKET_TOKEN="", BLOOD_OBSERVE="1") as (port, _):
        with Client(port, "SecretReader") as reader:
            topic = "room:SecretClub"
            join(reader, topic=topic)
            _, session, _ = poll(port, "name=SecretPoll")
            assert poll(port, "token=" + session, ["1", "1", topic, "phx_join", {}])[0] == 200
            sample_until(port, key, lambda s: s["inventory"]["memberships"] == 2)
            env = dict(os.environ, BLOOD_PORT=str(port), BLOOD_INSPECT_TOKEN=key)
            subprocess.run(["node", Path(__file__).with_name("inspection.mjs")], env=env,
                           check=True, timeout=45)


if __name__ == "__main__":
    browser(sys.argv[1])
