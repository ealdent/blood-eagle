"""Exercise a real SMTP dialog on loopback and independently parse MIME."""
import base64
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import select
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cluster"))
from identities import hostname, identities


BINARY = Path(sys.argv[1] if len(sys.argv) > 1 else "build/notices").resolve()


def preview():
    image = subprocess.check_output([BINARY, "preview"], timeout=5)
    assert subprocess.check_output([BINARY], timeout=5) == image
    assert image.endswith(b"\r\n") and b"\n" not in image.replace(b"\r\n", b"")
    assert all(len(line) <= 998 for line in image.split(b"\r\n"))
    assert all(len(line) <= 76 for line in image.split(b"\r\n") if b"=?UTF-8?B?" in line)
    assert b"archive@" not in image and b"Private copy" not in image
    image.decode("ascii")
    mail = BytesParser(policy=policy.default).parsebytes(image)
    assert not any(item.defects for item in mail.walk())
    assert mail["Bcc"] is None
    assert mail["Message-ID"] == "<order-42@example.test>"
    assert mail["Date"].datetime.isoformat() == "2026-10-03T12:30:00+00:00"
    assert mail["From"].addresses[0].display_name == "La bibliothèque"
    assert mail["Reply-To"].addresses[0].addr_spec == "help@example.test"
    assert mail["To"].addresses[0].display_name == "Zoë <Sam & friends>"
    assert [x.addr_spec for x in mail["To"].addresses] == [
        "reader+42@example.test", "other@example.test"]
    assert mail["Cc"].addresses[0].addr_spec == "office@example.test"
    assert mail["Subject"] == "Commande 42 · Les dernières nouvelles de la bibliothèque 📚"
    assert [part.get_content_type() for part in mail.walk()] == [
        "multipart/mixed", "multipart/alternative", "text/plain", "text/html",
        "application/octet-stream"]
    assert mail.get_body(("plain",)).get_content() == "Merci, Zoë!\r\n.\r\n.."
    html = mail.get_body(("html",)).get_content()
    assert "Zoë &lt;Sam &amp; friends&gt;" in html and "<Sam" not in html
    attachment, = mail.iter_attachments()
    assert attachment.get_filename() == "Reçu 42.bin"
    assert attachment.get_content() == bytes(range(256)) * 2
    return image


def dialog(connection, mode, image, upgraded=False, authenticate=False):
    def say(line):
        connection.sendall(line + b"\r\n")

    with connection.makefile("rb") as stream:
        def expect(line):
            raw = stream.readline(1024)
            assert raw == line + b"\r\n", (mode, line, raw)

        if mode == "timeout":
            assert stream.read(1) == b""
            return
        if mode == "overlong":
            say(b"220 " + b"a" * 507)
            assert stream.read(1) == b""
            return
        if not upgraded:
            say(b"220 local test relay")
        expect(b"EHLO [127.0.0.1]")
        if mode == "inconsistent":
            say(b"250-local")
            say(b"220 wrong")
            assert stream.read(1) == b""
            return
        # The final line may be split by the transport at any byte.
        connection.sendall(b"250-localhost\r\n250-SIZE 1048576\r\n250")
        if mode == "no_auth":
            # The pre-upgrade offer must have been discarded.
            say(b" AUTH LOGIN PLAIN-SUFFIX")
            assert stream.read(1) == b""
            return
        say(b" AuTh LOGIN PLAIN" if authenticate else b" HELP")
        if authenticate:
            line = stream.readline(512)
            assert line.startswith(b"AUTH PLAIN ") and line.endswith(b"\r\n")
            assert base64.b64decode(line[11:-2], validate=True) == b"\0books\0fixture only"
            if mode in {"auth_refused", "auth_busy", "challenge"}:
                say({"auth_refused": b"535 private-detail", "auth_busy": b"454 busy",
                     "challenge": b"334 continue"}[mode])
                assert stream.read(1) == b""
                return
            say(b"235 logged in")
        expect(b"MAIL FROM:<shelf@example.test>")
        say(b"250 sender")
        for i, recipient in enumerate([b"reader+42", b"other", b"office", b"archive"]):
            expect(b"RCPT TO:<" + recipient + b"@example.test>")
            if mode == "recipient" and i == 1:
                say(b"550 refused private-detail")
                # No partial delivery to the previously accepted recipient.
                assert stream.read(1) == b""
                return
            say(b"251 forwarded" if i == 1 else b"250 recipient")
        expect(b"DATA")
        if mode == "busy":
            say(b"451 busy")
            assert stream.read(1) == b""
            return
        say(b"354 send body")
        raw = stream.read(len(image))
        assert raw == image
        expect(b".")
        if mode == "lost":
            return
        if mode == "truncated":
            connection.sendall(b"250 ok")
            return
        if mode == "final_timeout":
            assert stream.read(1) == b""
            return
        if mode in {"permanent", "temporary"}:
            say(b"550 rejected" if mode == "permanent" else b"452 full")
            assert stream.read(1) == b""
            return
        say(b"250 queued")
        expect(b"QUIT")
        if mode != "lost_quit":
            say(b"221 bye")


def upgrade(connection, mode):
    # No envelope or authentication may appear before the TLS handshake.
    with connection.makefile("rb", buffering=0) as stream:
        if mode == "greeting_timeout":
            assert stream.read(1) == b""
            return False
        connection.sendall(b"220 test relay\r\n")
        assert stream.readline(512) == b"EHLO [127.0.0.1]\r\n"
        if mode == "no_upgrade":
            connection.sendall(b"250-STARTTLS\r\n250-AUTH PLAIN\r\n250 XSTARTTLS\r\n")
            assert stream.read(1) == b""
            return False
        connection.sendall(b"250-local\r\n250-AUTH PLAIN\r\n250-sTart")
        connection.sendall(b"TlS\r\n250 SIZE 4096\r\n")
        assert stream.readline(512) == b"STARTTLS\r\n"
        if mode == "upgrade_busy":
            connection.sendall(b"454 busy\r\n")
            assert stream.read(1) == b""
            return False
        if mode == "upgrade_timeout":
            assert stream.read(1) == b""
            return False
        connection.sendall(b"220 ready\r\n")
        return True


def encrypted(connection, mode, image, context, transport):
    upgraded = transport.startswith("starttls")
    if upgraded and not upgrade(connection, mode):
        return
    if mode == "handshake_timeout":
        # A TLS record, never an unencrypted greeting. Do not respond.
        assert connection.recv(1) == b"\x16"
        while connection.recv(4096):
            pass
        return
    if mode in {"wrong_name", "unknown_authority"}:
        # Some clients send a TLS alert and some close the transport.
        try:
            with context.wrap_socket(connection, server_side=True) as secure:
                secure.sendall(b"220 test relay\r\n")
                assert secure.recv(1) == b""
        except (ssl.SSLError, ConnectionResetError, BrokenPipeError):
            pass
        return
    with context.wrap_socket(connection, server_side=True) as secure:
        assert secure.version() == "TLSv1.3"
        dialog(secure, mode, image, upgraded, transport.endswith("-auth"))


def exchange(mode, expected, image, context=None, ca=None, name=None, transport="loopback"):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        server.settimeout(6)
        port = server.getsockname()[1]
        env = dict(os.environ, BLOOD_MAIL_PORT=str(port),
                   BLOOD_MAIL_TIMEOUT_MS="500" if "timeout" in mode else "4000")
        if context:
            env.update(BLOOD_MAIL_CA=str(ca), BLOOD_MAIL_SERVER=name)
        with subprocess.Popen([BINARY, transport], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as process:
            try:
                connection, _ = server.accept()
                with connection:
                    connection.settimeout(6)
                    start = monotonic()
                    if context:
                        encrypted(connection, mode, image, context, transport)
                    else:
                        dialog(connection, mode, image)
                out, err = process.communicate(timeout=6)
                assert process.returncode == expected, (mode, process.returncode, err)
                if "timeout" in mode:
                    assert monotonic() - start < 3, mode
                assert not select.select([server], [], [], 0)[0], "unexpected retry"
                assert not out and b"@example" not in err and b"private-detail" not in err
                assert b"fixture only" not in err and base64.b64encode(b"\0books\0fixture only") not in err
                assert bool(err) == bool(expected), mode
            finally:
                if process.poll() is None:
                    process.kill()


if __name__ == "__main__":
    image = preview()
    for mode, status in [
        ("accepted", 0), ("lost_quit", 0), ("timeout", 3),
        ("overlong", 3), ("inconsistent", 3), ("recipient", 4),
        ("busy", 3), ("permanent", 4), ("temporary", 3),
        ("lost", 5), ("truncated", 5), ("final_timeout", 5),
    ]:
        exchange(mode, status, image)
    with TemporaryDirectory() as directory:
        root = identities(Path(directory) / "trusted", 2)
        ca = root / "authority.pem"
        other = identities(Path(directory) / "other", 2) / "authority.pem"
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.load_cert_chain(root / "1/listener.pem", root / "1/listener.key")
        names = []
        context.sni_callback = lambda sock, name, ctx: names.append(name)
        cases = {
            "tls": [("accepted", 0), ("recipient", 4), ("lost", 5), ("wrong_name", 3),
                    ("unknown_authority", 3), ("handshake_timeout", 3)],
            "starttls": [("accepted", 0), ("recipient", 4), ("lost", 5)],
            "tls-auth": [("accepted", 0), ("no_auth", 4), ("auth_refused", 4), ("auth_busy", 3),
                         ("challenge", 4), ("wrong_name", 3), ("unknown_authority", 3)],
            "starttls-auth": [
                ("accepted", 0), ("no_upgrade", 3), ("upgrade_busy", 3), ("no_auth", 4),
                ("wrong_name", 3), ("unknown_authority", 3), ("auth_refused", 4),
                ("greeting_timeout", 3), ("upgrade_timeout", 3), ("handshake_timeout", 3),
                ("lost", 5),
            ],
        }
        for transport, scenarios in cases.items():
            for mode, status in scenarios:
                name = hostname(2 if mode == "wrong_name" else 1)
                trust = other if mode == "unknown_authority" else ca
                names.clear()
                exchange(mode, status, image, context, trust, name, transport)
                if mode in {"no_upgrade", "upgrade_busy", "greeting_timeout", "upgrade_timeout",
                            "handshake_timeout"}:
                    assert not names
                else:
                    assert names == [name], (mode, names)
    print("Parsed MIME, verified the envelope, 12 loopback and",
          sum(map(len, cases.values())), "TLS submission cases")
