# Who owns a catalog task?

Grant `.Scheduler` to the `work` dependency. A queue runner starts structured tasks. The [durable owner](../pkg/work/durable/) also needs `.Clock` for lease operations.

The [implementation experiments](implementation-plan.md#give-work-an-owner) distinguish three lifetimes. A lookup ends with its caller. A featured-book refresh belongs to the application. An export survives loss of the application process.

The [HTTP export application](../examples/jobs/README.md) brings these lifetimes together. Its request commits the submission and returns, an application-owned [supervisor](../pkg/work/supervision/README.md) manages workers, and a [journaled queue](../pkg/work/durable/README.md) persists their attempts. Use it for a reusable implementation with bounded retries and leases. The experiments below isolate the individual behaviors.

When a handler must save a business record and schedule work atomically,
use the [SQL outbox](../pkg/work/durable/sql/). The [orders example](../examples/orders/)
writes the order, submits one delivery under the same transaction, then
commits both. A separate process claims the delivery, writes a receipt and
acknowledges the job. An order number uniquely identifies the receipt, so a
crash after writing it can repeat delivery safely. An exhausted or cancelled
job can leave an order without a receipt. Inspect and handle those cases
according to the application's policy.

Run these commands from the repository root after fetching the locked Blood packages. The crash driver uses Python 3 on Unix as the outside process that kills and restarts the Blood binary.

```sh
blood test --engine vm --tag virtual pkg/work
blood test --engine native --skip-tag virtual pkg/work examples/worker
mkdir -p build
blood build worker.main -o build/worker
build/worker refresh
build/worker refresh --direct
python3 tests/work/restart.py build/worker
```

For delivery to an external system, the [orders example](../examples/orders/)
contrasts two recovery policies. A database receipt deduplicates by order ID.
An email relay may accept a message without returning a reply, so the
[mail worker](../examples/orders/mail.blood) marks the handoff before
sending and holds ambiguous attempts for reconciliation.

## Request deadline

[The deadline tests](../pkg/work/deadline_tests.blood) race a cooperative, 30-second lookup against Blood's `with_timeout`. The child reports when it starts, catches cancellation and runs cleanup. All three events must already be visible when the caller receives the timeout. The virtual clock advances exactly 20 milliseconds. The native test uses a separate task pool and a 150-millisecond budget.

Use this bound for work that cooperates with cancellation. A blocking operation that ignores cancellation can delay the join. The [Blood concurrency guide](https://github.com/anomalyco/blood/blob/v0.0.25/docs/guide/concurrency.md#scoped-tasks) lists operations cancellation wakes. Socket disconnect detection is a separate property of the HTTP adapter.

## Featured-book refresh

[The reusable work package](../pkg/work/) depends only on the standard library. Each queue has one mutable owner. Enqueue reserves a numeric ID, claim issues a ticket with an attempt number and finish accepts only the current ticket. A failure returns the job to pending until the retry budget runs out. Success and exhaustion are terminal. Closing admission lets the owner drain accepted work.

[The worker example](../examples/worker/refresh.blood) uses the same queue and refresh operation in both modes. The direct runner executes requests in order. The supervised runner passes owned IDs through a 16-message channel to a scoped task. The producer can observe refusal from `try_send`. Once the application callback returns, the owner closes admission, waits up to the drain budget, cancels overdue work and joins. The report includes elapsed-deadline status, discarded work and each terminal result.

Both commands start from book 7. The first refresh fails once, waits 20 milliseconds and switches to book 42. The second requests a missing book. After three attempts it reports exhaustion while 42 remains featured. The [native tests](../examples/worker/refresh_tests.blood) also check duplicate admission and interruption during a retry delay. The [virtual tests](../pkg/work/job_tests.blood) pin the retry schedule without real sleeps.

This example supervises recoverable failures. [A runtime trap can terminate the process](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/README.md#traps-and-recoverable-failures). This example bounds the mailbox and retains completed IDs and history for one run. A long-running owner with increasing IDs can [bound retained jobs](../pkg/work/#control-admission-and-retention) and retire an entire completed prefix. Budget application-owned result history separately. `build/worker load 500` and `build/worker load-ms 1000` run fresh batches of at most 16 refreshes and emit a JSON count and elapsed nanoseconds. These measurements include task setup and teardown. They exclude disk I/O.

## Catalog export

Try a private scratch directory. The same ID always names the same export.

```sh
store=$(mktemp -d)
build/worker enqueue "$store" 42
build/worker drain "$store"
build/worker list "$store"
```

[The export runner](../examples/worker/export.blood) uses [Blood's key-value store](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/kv/README.md#ownership-and-transactions) in stable durability mode. Its directory lock gives one process exclusive ownership. The command captures the two-book fixture with the job to keep the data stable across upgrades. It runs independently of the web server.

| Committed operation | What a replacement process sees |
| --- | --- |
| Write the snapshot at `pending/42`, then acknowledge acceptance | The pending record is available to the next drain. Duplicate submissions leave it intact. |
| Publish the snapshot at `exports/42` | Both records exist. Replay checks that the published bytes match before doing anything else. |
| Delete `pending/42` | The export remains visible. A second drain has no work. |

[The crash driver](../tests/work/restart.py) kills one process after acknowledgement and another after publication. Each stops at a pipe barrier before the next write. Fresh processes check both records, replay, repeat the submission, drain again and verify exactly one visible export per ID. If a commit's result is unknown, reopen the store and retry with the same ID.

Delivery may repeat. The stable key makes this particular side effect idempotent. Other destinations need their own duplicate handling. The experiment covers process death on one machine, with small trusted data sets, a single writer and a full scan of pending entries. Power loss and multi-host coordination remain untested.
