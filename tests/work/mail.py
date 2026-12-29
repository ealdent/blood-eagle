"""Exercise committed SMTP handoffs, interrupted workers and explicit reconciliation."""
import argparse
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
import json
import os
from pathlib import Path
import select
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import sleep, time_ns

from outbox import ALL, TIMEOUT, postgres, race, readable


def receive(server, order, response, before_reply=None):
    conn, _ = server.accept()
    with conn, conn.makefile("rb") as stream:
        conn.settimeout(TIMEOUT)

        def expect(line, reply):
            raw = stream.readline(1024)
            assert raw == line + b"\r\n", (line, raw)
            conn.sendall(reply + b"\r\n")

        conn.sendall(b"220 relay\r\n")
        expect(b"EHLO [127.0.0.1]", b"250 local")
        expect(b"MAIL FROM:<orders@example.test>", b"250 ok")
        expect(b"RCPT TO:<buyer@example.test>", b"250 ok")
        if response == "busy":
            expect(b"DATA", b"451 busy")
            assert stream.read(1) == b""
            return None
        expect(b"DATA", b"354 send")
        lines = []
        for _ in range(40):
            line = stream.readline(1024)
            if line == b".\r\n":
                break
            assert line.endswith(b"\r\n")
            lines.append(line)
        else:
            raise AssertionError("missing end of data")
        wire = b"".join(lines)
        letter = BytesParser(policy=policy.default).parsebytes(wire)
        assert not letter.defects
        assert letter["Message-ID"] == f"<order-{order}@example.test>"
        assert letter["Date"].datetime.tzinfo
        assert letter["Subject"] == f"Receipt for order {order}"
        assert letter.get_content().strip() == f"Order {order} totals {order * 100} cents."
        if before_reply:
            before_reply()
        if response == "accept":
            conn.sendall(b"250 accepted\r\n")
            expect(b"QUIT", b"221 bye")
        elif response == "reject":
            conn.sendall(b"550 rejected\r\n")
            assert stream.read(1) == b""
        else:
            assert response == "drop"
        return wire


def exercise(binary, connection, sql, relay):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLOOD_ORDERS_", "BLOOD_MAIL_"))}
    env.update(connection, BLOOD_ORDERS_CAPACITY="2", BLOOD_THREADS="2",
               BLOOD_MAIL_PORT=str(relay.getsockname()[1]), BLOOD_MAIL_TIMEOUT_MS="6000")

    def run(*args, codes=(0,), override=None):
        result = subprocess.run([binary, *map(str, args)], env=env | (override or {}),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
        assert result.returncode in codes, (args, result.returncode, result.stdout, result.stderr)
        assert not select.select([relay], [], [], 0)[0], "unexpected SMTP connection"
        return result.stdout.strip()

    @contextmanager
    def worker(hold=False):
        flags = ["--hold"] if hold else []
        config = dict(env, BLOOD_ORDERS_LEASE_MS="3500", BLOOD_MAIL_TIMEOUT_MS="3000") if hold else env
        with subprocess.Popen([binary, "send", *flags], env=config, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                ready, _, _ = select.select([relay, child.stdout], [], [], TIMEOUT)
                if relay not in ready:
                    raise AssertionError(f"worker exited or stalled before SMTP ({child.poll()})")
                yield child
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=TIMEOUT)

    def submit(order):
        assert run("place", order, order * 100, "--mail") == f"accepted {order}"

    def send(order, response, status, before_reply=None):
        with worker() as child:
            wire = receive(relay, order, response, before_reply)
            out, err = child.communicate(timeout=TIMEOUT)
            assert child.returncode == 0 and out == (status + "\n").encode(), (out, err)
            return wire

    def field(order, column):
        return sql(f"SELECT {column} FROM eagle_outbox_jobs WHERE namespace='order-mail' "
                   f"AND job_key='order-{order}'")

    def due(order):
        delay = (int(field(order, "due")) - time_ns() // 1_000_000) / 1000
        assert delay < TIMEOUT
        if delay > 0:
            sleep(delay + .02)

    def held(order, attempt=1):
        return {"id": int(field(order, "id")), "attempt": attempt}

    assert run("migrate") == "migrations 6"
    submit(1)
    assert run("place", 1, 100, codes=(5,)) == "conflict"
    assert run("send", override={"BLOOD_MAIL_PORT": ""}, codes=(2,)) == ""
    assert run("send", override={"BLOOD_ORDERS_LEASE_MS": "5000"}, codes=(2,)) == ""
    assert int(field(1, "attempts")) == 0
    assert run("reviews") == "[]"

    # The state must be committed, and the DB writer free, while SMTP is waiting.
    def while_waiting():
        assert field(1, "status") == "delivering"
        submit(2)

    with worker(hold=True) as crashed:
        receive(relay, 1, "accept", while_waiting)
        readable(crashed)
        assert crashed.stdout.readline() == b"accepted order-1 1\n"
        assert run("deliver") == "issued order-1 1\ncompleted"
        assert run("deliver") == "issued order-2 1\ncompleted"
        assert run("prune", ALL) == "pruned 2"
        # The separate mail queue is still full. Roll back the order and its other job.
        assert run("place", 3, 300, "--mail", codes=(4,)) == "full"
        assert int(sql("SELECT COUNT(*) FROM orders")) == 2
        assert int(sql("SELECT retained FROM eagle_outbox_limits WHERE namespace='orders'")) == 0
        send(2, "accept", "completed")
        # Simulate process loss after the positive reply but before acknowledgment.
    due(1)
    assert run("send") == "idle"
    assert run("prune-mail", ALL) == "pruned 1"
    one = held(1)
    assert json.loads(run("reviews")) == [one]
    assert run("reviews", one["id"]) == "[]"
    assert run("resolve", one["id"], 2, "retry", codes=(3,)) == "stale"
    decisions = race([lambda: run("resolve", one["id"], 1, "delivered", codes=(0, 3))] * 2)
    assert sorted(decisions) == ["completed", "stale"]
    assert run("prune-mail", ALL) == "pruned 1"
    assert run("place", 1, 100, "--mail") == "replayed 1"
    assert run("send") == "idle"

    # A lost final reply also enters review. Only explicit reconciliation
    # permits a later attempt, which keeps the same headers and body.
    submit(3)
    first = send(3, "drop", "review")
    assert run("send") == "idle"
    assert run("prune-mail", ALL) == "pruned 0"
    three = held(3)
    assert json.loads(run("reviews")) == [three]
    assert run("resolve", three["id"], 1, "retry") == "pending"
    due(3)
    assert send(3, "drop", "review") == first
    assert run("resolve", three["id"], 1, "delivered", codes=(3,)) == "stale"
    assert json.loads(run("reviews")) == [held(3, 2)]
    assert run("resolve", three["id"], 2, "discard") == "exhausted"
    assert run("reviews") == "[]" and run("prune-mail", ALL) == "pruned 1"

    # A temporary refusal before DATA can be retried automatically. An
    # explicit permanent refusal after DATA ends the attempt.
    submit(4)
    send(4, "busy", "pending")
    assert run("reviews") == "[]"
    due(4)
    send(4, "reject", "exhausted")
    assert int(field(4, "attempts")) == 2
    assert run("prune-mail", ALL) == "pruned 1"
    assert run("send") == "idle"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", default=Path("build/orders"))
    parser.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    binary = args.binary.resolve()
    with socket.socket() as relay:
        relay.bind(("127.0.0.1", 0))
        relay.listen()
        relay.settimeout(TIMEOUT)
        with TemporaryDirectory(prefix="eagle-receipts-") as tmp:
            path = Path(tmp) / "orders.sqlite3"
            db = sqlite3.connect(path, isolation_level=None)
            try:
                exercise(binary, {"BLOOD_ORDERS_PATH": str(path)},
                         lambda q: db.execute(q).fetchone()[0], relay)
            finally:
                db.close()
            print("SQLite held ambiguous SMTP deliveries across restarts and fenced stale decisions.")
        if args.postgres:
            with postgres() as pg:
                exercise(binary, {"BLOOD_ORDERS_POSTGRES": pg.url}, pg.sql, relay)
            print("PostgreSQL held ambiguous SMTP deliveries across restarts and fenced stale decisions.")


if __name__ == "__main__":
    main()
