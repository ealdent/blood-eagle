# Vitals request activity

Run a local two-worker server and see the difference between completed application responses and transport overflow. The dashboard is server-rendered and works with scripting disabled.

```sh
mkdir -p build
blood build monitor.main --dev -o build/monitor
build/monitor
```

Open [the dashboard](http://127.0.0.1:4120/) and run a timed request. Refresh to collect a new sample. Inspect [the snapshot](http://127.0.0.1:4120/metrics.json) or [the Prometheus export](http://127.0.0.1:4120/metrics). `BLOOD_PORT` selects a different port. These routes disclose patterns and operational data without requiring credentials. Keep the example on loopback.

Run `BLOOD_FAILURES=on build/monitor` to include
[failure causes](../../pkg/vitals/#separate-failure-causes-from-response-codes).
Visit `/missing` and `/wait/invalid`, then refresh the dashboard. Both
responses count as client errors. Only the first reports a routing
failure. The wait handler returns its own 400. The option defaults to
`off` and works independently of logging and spans.

The [page](../../pkg/vitals/view/page.blood) combines the [dashboard frame](../../pkg/views/dashboard.blood)
with the Voyage scene and a Wayfinder map before the first request completes.
It follows the browser's light or dark preference. The [error renderer](../../pkg/endpoint/errorview/)
uses an illustrated page for HTML requests such as `/wait/0`. Overflow responses
come directly from the transport and keep their small body and retry hint.

[Worker refusal counts](../../pkg/vitals/README.md#distinguish-refused-work-from-failed-handlers)
track admission separately. After a refusal, refresh the page to see the
affected route and the budget at the time the listener declined the work.
The same refusal may also close a connection with an overflow reason.

The default server admits two pooled requests. Run `GET /wait/500` from two clients and a third pooled request receives 503. `GET /health` still runs inline. A wait between 1 and 500 milliseconds redirects to the dashboard on success. A different value returns 400.

The **Active / peak** column includes the route serving the dashboard.
It shows concurrent dispatches now and the largest simultaneous count
since the process started. For example, during a request to `/wait/500`,
a second worker can show `GET /wait/{ms}` with one active handler and no
completed calls yet. Set `BLOOD_ROUTE_ACTIVITY=off` to keep aggregate
activity only and skip the extra route lookup on dispatch.

Set `BLOOD_OCCUPANCY=on` and `BLOOD_MAX_IN_FLIGHT=4` to see
[worker requests in flight](../../pkg/vitals/#see-how-many-worker-requests-are-outstanding).
Start two requests to `/wait/500` and request `/metrics.json` on a third
connection while they run. The worker peak reaches three even though
only two handlers can run on workers at once. `/health` stays inline.
Run `python3 tests/monitor/occupancy.py build/monitor` to check both a
normal completion and a queued expiry.

Set `BLOOD_MAX_WORKER_DELAY_MS=150` with four admission slots to see
a queued request expire. While two 500 ms waits are running, request
`/metrics` on another connection. It returns 503 when a worker takes
the request. Refresh the dashboard after the waits finish. **Expired**
counts that request, **Refused** stays at zero and the two waits count as
completed handlers. The delay limit defaults to zero (off) and accepts
values up to 60,000 ms.

Run `BLOOD_MAX_IN_FLIGHT=4 build/monitor` to let up to two more requests wait for the two workers. The accepted range is 2 through 32. Send two 500 ms waits, then request the dashboard and refresh it. The first dashboard request can show a high maximum worker delay even if rendering took only microseconds. The dash on the health row means the handler ran inline.

```sh
python3 tests/monitor/listener.py build/monitor
npm --prefix examples/client ci
CHROMIUM_PATH=/usr/bin/chromium python3 tests/monitor/browser.py build/monitor
```

See [Vitals](../../pkg/vitals/README.md) for the measurement boundaries. The browser harness also runs the listener checks.

## Structured logs

Run `BLOOD_LOG=on build/monitor` to send a JSON line per completed request to standard error. The [log observer](../../pkg/endpoint/logger/README.md) shares the application event with Vitals. One task reads the [32-entry queue](../../pkg/telemetry/README.md). The queue drops new events if output falls behind. Shutdown prints admission, drop and drain totals to standard output after the consumer joins. A sink error gives the process a nonzero status.

With logging enabled, two busy workers and two slots, a third
`/wait/80` produces an `endpoint.refused` warning with route
`/wait/{ms}` and the admission counts. An accepted request that
waits too long produces `endpoint.expired` instead. Both responses
have status 503 and neither gets a request ID. The
[observer](../../pkg/endpoint/logger/#worker-admission) records
only offers that reach the worker lane.

On Linux, `BLOOD_THREADS=1 python3 tests/monitor/logging_test.py build/monitor` deliberately stops reading the log pipe, checks that requests still complete, then drains it and verifies privacy and the final counters. The test relies on Linux pipe sizing.

## Trace a request

The default `BLOOD_SPANS=off` leaves tracing out of the endpoint. Run `BLOOD_SPANS=local build/monitor` for a fresh trace per dispatch. Use `BLOOD_SPANS=upstream` only with a trusted upstream that sets the W3C `traceparent` header. The [wrapper](../../pkg/endpoint/tracing/) accepts a single valid parent and otherwise starts fresh.

The monitor keeps the newest 256 records in memory. A span produces a begin record and an end record. They can be interleaved, and an eviction can leave only one of the pair. Match by trace ID and span ID. On graceful shutdown the process writes the retained records as JSON lines to standard output, followed by `span_records_dropped`. With `BLOOD_LOG=on`, the queue summary comes first and completed request logs still go to standard error. No span data survives a crash.

Run `BLOOD_THREADS=1 python3 tests/monitor/spans.py build/monitor` to check worker, inline and missing routes with both types of instrumentation.
