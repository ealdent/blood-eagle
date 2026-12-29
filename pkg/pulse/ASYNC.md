# Queue-backed async assigns

A count can take longer than the page that requested it. Use [an async assign](async_assign.blood) to refresh a value, reject delayed completions and release work when the view leaves. Each assign holds one typed result. To publish related values together, return a struct containing those fields.

The application owns the worker pool, view lock, authentication and presentation. Hold the owner's lease from the first state check through installation of a reply. Pass the worker just the input it needs. Keep tickets private to the server and use each ticket with its original queue. Different queues can issue the same ticket number.

## Start and complete one request

A disconnected page can render `AsyncResult.deferred<T, F>()` as a loading placeholder. It reserves no work. If the user will explicitly start the request later, use `AsyncResult.new<T, AsyncLoad, F>()` to begin idle. A script-free route can run the same business function directly and render `AsyncResult.success<T, AsyncLoad, F>(value)`.

After connection, an application can use a queue that returns `Result<T, F>`. The following example processes a single job synchronously for testing.

```blood
let jobs = pulse.Jobs.new<str, Result<u64, str>>(1, 30000)?
defer jobs.release()
let count = pulse.AsyncResult.deferred<u64, str>()
let ticket = jobs.assign_async(mut count, "coastal", 1)?
assert jobs.step({ _, area => .Ok(area.len()) })
assert jobs.consume_async(mut count, ticket, 2) is .Ready(_)
assert count.value() is .Some(total) && total == 7
```

In a server, [scoped workers](README.md#asynchronous-assigns) process tasks. Forward completion notices to the same membership and authenticate that owner before collecting results.

- `assign_async` starts work and stores the ticket in the loading state. Starting again replaces the previous ticket, even at capacity. Refused admission leaves the assignment unchanged.
- `consume_async` moves a worker's success or business failure into the assign. A business failure preserves the last value.
- `cancel_async(mut count, ticket, "Cancelled")` records an application failure and discards the corresponding job. A stale cancellation returns false.

The default `.Keep` preserves the previous value while refreshing. Pass `.Clear` as the final argument to `assign_async` to discard the old value on admission. Always recheck permission to display retained data.

## Prepare a fallible render

The direct calls change the assignment immediately. If rendering or encoding can fail, use the corresponding `_with` operation. Its final callback takes ownership of a candidate assign. Return the complete prepared state and response. Commit only after the operation succeeds.

```blood
let staged = jobs.assign_async_with(count, "inland", 3, |move loading| {
    let busy = loading.loading().is_some()
    (move loading, busy)
})
let .Ok((next, busy)) = staged else { fail pulse.Error.Full }
assert busy
let expected = next.ticket() ?? fail pulse.Error.MissingKey
assert jobs.step({ _, area => .Ok(area.len()) })
let delivery = jobs.consume_async_with(next, expected, 4, { reply => reply.clone() }, |move done| {
    let complete = done.value().is_some()
    (move done, complete)
})
let .Ready((finished, complete)) = delivery else { fail pulse.Error.MissingKey }
assert complete && finished.value() is .Some(length) && length == 6
```

`assign_async_with` checks capacity, stages the candidate, then rechecks admission before replacing any earlier work. A failed preparation leaves that work untouched. Admission failure returns `.Err(TaskError)`. Expiry or cancellation may have already retired the earlier ticket.

`consume_async_with` also works with a queue returning several kinds of output. Its first callback converts the relevant answer to `Result<T, F>`. Return `.Err(reason)` for a business failure that the page should display. If either callback raises an error, an unexpired result remains available to retry.

| Delivery | Owner action |
| --- | --- |
| `.Pending` | Keep displaying the current request. |
| `.Ready(output)` | The direct call already installed the result. For a prepared delivery, install the output once and send its reply. |
| `.Stale` | Ignore a notice for another attempt or a completed assignment. |
| `.Gone` | The expected job has expired or been cancelled. An active owner can render `next.rejected("Expired")`. |

`cancel_async_with` lets the application prepare a cancellation render before relinquishing work. A stale cancellation returns `.None`. On `.Some(output)` install that response.

All callbacks run outside the queue mutex. Keep them free of external side effects. Cancellation during delivery can discard a prepared value. Staging a retained success copies that value. The direct operations avoid that copy.

## Leave the view

Call `jobs.retire_async(mut count)` or the same method on a restricted [JobControl](jobs.blood). Both clear the loading marker and return whether they removed queue work. When discarding a whole view, save its ticket and cancel that ticket after the replacement mount succeeds. A running worker can finish its computation but loses the ability to publish. Check [worker state](jobs.blood) between expensive steps to stop early.

The [Field log counter](../../examples/pulse/phoenix/count_events.blood) checks the form's attempt number, maps a typed worker answer to its count and preserves concurrent paging. [Native tests](async_assign_tests.blood) cover admission, replacement, rollback, cancellation and teardown.

For a connected browser, [capture the page before queuing work](phoenix/PAGES.md#return-work-to-a-connected-page) to reject a result after edits or a replacement connection.

## Relationship to LiveView

This follows LiveView 1.2's [retained values and reset](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/async.ex#L163-L180), [connected execution](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/async.ex#L259-L282), [cancellation](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/async.ex#L302-L326) and [matching of current attempts](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/async.ex#L415-L422). Pulse uses explicit worker admission and cooperative cancellation. A single server-side value owns its typed ticket. Applications choose when to mount, replace, cancel and retire it.
