# Vitals

The [upgrade guide](../../docs/pulse-upgrade.md) covers the former monitoring package name and imports.

Vitals is an optional in-process observer for [endpoint](../endpoint/README.md). It makes one snapshot available to multiple consumers without choosing a logging backend, export path or frontend. Use the [optional dashboard renderer](view/) to display a sample with no client script. The [monitor example](../../examples/monitor/README.md) exposes a local dashboard, JSON and Prometheus text.

```blood
let meter = vitals.Meter.new(128)
defer meter.release()
provide { Site, endpoint.Silent, vitals.Observe(meter) } {
    endpoint.serve_bounded(4120, table(), endpoint.defaults())?
}
let summary = meter.snapshot()
```

An application with its own observer can call `meter.start()` just before
dispatch and `meter.finish(event)` once on every completion, including
errors. Supply the standard method and declared route pattern in the
endpoint event. Keep request targets and parameters out of it.
`vitals.Observe` makes both calls for you. Use one path per meter.

Supply a monotonic clock, task pool and host services in the surrounding scope. Replace `endpoint.Silent` with another observer to retain its callbacks alongside the counters. The observer runs in the calling worker or listener. Avoid slow I/O and measure any custom logging.

## Meaning of a sample

- Active and peak count application dispatches. Active includes the request taking a snapshot. Completed totals include normal responses, early middleware replies and unmatched requests. A handler can finish after a peer disconnects.
- Duration covers middleware and handler work after a request reaches a worker or inline handler. It excludes socket I/O, worker queueing and time spent reporting. JSON durations are nanoseconds. The eight histogram entries count disjoint ranges with inclusive upper bounds of 1, 5, 10, 50, 100, 250 and 1000 milliseconds, then all longer requests. Prometheus buckets are cumulative seconds.
- [Worker delay](../endpoint/README.md#worker-timing) covers the interval from the transport timestamp until worker dispatch. It can include body buffering and scheduling. Only a timed worker increments `worker_samples` and contributes to `worker_delay_ms` (sum), `max_worker_delay_ms`, the eight `worker_delay` buckets and the `blood_eagle_worker_delay_seconds` histogram. Inline replies and admission failures leave these fields unchanged. An observed zero counts as a sample.
- Byte counts use buffered request and response bodies at dispatch. These are logical sizes. HEAD, compression, headers and network framing can change wire size.
- The key for a route series is the standard method plus declared route pattern. Missing routes and excess labels contribute to aggregate totals and `unlabelled`. The default limit is 128, capped at 1024. Zero disables series. Methods over 16 bytes and patterns over 256 bytes never enter the registry. Keep sensitive literals out of route declarations.
- Transport counters observe the standard inline exchange's close reasons. Overflow includes worker admission refusals. It can also describe output overflow. An admission refusal is distinct from a handler returning 503. Parser failures happen before application dispatch. A transport with custom callbacks must forward its own lifecycle events.

Updates and snapshot copies use a single mutex. Size the registry for the application. Export, render and write the copied sample after releasing the lock. Counters saturate at the maximum unsigned 64-bit value. Restarting a process resets its counters. No cross-process aggregation or access control is implied.

## Separate failure causes from response codes

Set `failures: true` in `vitals.Options` to count the
[failure reported by the endpoint](../endpoint/failure.blood).
An exchange can report one cause. A successful `resolve` clears an
earlier cause. Directly setting the response leaves the cause alone.

```blood
let meter = vitals.Meter.configure(vitals.Options { failures: true, route_limit: 64 })
defer meter.release()
```

| Selection | Final status | Change in the sample |
|---|---|---|
| Router found no route | 404 | One `routing`, one client error, usually no route label |
| Middleware used `reject` with 403 and a hook redirected | 303 | One `rejected`, no client error |
| A typed action used its fallback | 503 | One `fallback`, one server error |
| Handler directly chose 503 | 503 | One server error |
| Worker lane refused the request or the deadline elapsed | 503 | No dispatch, so no change to these counts |

The final application status still determines `client_errors` and
`server_errors`. Never add either to the failure counts. For the
original status of an individual request, use the
[completion log](../endpoint/logger/) or [dispatch span](../endpoint/tracing/).
The two can see different stages of a response.

Read `sample.total.failures`, each route's `counts.failures`, and
`sample.unlabelled_failures` for requests that did not get a label. The
three fixed fields also appear as values of the Prometheus `source`
label on `blood_eagle_failures_total`, `blood_eagle_route_failures_total`
and `blood_eagle_failures_unlabelled_total`. Each retained route adds
three time series. No status, exception text or extra path becomes a
label. The existing route limit applies, including zero. The dashboard
shows the totals and a brief breakdown under each affected route.
Leaving the option off omits these fields and series.

## See requests while they run

Use `vitals.Meter.new(128, true)` to track activity by method and
declared pattern. `vitals.Observe` registers a route when dispatch
starts. Its row can show active work before the first completion.
The JSON `activity` object holds `active` now and `peak` since process
startup. The dashboard's own request appears while it takes its snapshot.
Queued requests and refusals have yet to enter dispatch and do not count.
A route's peak can differ from its worker limit. Inline work also counts.
Peaks need not happen at the same time, so do not add them.

All starts beyond the label budget, including unmatched requests, share
`unlabelled_activity`. The Prometheus gauges are `blood_eagle_route_active`
and `blood_eagle_route_peak_active`, with `blood_eagle_unlabelled_active`
and `blood_eagle_unlabelled_peak_active` for the shared bucket.

A custom observer must call `meter.start(method, pattern)` and
`meter.finish(event)` with the same method and declared route pattern.
No request ID or input from a URL is retained. This mode adds a lookup
inside the existing lock at dispatch. The default meter retains aggregate
active and peak counts and first records a route on completion or refusal.

## See requests that expired before dispatch

A worker can take an admitted request from the queue too late to run
the handler. With an [age limit](../endpoint/#refuse-work-that-waited-too-long)
and the built-in buffered application worker, the first such event adds
`expiry` to a snapshot. It holds `count`, `unlabelled` and `last`.
The last event includes `delay_ms`, `limit_ms` and `retry_after_secs`.
The clock starts at the transport timestamp, so delay includes time spent
buffering a body. It can exceed the configured limit if every worker was
busy. The worker checks on receipt. A [keyed listener](../endpoint/keyed/#skip-expired-requests-when-a-slot-opens)
can also report an expired waiter when its key frees a slot.

The dashboard adds **Expired** beside the route counts. A route with an
expiration gets an `expired` count in JSON. Prometheus exports
`blood_eagle_worker_expired_total`, `blood_eagle_worker_expired_unlabelled_total`
and `blood_eagle_route_worker_expired_total`. Missing and excess labels
share the unlabelled count. The event does not increment requests, handler
errors, admission refusals, active work or either latency histogram.

`vitals.Observe` forwards expiry notifications after releasing its lock.
A custom worker can call `meter.expired(method, pattern, age)` once with
the decision from `endpoint.expiration`. Do this only when the worker
does not already report the event through the observer.

## See how many worker requests are outstanding

```blood
let meter = vitals.Meter.configure(vitals.Options { activity: true, occupancy: true })
defer meter.release()
```

`occupancy` enables counting on a lane wrapped with
`vitals.ObserveAdmission(meter)`. Omit `activity`
to omit per-route activity. Occupancy is independent of route labels.

A successful submission adds one ticket. A collected reply or abort
returns it. When the lane detaches, it returns all its remaining
tickets, even if detached handlers take longer to exit. This covers
work waiting in a per-key queue, in the pool, inside the handler or
waiting for its result to be collected. Inline work, failed submissions
and channel event queues consume no tickets. A request for the metrics
can itself hold a ticket.

Read `occupancy.in_flight` and
`occupancy.peak_in_flight` in JSON. The two Prometheus gauges
are `blood_eagle_worker_in_flight` and `blood_eagle_worker_peak_in_flight`.
The dashboard shows both under **Worker requests in flight**.
For example, three outstanding requests on a two-worker listener can
mean that one request is waiting. The gauges alone cannot tell you where.

The listener updates shared atomic counters after successful offers and
after collecting a batch. Different listeners can contribute to one
meter. Each wrapper belongs to one reactor at a time. Do not bypass the
wrapper when draining or detaching. Reading the gauges happens separately
from the application snapshot. A handler can start before its submission
is counted. Do not subtract the active count to estimate queue depth or
use the sample as an admission decision.
The [collection benchmark](../../bench/results/2551ddd/) measures
per-request allocations with and without these gauges.

## Diagnose unfinished uploads

The [HTTP/2 input limit](../endpoint/http2/#limit-pending-http2-request-bytes)
can refuse a request before the application offers it to a worker.
`vitals.Observe` listens for `pending_refused`. After the first such 503,
the JSON sample includes `pending_body_refusals`. For example,

```json
{
  "declarations": 2,
  "blocks": 1,
  "last": {
    "maximum_bytes": 1048576,
    "held_bytes": 1048570,
    "offered_bytes": 8,
    "declared": false
  }
}
```

Here two declared lengths exceeded the space available when the headers
arrived. One request exceeded it during transfer. At the last refusal
the listener had six bytes free when an eight-byte block arrived.
`held_bytes` includes any earlier bytes from that stream. Releasing the
stream can immediately change capacity. The sample keeps the values at
the decision point. A shared meter combines counts from its listeners.

Prometheus exposes `blood_eagle_pending_body_refusals_total` with
`stage="declaration"` and `stage="block"`. There is no route label.
These requests never enter worker admission, start an action or count
as a transport close. Size errors and timeouts have separate causes.
A replacement listener can call `meter.pending_refused(event)` once
when it rejects an incomplete upload for aggregate byte pressure.

## See when a request body fills the budget

A worker pool can have free slots and still refuse a request because
its body would exceed the [byte budget](../endpoint/README.md#limit-admitted-body-bytes).
Attach the same budget to the meter once during startup.

```blood
let budget = endpoint.BodyBudget.new(8 * 1024 * 1024)?
defer budget.release()
meter.watch_bodies(budget)?
provide { http.WorkerLane.FromPool(pool), endpoint.LimitBodies(budget, limits),
          vitals.ObserveAdmission(meter) } {
    endpoint.run_pool(move config, pool, limits, signals)?
}
```

The meter keeps its own handle until release. A second attachment fails
with `endpoint.InvalidLimits` so the cumulative count cannot silently
reset. Multiple listeners can share the same budget. Attach the meter
to their common budget to report all of them together.

| JSON field in `body_budget` | Prometheus series | Meaning |
| --- | --- | --- |
| `maximum_bytes` | `blood_eagle_worker_body_limit_bytes` | Configured limit |
| `held_bytes` | `blood_eagle_worker_body_held_bytes` | Currently reserved, including offers in progress |
| `refused` | `blood_eagle_worker_body_refusals_total` | Offers that could not reserve bytes |

A body refusal can also count in the outer admission and transport
totals. Do not add these counts. Slot refusals, per-request size
errors and incomplete uploads leave the body refusal counter alone.
The snapshot reads the budget's existing counters independently.
This adds no per-request observer work. Without an attachment, JSON,
Prometheus and the page omit the budget.

## Distinguish refused work from failed handlers

Wrap the HTTP worker lane with `vitals.ObserveAdmission(meter)` when
building a listener. Keep `vitals.Observe(meter)` for application events.
The [monitor example](../../examples/monitor/main.blood) wires both to one
meter. Here `pool` is the bounded worker pool for this listener.

```blood
provide { http.WorkerLane.FromPool(pool), vitals.ObserveAdmission(meter) } {
    endpoint.run_pool(move config, pool, limits, signals)?
}
```

The caller supplies the exchange, handler and other listener services.
If using a [per-key queue](../endpoint/keyed/), wrap its final lane
instead of the individual pools. This counts a refused submission once,
including a refusal at the route limit before any worker sees the job.
An accepted submission does not take the meter lock at this step.

After an active lane claims the listener, `sample.admission` records
refusals. Its `last` field holds the most recent in-flight count, limit
and optional retry delay supplied by the lane. It is empty until the
first refusal. Shutdown can refuse work with spare capacity. A refusal
can also cause a transport overflow, so never add those counters.
A handler that returns 503 contributes to application errors instead.
An age check runs after admission and before dispatch. Expired requests
have their own counters.

All refused submissions contribute to `blood_eagle_worker_refusals_total`.
The route table shares its label limit with completed requests. A refusal
can create a row with zero completions. The optional `refused` field on a
route counts refusals for that method and declared pattern. Prometheus
exposes `blood_eagle_route_worker_refusals_total` and
`blood_eagle_worker_refusals_unlabelled_total`. No customer key, actual
URL, body or query is recorded. Omitting this layer keeps the original
snapshot and exposition format.

Run `blood test pkg/vitals`. The exposition format follows [Prometheus text 0.0.4](https://prometheus.io/docs/instrumenting/exposition_formats/).
