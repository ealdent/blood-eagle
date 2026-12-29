# Serving concurrent requests

The catalog uses [serve_bounded](pool.blood) for normal traffic. Supply your own shareable `Site` and `Observer` layers with a native task pool. A service used by either layer must itself support concurrent calls. Keep request state in the exchange, keep configuration immutable and synchronize shared mutable state.

```blood
provide { std.sys.Host, std.tasks.PoolTasks, Hello, endpoint.Silent } {
    endpoint.serve_bounded(4100, table(), endpoint.defaults())?
}
```

The caller handles `std.sys.IoError`, `http.RouteConflict`, `http.WorkerLimitExceeded` and `endpoint.InvalidLimits`. See [the catalog](../../examples/catalog/main.blood) for complete wiring.

[Manage the listener](MANAGEMENT.md) to control readiness, bind an ephemeral port, switch between prevalidated route selections or drain from a supervisor. Already matched worker requests keep their original handler.

## Where work runs

1. Blood's [HTTP reactor](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/worker.blood) matches a request once, buffers it within the server and route body limits, then transfers it to a worker. One connection's pipelined requests stay ordered. Different connections can make progress independently.
2. A worker looks up the declaration by ID. It runs the same middleware, handler and observer as the synchronous [Adapter](adapter.blood). The listener serializes the returned response. The pool limits serialized replies to Blood's default 16 MiB.
3. A route with `inline_handler: true` runs on the reactor. Use this only for cheap, nonblocking handlers like the catalog's `/health`. Misses and wrong methods run there too. Slow middleware or synchronous logging on this path can block other connections. Inspect a route to see its policy.

The application assigns request IDs at dispatch. Inline and pooled routes share the sequence. Completion order can differ. Parser errors, body limit refusals and admission refusals happen before application dispatch and have no application ID or finish event.

## Preview a worker selection

Call `endpoint.preview(table, method, path)` from a local tool with the
same declarations you pass to a bounded listener. It compiles a temporary
router and returns [the adapter result](routing.blood). A `.Worker(req)`
contains the actual route ID, pattern and captured parameters. Pass that
request to your own `endpoint.Classifier.reserved` or
[`keyed.Partition.key`](keyed/) layer to see where the listener would
send it. A miss or a wrong method is `.Inline` with status 404 or 405.
A query or fragment yields an early 400. Strip them first.

No handler runs and no capacity is consumed. The probe carries only the
method and path. It cannot predict decisions that need headers, a body
or a transport. Keep the actual path, captures and computed key out of
reports. See [the CLI example](../../tools/eagle/README.md#inspect-worker-capacity).

## Bounded admission

The [catalog configuration](../../examples/catalog/settings.blood) reads `BLOOD_WORKERS` and `BLOOD_MAX_IN_FLIGHT`. Run `build/catalog config` to see effective values and their origins. The default is eight workers or the runtime limit if smaller. The default total capacity is 32 or the explicit worker count if larger. The framework accepts a maximum of 65,536 in flight. Use a smaller value when requests or responses are large.

```sh
BLOOD_WORKERS=4 BLOOD_MAX_IN_FLIGHT=8 build/catalog serve
```

This admits up to eight requests across running handlers, queued requests and results waiting for collection. Once full, the listener sheds excess worker requests with HTTP 503 and a one-second `Retry-After` by default. A full pool can still delay another worker route. Reduce queue depth to prefer prompt refusal, or increase the worker count within the capacity of the downstream service.

### Refuse work that waited too long

An admitted request can still wait behind slow handlers. Set `Limits.max_worker_delay_ms` to check its age when a worker takes the job. Zero disables the check, including the clock read. The catalog reads `BLOOD_MAX_WORKER_DELAY_MS` from 0 through 60,000. For example, to let a single worker finish one 800 ms lookup while a second request expires behind it, run

```sh
BLOOD_WORKERS=1 BLOOD_MAX_IN_FLIGHT=2 BLOOD_MAX_WORKER_DELAY_MS=250 \
  BLOOD_DELAY_MS=800 BLOOD_DELAY_ID=42 BLOOD_TIMEOUT_MS=2500 build/catalog serve
```

The [listener test](../../tests/listener.py) waits for the first dispatch, requests book 7, probes health on another connection and retries the rejected request on the original connection. It repeats the exercise with reserved workers and with [compact dispatch](dispatch/).

- The transport timestamp starts the clock. It can include body buffering as well as queueing. Its resolution is one millisecond. Missing or reversed timestamps leave the job eligible.
- At or past the threshold the server returns 503 with Retry-After and Cache-Control no-store. It skips application dispatch, the request ID and the finish event. Inline work is unaffected. A slot stays occupied until the reactor collects the result.
- A worker checks the job when it takes it. The [keyed listener](keyed/#skip-expired-requests-when-a-slot-opens) can also skip expired waiters when a slot opens. A reply can arrive after this limit. A started handler still owns its I/O and cancellation. Set admission limits to bound the backlog.
- Built-in buffered workers call `Application.expired` with the method, declared pattern, observed delay, limit and retry interval. The built-in site adapters forward this to `Observer.expired`. A linked worker reports directly after checking for a disconnected reader. No start or finish event follows. [Vitals](../vitals/#see-requests-that-expired-before-dispatch) keeps expirations separate from admission refusals.
- When assembling an HTTP/1 listener over a buffered `Application`, use `run_application_pool` for one pool or supply [`CheckedWorker(limits)`](age.blood) to `run_pools` for two. The application receives expiry notifications. Replacement queues can call `checked_dispatch` with the request and original transport timestamp.
- The low-level `run`, `run_pool`, `run_unix` and `run_reserved` functions let you supply an arbitrary `http.WorkerHandler`. They use `CheckAge` as a standalone gate and have no application observer. For your own raw worker pool use `CheckAge(limits)` after the handler. A custom gate can call `expiration(limits, received_ns)`, record the result and return its `reply()`. Use `stale_reply` when only the response matters.

## Lifetimes

SIGINT and SIGTERM stop acceptance and drain active connections for up to five seconds by default. The pool then closes and joins already running tasks. Handlers must set their own deadlines. A client disconnect or the end of wire drain does not interrupt arbitrary application work. The catalog bounds simulated storage waits at 200 ms. Traps still terminate the process.

The synchronous `serve` entry point remains available to applications implementing `http.App`. Compare `build/catalog serial` with `build/catalog serve` to measure worker handoff with otherwise identical application code. `build/catalog reference` runs the original plain Blood responder.

### Stop dispensable work on disconnect

[Linked workers](LINKS.md) let an application release a worker early
when the HTTP/1 client leaves. Run `build/catalog linked` to exercise
the same routes with this policy. The listener drops abandoned queued
lookups before they reach the site. For work already in progress, the
ordinary handler can use the client identity in its exchange to watch
for a disconnect. The caller still owns deadlines and write semantics.

## Other transports

The [channel adapter](channelhttp/) shares a single HTTP/1.1 port
with WebSocket and long-poll clients while preserving inline routes
and disconnect tracking on HTTP workers.

[HTTP/2](http2/README.md) can serve several worker requests concurrently on a single connection, over prior knowledge or TLS 1.3. The [multiplex example](../../examples/multiplex/README.md) runs either listener.

The shareable `Application` service exposes route registration and a completed request to response operation. Supply `SharedSite(table())` with a site and observer to share one handler registry and request ID sequence across transports. `Inline` adapts it to `http.Exchange` and `Worker` to `http.WorkerHandler`. The latter runs only when the server provides a worker lane. A new server can also implement its own transport callbacks and directly delegate to `Application.routes` and `Application.reply`.

## Applications with background tasks

When another service must start first, open the signal watcher **before the first fork** and pass it to `serve_on_signals`. On Linux, new threads inherit the calling thread's signal mask. Opening it after the database owner started let SIGTERM terminate the entire process during the library test. See [Blood's signal contract](https://github.com/anomalyco/blood/blob/v0.0.25/std/sys/signals.blood).

```blood
let signals = std.sys.Signals.open([.Int, .Term])?
defer signals.close() ?? ()
// Start the owner and provide the site and observer here.
endpoint.serve_on_signals(4100, table(), endpoint.defaults(), signals)?
```

Keep resources needed by handlers alive until the server has returned and joined its workers. The application owns and closes the watcher.

## Custom listeners

Use `run(config, limits, signals)` or `run_unix(path, config, limits, signals)` for control of the HTTP server, including connection, timer, body and drain limits. Pass an `http.ServerConfig` and provide the exchange, worker handler, ticker, server-sent event hub and streaming pipe lane. The caller owns the signal watcher. A Unix socket belongs in an application-owned directory. The caller is responsible for the filesystem entry after shutdown.

```blood
provide { endpoint.SharedSite(table()), endpoint.Inline, endpoint.Worker,
          http.Ticker.None, http.SseHub.None, http.PipeLane.None } {
    let config = http.ServerConfig { port: 4100, max_conns: 512, drain_ms: 2500 }
    endpoint.run(move config, endpoint.defaults(), signals)?
}
```

The `Limits` argument controls workers, in-flight requests, the overload retry interval and maximum serialized worker reply bytes (`0` selects Blood's default). Its `drain_ms` field is the convenience default for `serve_bounded` and `serve_on_signals`. The lower-level runners honor `config.drain_ms`. For another transport, `worker_pool` exposes the same validated pool configuration and leaves its task lifetime to the caller.

### Match a buffered request in another transport

Give [`buffered_request`](routing.blood) the compiled Blood router and a
complete request. An `Early` response handles parser, policy and automatic
OPTIONS outcomes. Dispatch `Inline` immediately, including 404 and 405 so
the application can render them. Send `Worker` through bounded admission.
`Stream` needs an incremental response producer. A buffered adapter can
reject that outcome with 501. The selected request retains its original
bytes, route identity, parameters, query and HEAD method. An absolute-form
HTTP/1 target (for example `https://library.test/books/42?p=2`) matches
the path `/books/42`. Captures start at the path after the authority.
The original URL and query remain available in the request.

When reading headers first, use `prepare_request` and inspect the returned
value's `policy()` before reading a body. Calling `input(router)` transfers
the head for a declared pipe or spool. The receiver enforces the route's
body policy as bytes arrive. For an already complete request,
`buffered(router)` applies the limit and returns the dispatch choice.
Use the same router throughout. To continue reading directly into the
original receive buffer, consume the tentative match with `into_rx()`.
Parse the completed bytes and call `buffered_request` again. The
[HTTP/2 adapter](http2/inputs.blood) exercises both cases.

An adapter can [manage a group of worker pools](group.blood) under
one listener. Validate the aggregate limits with the active lane, then
call `with_group` with the pools, limits, an optional [client
registry](LINKS.md) and the listener callback. It starts the registry
before launching workers. When the callback returns or fails it stops
any watches, closes the pools and joins the workers. Keep one shared
handle per distinct pool until the join finishes. The caller owns the
listener and releases the handles.

## Observing requests

An `Observer` sees the standard method name, declared route pattern, static application stage, numeric ID, outcome, elapsed nanoseconds and logical request and response body lengths. The start callback runs once before middleware and the finish callback once after unwind. Set `enabled` to false to skip the metadata and clock reads. Implement `now_ns` using a monotonic clock to enable elapsed time. It defaults to zero.

Use `event.status` for the final response and `event.failure` for a
[reported failure](failure.blood) retained by the exchange. If middleware
calls `tx.reject` with a 403 and the final hook renders a 404 instead,
the event carries `.Some(.Rejected(403))` and status 404. A routing miss
is `.Routing(404)`. An action fallback can even redirect with
`.Fallback(303)`. Returning a 404 directly leaves the failure absent.
Resolving a subsequent success clears an earlier failure. No error text
or request data enters the failure field. JSON omits it when absent.
[The test recorder](../testkit/endpoint/) checks the same result.

The standard inline exchange also reports close reasons through `closed`, including overflow when a worker request is refused before dispatch. A close can have no matching start or finish, or precede a late worker reply. Applications using their own exchange can forward the callback through `Application.closed`. Transport callbacks run on the reactor. Keep them short.

The [HTTP/2 input budget](http2/#limit-pending-http2-request-bytes)
calls `Application.pending_refused` once when incoming bytes cannot fit.
The built-in applications forward the [decision](body_budget.blood)
to `Observer.pending_refused`. A replacement application can forward
the same callback. It runs before worker admission, without a route
label or request ID. A replacement observer can leave it unimplemented.

[Vitals](../vitals/README.md) wraps an observer to add request timings, route-level counters and a Prometheus exporter. See the [local dashboard](../../examples/monitor/README.md) for a working setup.

## Choosing an execution policy

The catalog dispatches book lookups to the pool by default. To compare handoff costs on a strictly in-memory route, start it with `BLOOD_INLINE_JSON=on BLOOD_TRACE=off build/catalog serve`. The two JSON routes and health check then run inline while HTML still uses the pool. This setting refuses any simulated latency or trace output. Inspect the policy with the same environment and `build/catalog inspect GET /api/books/7`. A change to a blocking store or middleware would require moving that route back to workers.

For a repeatable slow lookup, set `BLOOD_DELAY_MS=500 BLOOD_DELAY_ID=42`. Only book 42 waits. Its deadline defaults to 200 ms and can be set with `BLOOD_TIMEOUT_MS` from 1 to 10,000. Set `BLOOD_TRACE=lifecycle` to emit both dispatch and completion events. Normal tracing emits only completions. The [listener test](../../tests/listener.py) waits for dispatch, disconnects the slow client and requires an unrelated book to succeed before the first handler reaches its deadline.

## Observe admission on a custom worker lane

Use `endpoint.run_pool` with a caller-supplied pool and worker lane to
wrap admission before starting the HTTP listener. The caller owns the
pool handle. After binding, the listener starts the workers and closes
and joins them before returning. Supply the same pool to the lane and
to `run_pool`. See the [monitor](../../examples/monitor/main.blood)
for a complete listener with [refusal metrics](../vitals/README.md#distinguish-refused-work-from-failed-handlers)
and the [keyed listener](keyed/serve.blood) for shared queue limits.

Add [ReportRefusals](refusals.blood) outside the last gate to send
each failed offer to `Observer.refused`. It forwards the original
request and overload hint back to the transport. The observer sees
only the method, public route and slot counts with an optional retry
hint. It runs synchronously on the listener. See the
[bounded logger](logger/#worker-admission) for a consumer.
[Expiry](#refuse-work-that-waited-too-long) applies only to accepted work.

## Limit admitted body bytes

A worker slot can hold either a short form or a large file. To give the
listener a second limit, wrap its final worker lane with
[LimitBodies](body_budget.blood). It sums the payload lengths returned
by `req.body_bytes()` and rejects a request that would exceed the budget
with the configured 503 and `Retry-After`. A request with no body can
still use a free worker. The byte limit and the worker count are
independent. Leave the layer out to keep the ordinary admission path.

```blood
let budget = endpoint.BodyBudget.new(8 * 1024 * 1024)?
defer budget.release()
provide { http.WorkerLane.FromPool(pool), endpoint.LimitBodies(budget, limits),
    vitals.ObserveAdmission(meter) } {
    endpoint.run_application_pool(move config, pool, limits, signals)?
}
```

- Pass a positive limit and the same total worker limits used for the
  listener. A split or [keyed lane](keyed/) replaces `FromPool` in
  this example. A single budget outside the split covers both groups.
  Place an admission observer last so it sees refusals from both gates.
- Bytes stay charged through the waiting queue, handler and return
  queue, until the listener collects a result or detaches. An inner
  refusal returns the charge immediately. Detaching ends accounting
  even when a canceled handler still needs time to exit.
- To share capacity across listeners, give each its own layer and
  `budget.share()` handle. Release each handle after use. Only byte
  counts cross listeners. `budget.snapshot()` reports the ceiling,
  reserved payload bytes (including offers in progress) and refusals
  from this byte gate alone.
- The transport buffers a complete request before offering work. Keep
  per-route `max_body`, connection and stream limits in place. Headers,
  unused buffer capacity, inline handlers, spool files, response bytes
  and application allocations sit outside this budget. Use the route's
  413 response for a permanent per-request size limit.

See the [multiplex example](../../examples/multiplex/#compare-shared-and-reserved-capacity)
for a queue shared by HTTP/1.1 and HTTP/2.

## Limit work on a shared resource

When several routes hit the same account, record or operation, [per-key admission](keyed/) can keep that key from occupying every worker. Unlike fixed reservations, it uses one worker pool and lets the application classify each request. Other active keys can still exhaust the remaining capacity.

## Reserve capacity for a second workload

A single shared pool works well when every worker can handle any queued request. A burst of slow work can occupy the entire pool. [Reservations](reserve.blood) split both running workers and admission slots between two groups with independent queues. The combined budget stays unchanged. A group never borrows the other group's spare capacity, so an overloaded route can return 503 while workers in the other group sit idle.

```blood
provide { endpoint.ByRoute([3u32, 4u32]) } {
    endpoint.serve_reserved(4100, table(), endpoint.Limits {
        workers: 4, max_in_flight: 8,
    }, endpoint.Reservation { workers: 1, max_in_flight: 2 })?
}
```

Routes 3 and 4 share one worker and two total slots. Other worker routes share three workers and six slots. Both pools use the same handler, reactor, response limit, retry policy, observer and request ID sequence. Inline routes bypass classification. Each pool must keep at least one worker and one admission slot per worker. The runtime's worker limit applies to the total.

Replace `ByRoute` by implementing `Classifier.reserved`. It runs once on the reactor with the matched ID and a borrowed request. Keep it cheap and nonblocking. Use `serve_reserved_on_signals` with a watcher created before forking, as in [Common Shelf](../../examples/library/main.blood). For custom exchanges use `run_reserved`. Draining waits on both groups. Reservations do not isolate access to a shared downstream mutex, transaction owner or external service.

For a second limit inside the reserved group, use [per-key admission](keyed/#combine-a-reservation-with-a-key). A custom `http.WorkerLane` can obtain the same validated pair with `endpoint.reserved_pools`. Provide the lane over those two handles and call `endpoint.run_pools` to bind the server, run both pools and close and join them on shutdown. Supply `endpoint.CheckAge(limits)` with the caller's worker handler when using age limits. Release both handles on every return path, including bind failure.

Set `BLOOD_HTML_WORKERS=1 BLOOD_WORKERS=4 BLOOD_MAX_IN_FLIGHT=8 build/catalog serve` to try the example. The catalog reserves a proportional number of admission slots for the HTML page and fragment, rounded down. It rejects reserving every worker or combining reservations and inline JSON. `build/catalog config` reports the reserved counts under the same environment. The default reservation is zero.

[Structured logging](logger/README.md) can run under Vitals or on its own. A per-event policy chooses whether to record a request and at what level. The [bounded buffer](../telemetry/README.md) hands public metadata to an application-owned consumer so the listener never waits for log output space.

## Replace the queue

[Compact dispatch](dispatch/) is an optional second implementation of Blood's worker lane for one buffered HTTP reactor. It coalesces wakeups and shares the site's route and observer interfaces. The catalog exposes it through `build/catalog compact`. It has fewer transport options and mixed performance across worker counts. The general pool remains the default.

## Pass typed state from middleware to an action

The default site enters [steps](adapter.blood) in declaration order, runs the handler and unwinds the entered steps in reverse. If a route declares middleware and the site has no implementation for entering it, dispatch stops with a 500. A route without steps needs only a handler. The default `leave` callback does nothing.

A step can depend on the selected action or an earlier step. For example,
this site sets a conditional audit step on edits while always running the
remaining middleware.

```blood
    fn applies(step: str, route: routes.Route, _req: http.Request, _tx: endpoint.Exchange) -> bool {
        step != "audit" || route.handler == "books.edit"
    }
```

`Site.applies` defaults to true. It runs once immediately before each step
that the request reaches. False skips both callbacks and continues to the
next declaration. To **deny** a request, set the response in `enter` and
return false there. The denying step gets its own `leave`, then earlier
steps unwind in reverse order. An action that changes the response or stage
cannot change which steps leave. A route inspection lists all declared
steps because selection can depend on request data.

Choose `.Explicit` when the application owns the pipeline. In that mode the endpoint calls `handle` directly. The site must run its authorization and other steps. [The typed pipeline](assigns.blood) keeps that wiring local to the site. Use `pipeline_when` with a read-only guard before the three callbacks to select steps using the current `Context` and its typed assigns. See the [conditional and typed examples](assigns_tests.blood) and the [Flow contract](../flow/).

```blood
priv layer Books: endpoint.Site {
    fn middleware() -> endpoint.Middleware { .Explicit }

    fn handle(route: routes.Route, req: http.Request, mut tx: endpoint.Exchange) {
        endpoint.pipeline<Inputs>(route, req, mut tx, Inputs {}, before, action, after)
    }
}
```

Define `Inputs` in the application. The callbacks receive a mutable `endpoint.Context<Inputs>`. Its `assigns` holds this request's state and `tx` holds its trace stage, request ID and response. The first callback gets a step name and request. Return false after supplying an early reply. The action gets the matched route and request. The last callback gets the step name and request on the way out. Check `halted` there to distinguish an early reply from an action response. The step that halted also unwinds.

[The tests](assigns_tests.blood) show which hooks run on rejection. Request state lives for the duration of one call on one worker. Store shared state in a separately synchronized service. Keep middleware on inline routes short, including cleanup and response hooks.

### Routing errors and final responses

The exchange distinguishes an ordinary response from a known
[failure](failure.blood). The endpoint marks a routing failure with
`.Routing(status)` before calling the unmatched hook. Use
`tx.reject(http.Response.empty(403))` and return false from an
authorization step to mark a refusal. In an action,
`tx.resolve<OrderError>(move result, fallback)` accepts a typed
`Result<http.Response, OrderError>`. Supply the application's error
type and a function that maps an error to a public response. The error
branch records `.Fallback(status)`. A successful resolution clears a
previous failure.

The failure field retains the status at selection time. A middleware
step or template can change the outgoing response. The original error
value stays with the fallback, the ordinary observer still reports the
final status, and direct assignments to the response make no claim
about their origin. Use [the endpoint recorder](../testkit/endpoint/#assert-that-a-failure-produced-the-reply)
to check both the cause and the final HTTP response.

The optional `Site.unmatched` callback receives the request and a mutable exchange already carrying a 404 or 405. Supply a public error representation without calling the handler. If a replacement 405 omits `Allow`, the endpoint restores the router's list of supported methods. The observer sees the final status and body size, and the endpoint attaches the request ID. This callback runs outside route middleware, often on the reactor. Set required headers directly and avoid blocking. Transport-level errors and overload can occur before an exchange exists.

The optional `Site.before_send` hook runs once per dispatch, after the last middleware step leaves. It also runs after `unmatched` and on early responses. The endpoint then restores Allow on method errors if necessary, records the result and sets X-Request-Id. A wrapper can forward this hook to the underlying site. Keep the callback nonblocking even if all normal routes use workers.

The [error view](errorview/) wraps an ordinary site and negotiates HTML, JSON or text for routing failures and blank application errors. Existing application pages remain under the site's control. The base endpoint has no template or controller dependency.

## Worker timing

A transport can call `endpoint.dispatch_worker(request, received_ns)` with the monotonic timestamp from `http.RequestMeta.start_ns`. The built-in queues do this for worker requests. The default `Application.worker_reply` declines, so an application that implements only `reply` still handles the request once. Returning `.Some` replaces that fallback. A handler that has performed work should always return a response.

`SharedSite` measures worker delay when observation is enabled and both clocks agree. An observer that supplies `now_ns` should use the same monotonic clock as the transport. The sample is absent for inline requests, a zero start time or a clock reading earlier than the transport time. A present zero means less than one millisecond between those readings. The timestamp comes from a transport turn. On Blood's HTTP/1 server it can precede reading the buffered body. The HTTP/2 adapter stamps a complete request for submission. Compare values from the same transport. `Event.elapsed_ns` remains time in dispatch after the start notification.

## Wrap a site

A wrapper can select explicit middleware and call `endpoint.dispatch(route, req, mut tx)` to delegate to its inner site. This runs the inner site's selected pipeline once without rematching the request or repeating the observer and final hook. [Request tracing](tracing/) uses this to supply a temporary span context. [Endpoint tests](../testkit/endpoint/) can instead run only a declared prefix and inspect the result.
