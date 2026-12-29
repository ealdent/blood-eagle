"""Verify a fresh Blood-issued test identity against the native HTTPS listener."""

import http.client
import os
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory

from fresh import eagle

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "transports"))
from listener import run, exercise
import listener

listener.BINARY = Path(sys.argv[2] if len(sys.argv) > 2 else "build/transports").resolve()


def verify(root):
    public = root / "priv/static"
    public.mkdir(parents=True)
    eagle(root, "gen.cert", "--dir", "priv/static/keys", code=2)
    assert not (public / "keys").exists()
    if os.name == "posix":
        (root / "linked").symlink_to(public, target_is_directory=True)
        eagle(root, "gen.cert", "--dir", "linked/keys", code=2)
        assert not (public / "keys").exists()
    eagle(root, "gen.cert", "https://localhost", code=2)
    # A developer shell may already mask group and other permission bits.
    previous = os.umask(0o022)
    try:
        output = eagle(root, "gen.cert")
    finally:
        os.umask(previous)
    assert "PRIVATE KEY" not in output
    folder = root / "build/cert"
    assert sorted(path.name for path in folder.iterdir()) == ["ca.pem", "cert.pem", "key.pem"]
    if os.name == "posix":
        for path in [folder, *folder.iterdir()]:
            assert path.stat().st_mode & 0o077 == 0
    key = folder / "key.pem"
    cert = folder / "cert.pem"
    ca = folder / "ca.pem"
    before = key.stat()
    eagle(root, "gen.cert", code=2)
    assert key.stat() == before
    context = ssl.create_default_context(cafile=ca)
    context.set_alpn_protocols(["http/1.1"])
    with run("https", cert, key) as port:
        exercise(http.client.HTTPSConnection("localhost", port, timeout=10, context=context), tls=True)
    eagle(root, "gen.cert", "127.0.0.1", "--dir", "build/ip")
    identity = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    identity.load_cert_chain(root / "build/ip/cert.pem", root / "build/ip/key.pem")
    print("Private test identity passed a verified TLS 1.3 handshake and HTTPS requests")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        verify(Path(tmp))
