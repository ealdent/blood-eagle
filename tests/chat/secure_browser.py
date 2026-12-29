"""Use a temporary Chromium certificate database to exercise both Phoenix TLS transports."""

import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
from secure import certificate, serving


def main(binary):
    with TemporaryDirectory() as directory:
        home = Path(directory)
        cert, key = certificate(home)
        token = secrets.token_urlsafe(32)
        # Trust only this disposable peer in a private profile. Do not alter
        # the user's trust store or disable browser certificate validation.
        db = home / ".pki" / "nssdb"
        db.mkdir(parents=True)
        store = ["certutil", "-d", "sql:" + str(db)]
        subprocess.run(store + ["-N", "--empty-password"], check=True, timeout=10)
        subprocess.run(store + ["-A", "-n", "chat-test", "-t", "P,,", "-i", cert], check=True, timeout=10)
        with serving(binary, cert, key, token, BLOOD_POLL_REPLY_PACKETS="1") as (port, _):
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                       BLOOD_PORT=str(port), BLOOD_SOCKET_TOKEN=token, BLOOD_HTTPS="1")
            subprocess.run(["node", str(Path(__file__).with_name("phoenix.mjs"))],
                           env=env, timeout=60, check=True)


if __name__ == "__main__":
    main(sys.argv[1])
