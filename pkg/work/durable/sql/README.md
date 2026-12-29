# A transactional outbox for Blood SQL

Use `outbox` when a database change and the work it schedules must survive
a restart together. The application supplies [Blood SQL](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/sql)
and chooses SQLite or PostgreSQL. The queue depends on the shared
[delivery policy](../) and SQL. It has no HTTP dependency and opens no
connections itself.

**Delivery is at least once while retries remain.** A worker can disappear
after its effect commits and before it acknowledges the job. Use a stable
business key at the destination. A lease prevents a late acknowledgment
from finishing a newer attempt. It cannot undo an effect.

## Install and submit

1. Add the three migrations from `outbox.migrations(sql.Db.dialect(), first)?`
   to the application's migration sequence. Reserve three consecutive
   positive versions starting at `first`. Apply the complete sequence
   before receiving requests or starting workers.
2. Open `outbox.Queue.open("orders", 4096)?` under the application's
   `sql.Db` provider. The first open establishes the capacity. Later opens
   must agree. Names use 1 to 128 ASCII letters, digits, dots, dashes or
   underscores. Each name has its own keys and capacity.
3. Call `queue.submit(request)?` within the transaction that changes the
   business record. Propagate a failure to roll back both changes.

```blood
sql.tx_write<u64>({ mut tx =>
    provide { sql.InTx(tx.id()) } {
        let _ = sql"INSERT INTO orders(id, cents) VALUES($id, $cents)".exec()?
        queue.submit(durable.Request { key: "order-$id", payload })?
    }
})?
```

The inner submit uses a savepoint. Its ID is provisional until the outer
transaction commits. Without the enclosing `sql.InTx`, submission commits
independently. The [orders example](../../../../examples/orders/ledger.blood)
also handles a repeated order number after the delivery record is gone.

An identical request under a retained key returns the same ID, even at
capacity. A different payload or schedule under that key returns
`Conflict`. A new key at capacity returns `Full`. Requests have the
[ordinary durable limits](../model.blood) plus SQL's signed 64-bit
timestamp range. Job keys cannot contain a null character.

## Deliver and recover

Provide `outbox.Consumer(queue)` for `durable.Consumer` and an
application `durable.Handler` to use `durable.run(stop, options)?`.
Give each concurrent runner a database provider with access to a
connection. Call the runner outside a transaction so the lease commits
before delivery. It holds no queue lock during the application callback.
Storage failures reach the supervisor as `durable.Error.Storage`.
Recheck the job if a connection failed during a commit.

A custom worker can call `poll(now, duration)`, `extend(lease, now, duration)`
and `finish(lease, outcome, now)` directly. Supply trusted Unix milliseconds
and keep the clocks on all workers synchronized. The standard consumer
reads the wall clock itself. Keep the replacement lease returned by
`extend`. The previous lease can no longer acknowledge work. Cancellation
also invalidates an active lease. The worker must cooperate to stop its
own side effects.

- `Ready` carries one delivery. Every claim consumes one attempt.
- `Continue` asks the worker to poll again after advancing 16 due jobs
  without a delivery. A large expired backlog cannot keep a single
  transaction open indefinitely.
- `Idle` means no immediately claimable job was found. PostgreSQL skips
  rows another worker has locked. A skipped row may become ready again.
  SQLite permits a single writer and checks for due work before opening
  a write transaction. `next_due()` is a scheduling hint.

The queue prefers the earliest due time, then the lowest ID. Completion
order can differ across workers. A retry, deadline or lost lease follows
the [same transitions](../) as the local journal. Workers can call
`lookup(key)` to inspect a job. `len()` includes terminal records.

## Bound retention

Choose a replay horizon and run `prune(before, limit)` periodically.
Set a limit of 1 to 4096. Each call removes at most that many terminal records with a completion time
strictly earlier than `before`. Pending and leased records retain their
slots. A pruned key can be reused. Generated IDs are never recycled by
pruning. Retain the destination's deduplication record for as long as the
business operation must stay unique.

Producers and pruning serialize on one namespace counter on PostgreSQL.
SQLite serializes writers for the database. Set application-specific
connection and lock timeouts. Use the public methods to change the queue
so rows and capacity accounting remain consistent.

Run `blood test pkg/work/durable/sql` for deterministic lease and transaction
checks. See [the two-database process tests](../../../../tests/work/outbox.py)
for crash recovery, concurrent submissions, stale completions and row
locking.

## External handoffs

[Review on loss](../README.md#when-a-destination-can-act-twice) also
works across independent SQL workers. Submit jobs inside the business
transaction. Run the consumer **after** that transaction commits.
`poll`, `begin_effect` and `finish` must each commit independently.
A savepoint inside a transaction that later rolls back cannot protect a
delivery. The [orders application](../../../../examples/orders/) demonstrates
both policies in separate queues.

Upgrade workers before enabling the new states. The existing three
migrations suffice. A job in review is inactive and reserves the maximum
signed 64-bit due time. Even an older pruner's strict less-than cutoff
cannot reach it. A tagged status stores the actual time for decoding
the job. The schedule index keeps each namespace's review references
together, so `queue.reviews(after_id, limit)` can read them in ID order
without fetching job inputs. `queue.resolve(item, decision, now)` locks
the matching job, checks the attempt and records one decision. Use Unix
milliseconds for `now`. Neither operation polls for expired leases.
