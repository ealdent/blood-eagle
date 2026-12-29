"""Exercise independent SQL producers, competing workers and lost acknowledgments."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from time import sleep, time_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library"))
from cluster import postgres

TIMEOUT = 15
ALL = "9223372036854775807"


def readable(child):
    with DefaultSelector() as selector:
        selector.register(child.stdout, EVENT_READ)
        if not selector.select(TIMEOUT):
            raise TimeoutError("child process did not reach the checkpoint")


@contextmanager
def held(binary, env, marker):
    # The worker commits the receipt, reports it and waits on a pipe.
    # Stopping it here loses exactly the acknowledgment.
    with subprocess.Popen([binary, "deliver", "--hold"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          env=dict(env, BLOOD_ORDERS_LEASE_MS="1000")) as child:
        try:
            readable(child)
            line = child.stdout.read1(1024).decode()
            assert line == marker + "\n", line
            yield child
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=TIMEOUT)


@contextmanager
def lock_first(pg):
    with subprocess.Popen(pg.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as gate:
        gate.stdin.write("BEGIN; SELECT job_key FROM eagle_outbox_jobs WHERE active=1 "
                         "ORDER BY due, id LIMIT 1 FOR UPDATE;\n")
        gate.stdin.flush()
        try:
            readable(gate)
            assert gate.stdout.readline().strip() == "order-101"
            yield
        finally:
            gate.communicate("ROLLBACK;\n", timeout=TIMEOUT)
            assert gate.returncode == 0


def race(calls):
    gate = Barrier(len(calls), timeout=TIMEOUT)

    def start(call):
        gate.wait()
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as workers:
        return list(workers.map(start, calls))


def exercise(binary, connection, sql, pg=None, sqlite=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLOOD_ORDERS_")}
    env.update(connection, BLOOD_ORDERS_CAPACITY="4", BLOOD_THREADS="2")

    def run(*args, codes=(0,)):
        result = subprocess.run([binary, *map(str, args)], env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, text=True, timeout=TIMEOUT)
        output = result.stdout.splitlines()
        assert result.returncode in codes, (args, result.returncode, output)
        return output

    def wait_retry(key):
        due = int(sql(f"SELECT due FROM eagle_outbox_jobs WHERE job_key='order-{key}'"))
        # Lost leases retry one second after expiry, even if the worker
        # notices the loss later. The default retry interval comes from Request.
        delay = (due + 1000 - time_ns() // 1_000_000) / 1000
        assert delay < TIMEOUT
        if delay > 0:
            sleep(delay + .01)

    def count(table):
        return int(sql("SELECT COUNT(*) FROM " + table))

    def retained(expected):
        assert count("eagle_outbox_jobs") == expected
        assert int(sql("SELECT retained FROM eagle_outbox_limits WHERE namespace='orders'")) == expected

    assert run("migrate") == ["migrations 6"]
    assert run("migrate") == ["migrations 0"]
    duplicate = race([lambda: run("place", 1, 500)] * 6)
    assert duplicate.count(["accepted 1"]) == 1 and duplicate.count(["replayed 1"]) == 5
    assert run("place", 1, 501, codes=(5,)) == ["conflict"]
    assert count("orders") == 1
    retained(1)
    with held(binary, env, "issued order-1 1"):
        assert count("receipts") == 1
        assert sql("SELECT status FROM eagle_outbox_jobs") == "running"
        assert run("prune", ALL) == ["pruned 0"]
    wait_retry(1)
    assert run("deliver") == ["existing order-1 2", "completed"]
    assert count("receipts") == 1
    assert run("deliver") == ["idle"]

    if sqlite:
        # Neither opening an existing queue nor polling an idle one
        # should need the SQLite writer.
        sqlite.execute("BEGIN IMMEDIATE")
        try:
            assert run("deliver") == ["idle"]
        finally:
            sqlite.rollback()
    assert run("place", 2, 700) == ["accepted 2"]
    with held(binary, env, "issued order-2 1") as slow:
        # Another process can commit a different order while the first
        # worker is waiting. No SQL transaction spans application work.
        assert run("place", 3, 100) == ["accepted 3"]
        wait_retry(2)
        assert run("deliver") == ["issued order-3 1", "completed"]
        assert run("deliver") == ["existing order-2 2", "completed"]
        output, _ = slow.communicate(b"x", timeout=TIMEOUT)
        assert slow.returncode == 3 and output == b"stale\n", (slow.returncode, output)
    assert int(sql("SELECT SUM(cents) FROM receipts")) == 1300
    contenders = race([lambda k=k: run("place", k, 50, codes=(0, 4)) for k in range(4, 12)])
    assert contenders.count(["full"]) == 7, contenders
    winner, = [row[0] for row in contenders if row[0].startswith("accepted ")]
    assert count("orders") == 4  # All seven refused order writes rolled back.
    retained(4)
    assert run("deliver") == ["issued order-" + winner.split()[1] + " 1", "completed"]
    assert run("prune", ALL) == ["pruned 4"]
    retained(0)
    assert run("place", 1, 500) == ["replayed 1"]
    retained(0)

    for key in range(101, 105):
        assert run("place", key, 120) == [f"accepted {key}"]
    pending = [101, 102, 103, 104]
    if pg:
        with lock_first(pg):
            assert run("deliver") == ["issued order-102 1", "completed"]
        pending.remove(102)
    done = race([lambda: run("deliver")] * 7)
    expected = [[f"issued order-{key} 1", "completed"] for key in pending]
    assert sorted(done) == sorted(expected + [["idle"]] * (7 - len(expected))), done
    assert count("orders") == count("receipts") == 8
    assert int(sql("SELECT SUM(cents) FROM receipts")) == 1830
    retained(4)
    assert run("prune", ALL) == ["pruned 4"]
    retained(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", default=Path("build/orders"))
    parser.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    binary = args.binary.resolve()
    with TemporaryDirectory(prefix="eagle-orders-") as tmp:
        path = Path(tmp) / "orders.sqlite3"
        store = sqlite3.connect(path, isolation_level=None)
        try:
            exercise(binary, {"BLOOD_ORDERS_PATH": str(path)}, lambda q: store.execute(q).fetchone()[0], sqlite=store)
        finally:
            store.close()
        print("SQLite submission, capacity, process recovery and competing deliveries passed.")
    if args.postgres:
        with postgres() as pg:
            exercise(binary, {"BLOOD_ORDERS_POSTGRES": pg.url}, pg.sql, pg)
        print("PostgreSQL submission, recovery, row skipping and competing deliveries passed.")


if __name__ == "__main__":
    main()
