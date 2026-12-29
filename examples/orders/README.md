# Orders and durable receipts

The application saves an order and the work to issue its receipt in one
database transaction. A worker can run in another process. It claims one
job, commits a receipt, then acknowledges the job. The receipt's unique
order number makes it safe to repeat the call if the worker disappears
after that second commit.

This is a local demonstration with disposable data. Use the
[transactional outbox](../../pkg/work/durable/sql/) in a web application
by calling [the same business operation](ledger.blood) from a handler.
The CLI keeps process boundaries visible without requiring an HTTP server.

## Try it

From the repository root with Blood 0.0.25, use a new database path.

```sh
mkdir -p build
blood build orders.main --dev -o build/orders
export BLOOD_ORDERS_PATH="$PWD/build/orders.sqlite3"
build/orders migrate
build/orders place 42 1250
build/orders place 42 1250
build/orders deliver
build/orders deliver
```

The migration command applies six steps to an empty database. Repeating it applies zero
changes. The first placement reports `accepted 42`, followed by
`replayed 42` for the same amount. The amount is a positive integer in
cents. Reusing the ID with a different amount returns `conflict` and
exit status 5. The first delivery reports `issued order-42 1` then
`completed`. The next delivery reports `idle`.

For PostgreSQL set `BLOOD_ORDERS_POSTGRES` to a disposable database URL
instead of setting `BLOOD_ORDERS_PATH`. Keep its value out of command
arguments and logs. Run `migrate` on that database before using it.
The application uses Blood's [SQLite](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/sql/sqlite)
or [PostgreSQL](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/sql/pg)
provider. The database selects the migration dialect. Both execute the
same application code.

## Queue behavior

- Set `BLOOD_ORDERS_CAPACITY` to 1 through 1,000,000 before the first
  placement. All subsequent commands must agree. The default is 4,096.
  When the queue reports `full` with exit status 4 the order also rolls
  back. Completed jobs count toward capacity until pruned.
- `build/orders prune BEFORE_MS` removes up to 64 terminal jobs older than
  a trusted Unix timestamp in milliseconds. The demo retains orders and
  receipts. Replaying a pruned order therefore still produces no extra
  receipt. Plan retention for those application tables separately.
- `BLOOD_ORDERS_LEASE_MS` defaults to 30,000 and accepts 1 through 60,000.
  Choose a lease comfortably longer than a normal delivery. A lost first
  attempt is eligible for retry one second after its lease expires. The
  default policy allows three attempts. `deliver` processes at most one
  receipt. Run it again after `rescan` or when more jobs are due.
- `deliver --hold` is a test checkpoint. Keep stdin open after the
  worker reports the receipt. A second worker can make progress while
  the first waits. Kill the first process or let its lease expire before
  closing stdin. A redelivery reports `existing` and uses the original
  receipt. A late acknowledgment returns `stale` and exit status 3.
  Use [the standard runner](../../pkg/work/durable/runner.blood) for
  continuous delivery.

## Optional email receipt

Use a disposable database and a loopback test relay. The application
uses fixed addresses under `example.test`. To run without a separate
relay, run [the SMTP process tests](../../tests/work/mail.py) below.

```sh
build/orders migrate
build/orders place 43 1250 --mail
build/orders deliver
BLOOD_MAIL_PORT=2525 build/orders send
build/orders reviews
```

Placement commits the order, the normal receipt job, a separate
`order-mail` job and its immutable order-to-job mapping together. If
either queue is full, all four writes roll back. Both queues use
`BLOOD_ORDERS_CAPACITY` independently. Replaying an order with a
different mail choice reports a conflict, even after pruning. Existing
databases need one additional migration for the mapping. Rows created
before this migration retain the original receipt-only policy.

Each `send` processes at most one mail job through the [SMTP adapter](../../pkg/mailer/smtp/).
Choose a positive `BLOOD_MAIL_TIMEOUT_MS` (default 2,000) comfortably
below the lease. The [worker](mail.blood) reconstructs the message
from the stored timestamp and order, commits the delivery marker and
contacts the relay outside any database transaction. An explicit
temporary refusal permits a retry. A permanent refusal exhausts the job.
A lost final reply moves it to review. A worker killed after starting
delivery leaves a lease. Run `send` again after expiry to recover it
into review. A successful SMTP reply only establishes relay acceptance.

`reviews [AFTER_ID]` lists up to 64 job IDs and attempts. Check the
`order_mail` table for the corresponding order ID. The Message-ID is
`<order-43@example.test>` for order 43. Confirm the original worker has
stopped and reconcile the relay result independently. Use
`build/orders resolve ID ATTEMPT delivered` for confirmed acceptance,
`retry` if another delivery is appropriate or `discard` to retire the
job. A stale decision exits with status 3. An unresolved review keeps
its slot even when `prune-mail BEFORE_MS` removes older terminal jobs.
The tests use `send --hold` to pause after SMTP accepts the message
and before the durable acknowledgment. This flag waits for input and
is only intended as a test checkpoint.

## Verify both databases

```sh
blood test pkg/work/durable/sql
python3 tests/work/outbox.py build/orders
PG_BINDIR="$(pg_config --bindir)" python3 tests/work/outbox.py build/orders --postgres
PG_BINDIR="$(pg_config --bindir)" python3 tests/work/mail.py build/orders --postgres
```

The process tests use a temporary SQLite file and optionally create a
private loopback PostgreSQL cluster. They race duplicate placements and
compete for the last queue slot, kill a worker after its receipt, resume
another worker after a stale lease, and compare business and queue rows
directly. A PostgreSQL session also holds the earliest due row while a
worker claims the next one. The tests ignore any existing order database
settings.
