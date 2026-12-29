# A bounded repository queue

A shareable HTTP worker can send a typed command to a resource that must stay inside its own task. This is useful for [Blood's SQL database service](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/db.blood), whose layers can run in a scoped task but cannot back a shareable service directly. The queue requires no SQL, filesystem or HTTP dependencies.

```blood
let queue = repo.Queue.new<u64, u64>(16)?
defer queue.release()
let sender = queue.sender()
defer sender.release()
scope {
    let owner = fork { repo.run<u64, u64>(queue, { n => n * 3 }) }
    defer { queue.close(); std.tasks.Task.join_ok<()>(move owner) }
    let reply = repo.call<u64, u64>(sender, 14)?
    assert reply == 42
}
```

Provide a native task pool around the scope. Borrow the sender in a shareable application layer. Use one owner per queue for resources requiring serialization, one operation per call and owned, portable values. Keep transactions on the owner by making each transaction a single command. A reply can itself be a `Result` carrying a domain error.

The capacity limits **waiting** commands, in addition to the current operation. A full queue returns `.Busy` immediately. A closed queue or cancelled wait returns `.Closed`. The latter does not say whether the operation completed. Make retries idempotent when required. The owner never blocks on delivery to a departed caller. Each operation must bound its own work. A slow one can delay all users of that resource. Use independent owners for unrelated resources.

Close admission before joining the owner. A normal close drains accepted commands. Releasing the last sender also closes admission. Release the queue after joining, including on error. Run `blood test pkg/repo` for the concurrency contract.

## Bound how long a caller waits

Use [`repo.call_for<Q, R>(sender, move command, timeout_ns)`](deadline.blood) to limit the reply wait after admission. An atomic claim shared by owner and caller settles a race at timeout. This adds one shared allocation to the timed path. Untimed calls use no claim. A timeout of zero skips admission.

| Wait error | What happened | Can this command still change state? |
| --- | --- | --- |
| `Busy` | All waiting slots were full. | No |
| `Closed` | Admission closed or the caller departed before ownership passed. | No |
| `Expired` | The caller withdrew the command before execution. | No |
| `Unconfirmed` | The owner took responsibility before the caller stopped waiting. | Yes |

Use `repo.call_while<Q, R>(sender, move command, allowance)` to
recheck an external budget during a wait. The callback returns the
number of nanoseconds until the next check, or zero to stop. It runs
before admission and after a slice expires. The ordinary reply path
returns as soon as the owner answers. Each call sends at most one
command. A slice expiring never resubmits it.

The caller owns the clock and cancellation policy. Include the time
left until an absolute deadline when choosing a slice. A callback
that always returns a positive duration can wait indefinitely.
Keep the callback short and independent of the database owner. See
[the library read window](../../examples/library/repository.blood).
The repository itself gains no clock, HTTP or scheduler dependency.

A withdrawn command occupies its queue slot until an owner sees it. Already running work needs its own database or service deadlines. An unconfirmed write may have committed. Use a stable idempotency key or check its outcome before retrying.

## More than one reader

When the resource supports parallel reads, run several scoped tasks calling `repo.run` on a separate shared read queue. Each command goes to one available owner. Completion order can differ from submission order. The handlers must be interchangeable. Keep writes and transactions that need serial ownership on one writer queue. The read queue and write queue can have different admission limits.

Close the queue once and join **all** its owners before releasing it. A receiving owner interrupted by cancellation closes the shared queue and refuses queued calls. Already claimed commands can finish independently. [Tests](deadline_tests.blood) keep a reader blocked while a second reader completes and check both sides of a timeout.

## Make a sequence of writes atomic

Send one composite command to a repository owner when all its steps must commit together. The [named transaction runner](transactions/README.md) accepts a bounded list of application commands, a typed initial value and a callback that runs each command on the current SQL transaction. The caller receives a committed result or an error identifying the point of failure. Independent queue admissions can be interleaved with another caller's operations.

## Scope list queries and load related records

[Queries](queries/) builds predicates and deterministic pages from typed Blood tables. An application supplies the access predicate and the fields available for filters and ordering. Batched association queries apply the predicate to every batch and cap the total number of child rows. This package is independent of the mailbox. It can run on a repository owner, directly inside a transaction or anywhere else with `sql.Db`.
