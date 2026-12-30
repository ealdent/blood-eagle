# Worker limits per key

A busy resource can occupy every worker even when requests for other resources are fast. The [listener measurements](../../../bench/results/1b5012d/) show how that happens. Use this optional package to limit how much of **one shared worker pool** any single resource, account or route may use.

[Controlled runs](../../../bench/results/824ba98/) show what the cap buys and what it costs. When only one key was slow, capping it at six of eight workers reduced the fast book's p95 from 18.817 ms to 0.487 ms. The slow book completed 25% fewer requests per second.

Use [`eagle new shelf --route-workers 2`](../../../tools/eagle/README.md#limiting-workers-per-route)
for a starter with a replaceable route classifier and startup limits.

## Choose the key in the application

```blood
layer ByProject: keyed.Partition {
    fn key(route_id: u32, req: http.Request) -> Option<u64> {
        if route_id == 1 || route_id == 2 {
            return .Some(std.num.parse_u64(req.param(0) ?? "") ?? return .None)
        }
        .None
    }
}
```

The listener matches a route and buffers the request. Before worker admission, `Partition.key` sees the route ID and request. Return the same number across paths that share a resource. A missing key shares the global budget without additional limits. Inline routes skip this classification entirely. To give each route its own allowance, use the built-in `keyed.ByRoute`.

Run this callback quickly. Worker middleware has yet to run. Choose a key you can trust at this point. A freely chosen customer ID or unverified header cannot enforce tenant isolation. Use a route group when callers could bypass the limit by supplying a different key. Cap request sizes separately.

```blood
provide { std.sys.Host, std.tasks.PoolTasks, MySite, endpoint.Silent, ByProject } {
    keyed.serve(4100, table(), endpoint.Limits {
        workers: 8, max_in_flight: 32, max_worker_delay_ms: 500,
    }, keyed.Policy { parallel: 4, max_in_flight: 16 })?
}
```

Up to four requests for one project enter the worker pool. Twelve more can wait for that key. A seventeenth gets 503 with the listener's retry interval. Other keys share the remaining capacity. Many distinct keys can still fill the pool. Use [reserved workers](../README.md#reserve-capacity-for-a-second-workload) when one class needs a guaranteed share under any other traffic mix.

The total cap includes requests waiting on a key, work in the underlying queue, active handlers and uncollected replies. Choose `1 <= parallel <= workers` and `parallel <= max_in_flight <= total max_in_flight`. The [policy validator](queue.blood) runs before binding. As in the [regular listener](../README.md), use `serve_on_signals` with a watcher opened before the first task, or `run` with your own HTTP exchange, worker handler and server configuration.

## Protect reads when updates compete for a row

In the [PostgreSQL catalog](../../../bench/compare/postgres/contention/admission.blood),
only the update route returns a key, the numeric book ID. Requests over
the per-book limit wait at the listener, leaving HTTP workers and
repository tasks available for reads and other books. To protect
capacity, choose a limit below the number of connections competing
for the same row. Distinct keys can still occupy the entire pool.

The [contention study](../../../bench/results/phoenix-2d9710d/contention/README.md)
shows why the choice belongs to the app. With 64 clients alternating
reads and updates, four concurrent writers on a pool of eight reduced
read p99 from 53 to 4 ms. Update p99 rose from 70 to 147 ms. Measure
each operation separately. The cap applies to one listener and says
nothing about other writers in the database. Keep the database's own
concurrency and transaction checks.

## Order and shutdown

Each completed worker reply frees its key's slot **on collection**. The [lane](lane.blood) promotes the oldest waiting request for that key with its original connection generation and start time. Results may finish out of order when multiple slots run together. A key disappears after its last completion. One map holds all waiting requests and another tracks submitted connections. Space scales with the overall admission cap.

With ordinary workers, a client disconnect alone does not cancel admitted work. Release cancels queued requests, wipes the waiting buffers and detaches the underlying pool. A handler that has already started needs its own deadline. Only empty or buffered request bodies are supported.

## Skip expired requests when a slot opens

An [age limit](../README.md#refuse-work-that-waited-too-long) includes
time spent waiting for the key. When the listener collects a completion,
the built-in `serve` helpers check the oldest waiter before forwarding it
to the pool. If its age has reached the limit, the listener returns 503
with `Retry-After` and `Cache-Control: no-store`, then tries the next
waiter in order. The handler never sees the skipped requests. This can
save a worker round trip per expired request in a burst.

Each drain can skip up to four requests and clear up to 256 KiB of their
receive buffers across **all** keys. If a request would exceed either
budget, the worker checks it as usual. A worker still checks every job
at dispatch because an eligible request can age in the shared pool.
Neither check interrupts a running handler or wakes the listener on a
timer. A request can wait well past its limit before a slot opens.

[The queue measurements](../../../bench/results/679fc71/) compare four,
eight and 32 skips per pass. The largest batch reduced the number of
worker visits but sometimes made a fresh request for a different key
wait several milliseconds longer.

Custom wiring leaves the decision to the worker by default. To use the same early check with `keyed.Lane` or
`keyed.Reserved`, provide `keyed.CheckPromotion(limits)` before the lane.
Use the same limits and observer as the worker. A custom `Partition.expiration`
runs while the scheduler is locked. Limit it to reading the clock and
checking the timestamp. Once the lock is released the listener calls
`Partition.retire` for the skipped client and `Partition.expired` for the
measurement. Keep both callbacks brief. [Vitals](../../vitals/#see-requests-that-expired-before-dispatch)
counts the event once.

## Try it

The [catalog](../../../examples/catalog/main.blood) uses the decoded numeric book ID across JSON, HTML, edition and featured routes. The featured book and book 7 share a limit. By default this policy is off. The per-book admission cap defaults to half the total, rounded down and raised to at least the per-book worker count. `config` shows the effective values and their sources.

```sh
blood test pkg/endpoint/keyed --engine native
blood build catalog.main -o build/catalog
python3 tests/listener.py build/catalog
BLOOD_PER_BOOK_WORKERS=4 BLOOD_PER_BOOK_MAX_IN_FLIGHT=16 build/catalog config
BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32 BLOOD_PER_BOOK_WORKERS=4 \
  BLOOD_DELAY_ID=42 BLOOD_DELAY_MS=100 build/catalog serve
```

In the catalog, per-book limits require the regular single listener and pooled JSON. Separate HTML reservations and the compact listener use different dispatch policies.

## Combine a reservation with a key

A [reservation](../reserve.blood) keeps one class of requests from using the workers or admission slots of another class. A key limit keeps a single resource from filling the reserved class. Use both when reads must always have capacity and independent edits should be able to proceed together.

```blood
provide { Writes, ByProject } {
    keyed.serve_reserved(4100, move records,
        endpoint.Limits { workers: 8, max_in_flight: 32 },
        endpoint.Reservation { workers: 2, max_in_flight: 8 },
        keyed.Policy { parallel: 1, max_in_flight: 2 })?
}
```

Here `Writes` is an application implementation of `endpoint.Classifier`. The listener calls it once per matched worker request. A false result sends the request straight to the common pool of six workers and 24 admissions. A true result calls `Partition.key` and charges the request against the reserved eight slots, even while it waits for its key. A missing key skips only the per-key limit. Neither callback should wait on I/O or do expensive parsing.

In this example at most one request per key can enter the two-worker pool. One more can wait in FIFO order. On completion the listener submits the next request for the same key directly to the reserved pool. The third simultaneous request for that key gets a 503 with `Retry-After`. Different keys can still fill the entire reserved budget. Both policy limits are checked against the reservation. To leave room for another key, choose values strictly below both reserved limits.

Use `serve_reserved_on_signals` with a signal watcher opened before application tasks or `run_reserved` for a custom exchange. Both pools share one listener wake handle and drain together. The same body restrictions and disconnect semantics apply to queued requests. Limits belong to this listener. [Common Shelf](../../../examples/library/main.blood) applies this to member mutations and keeps a database version check across application instances.

## Stop disconnected reads

Use [linked workers](../LINKS.md) to withdraw eligible reads before
dispatch or let a handler abandon a wait. Both linked helpers install
`keyed.Watching`. For a custom lane, provide it between the application's
partition and `keyed.Lane` or `keyed.Reserved`, with the same registry you
pass to the listener. See the [mixed HTTP setup](../../../examples/multiplex/admission.blood).

The queue holds links to the previous and next waiter so it can remove
one disconnected request without scanning or moving its peers. The next
collection releases the key and class permit. A late close for a different
request on the same connection is ignored. The original job keeps its
worker. Remaining waiters keep their FIFO order.

After promotion the pool owns the permit through completion. A worker
can skip a disconnected read before dispatch. A disconnected write
uses ordinary scheduling and completion by default. The optional
partition lifecycle methods run on the reactor and must stay cheap.
