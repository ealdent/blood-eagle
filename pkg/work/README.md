# In-process work

Use [`work.Queue`](job.blood) when one caller owns the pending jobs and a
restart may forget them. The owner chooses the next ID and supplies its
operation. The queue records the attempt and result. The `work` package
needs the Scheduler grant for retry delays.

- [Supervision](supervision/) keeps application tasks running and coordinates shutdown.
- [Durable work](durable/) records submissions, leases and completions across restarts.
- [Request deadlines](../../docs/work.md#request-deadline) cancel cooperative work when the caller cannot wait.

## Run a job

```blood
test "retire a completed job after an immediate retry" {
    let queue = work.Queue.bounded(2) ?? { assert false; return }
    assert queue.admit(70) == .Accepted
    let first = queue.claim(70) ?? { assert false; return }
    assert queue.finish(first, false, 1) == .Some(.Pending)
    let retry = queue.claim(70) ?? { assert false; return }
    assert queue.finish(first, true, 1).is_none()
    assert queue.finish(retry, true, 1) == .Some(.Completed)
    assert queue.retire_through(70) == .Some(1)
    assert queue.admit(70) == .Retired
}
```

`claim` returns the current running job. Pass it back unchanged to
`finish` on the same queue. Success ends the job. A failure returns it to
pending if another attempt is available. One retry permits two attempts
in total. A stale completion changes nothing. The ticket is a local value
for a trusted owner. It carries no proof of identity between queues.

`run(id, policy, attempt)` performs the same transitions in the current
task. It retries after `policy.delay`. Cancellation during this delay
leaves the job pending. The callback owns any external effects.
[Compare the direct and supervised callers](../../examples/worker/refresh.blood).

## Control admission and retention

`Queue.new()` retains every ID by default. `Queue.bounded(limit)` accepts a
positive limit on retained jobs in all states. Both support
`enqueue(id)`, which returns true only on fresh admission. Use `admit`
when the caller needs to know why admission failed.

| Result | Meaning |
| --- | --- |
| `.Retired` | The ID is in a range the owner has permanently closed. |
| `.Duplicate` | The job still has a record. Read it with `status(id)`. |
| `.Closed` | The owner called `close()`. Existing jobs can still run. |
| `.Full` | `len()` has reached the chosen limit. A finished job still occupies a slot. |
| `.Accepted` | The owner can claim this new pending job. |

Checks run in table order. An owner with increasing IDs can release
records after an application checkpoint. `retire_through(last)` first
checks the whole prefix. If any included job is pending or running, it
returns `None` and leaves every record intact. Otherwise the call drops
terminal records in the prefix and returns the count removed. Calling
it again with a smaller or equal value removes zero records.

**This also closes gaps.** Retiring through 70 rules out a first submission
of 69. Confirm that every producer has passed the chosen ID before
advancing the boundary. `retired_through()` reports that boundary even if
the queue is empty. It lasts only as long as the queue. Retiring scans
the retained records, so batch retirements outside the request loop.
The limit covers record count. Budget the owner's mailbox, result history,
task memory and any payloads separately.

See [the retention tests](retention_tests.blood) and
[the 16-job benchmark](../../examples/worker/queue_bench.blood). Both full and partial batches reused the same table with [zero measured heap allocations after warmup](../../bench/results/f5b6191/).

```sh
blood test --frozen --engine native --skip-tag virtual pkg/work
blood test --frozen --engine vm --tag virtual pkg/work
blood bench examples/worker --frozen -k queue_retention --samples 7 --json
```
