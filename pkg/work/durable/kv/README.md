# Local durable job journal

Provide `jobstore.Disk` to [`durable.Queue`](../) when one queue owner
needs to recover work from a local directory. The package uses
[Blood's key-value database](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/kv).
It requires Clock, Fs and Scheduler grants. Give the store a dedicated
private directory. The records include the job payload.

```blood
let store = jobstore.Store.open(directory)?
defer store.release()
provide { jobstore.Disk(store) } {
    let queue = durable.Queue.open(128)?
    let id = queue.submit(durable.Request { key: "report-42", payload: "42" })?
    // Poll and complete the job through this queue owner.
}
```

The [export server](../../../../examples/jobs/main.blood) opens one store
around the lifetime of its workers. Keep the service installed until the
last worker joins. Use `close()` instead of `release()` when the caller
must observe a close error. Both consume the handle. For a shared queue
with competing database owners or a submission in the same transaction
as a business write, see the [SQL outbox](../sql/).

## Recovery

On submission the [adapter](store.blood) writes the job and the last ID
in a single stable batch. Later transitions replace the job. Pruning
deletes a batch of records and preserves the last ID. A pruned key may
be submitted again and gets a fresh ID.

Reopening checks the keys, encoded records and capacity before running
the queue. An unknown or malformed record, or too many retained jobs for
the requested capacity, fails recovery. Preserve the directory for
inspection. Reopen with enough capacity for the existing records, including
jobs whose leases have expired.

A durable claim can be recovered after a crash. An external effect may
already have happened before its acknowledgement was recorded. Use
idempotent effects or [hold uncertain deliveries for review](../#when-a-destination-can-act-twice).
The [reopen tests](store_tests.blood), [effect tests](effect_tests.blood)
and [process test](../../../../tests/work/durable.py) cover those lifetimes.
