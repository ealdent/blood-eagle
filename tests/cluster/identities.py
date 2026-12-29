"""Issue single-use local test identities for the encrypted peer listener."""

import argparse
from itertools import combinations
from pathlib import Path
import secrets
import subprocess


def hostname(node):
    return f"node-{node}.eagle.test"


def openssl(*args):
    subprocess.run(["openssl", *args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                   timeout=20, check=True)


def identities(base, count=3):
    base = Path(base)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(base.iterdir()) or base.stat().st_mode & 0o077:
        raise ValueError("use a new or empty private directory")
    if not 2 <= count <= 17:
        raise ValueError("choose 2 through 17 local nodes")
    ca = base / "authority.pem"
    key = base / "authority.key"
    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-nodes", "-sha256", "-days", "1", "-subj", "/CN=Temporary local mesh CA",
            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-keyout", key, "-out", ca)
    nodes = range(1, count + 1)
    for node in nodes:
        root = base / str(node)
        root.mkdir(mode=0o700)
        (root / "ca.pem").write_bytes(ca.read_bytes())
        name = hostname(node)
        req = base / f"request-{node}.pem"
        extensions = base / f"extensions-{node}"
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-nodes", "-sha256", "-subj", f"/CN={name}", "-keyout", root / "listener.key", "-out", req)
        extensions.write_text(f"subjectAltName=DNS:{name}\n"
                              "basicConstraints=critical,CA:FALSE\n"
                              "keyUsage=critical,digitalSignature\n"
                              "extendedKeyUsage=serverAuth\n")
        openssl("x509", "-req", "-in", req, "-CA", ca, "-CAkey", key, "-set_serial", str(node),
                "-days", "1", "-sha256", "-extfile", extensions, "-out", root / "listener.pem")
    for a, b in combinations(nodes, 2):
        token = secrets.token_urlsafe(24).encode("ascii")
        for node, peer in ((a, b), (b, a)):
            path = base / str(node) / f"peer-{peer}.pass"
            path.write_bytes(token)
            path.chmod(0o600)
    return base


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--nodes", type=int, default=2)
    args = parser.parse_args()
    identities(args.directory, args.nodes)
    print(f"Generated one-day test credentials for {args.nodes} local nodes.")
