# Request spans

Use `tracing.Trace` to correlate an endpoint dispatch with application work and downstream HTTP calls. The layer wraps `endpoint.Site`. Without it, the endpoint creates no spans. The provider of `std.Log` controls which spans are recorded.

```blood
let ring = log.Ring.Buffer.new(256)
defer ring.close()
provide { std.Log.Null, log.Ring(ring), MySite, tracing.Trace(.Fresh), endpoint.Silent } {
    endpoint.serve_bounded(port, declarations, limits)?
}
```

Here `MySite` supplies the application. Use a bounded sink that does no external I/O on the request path. Inline routes and routing errors can run on the listener. [The monitor example](../../../examples/monitor/) shows how to drain the ring after shutdown.

## Choose a parent

* `.Fresh` ignores a remote parent. Use this on a public listener.
* `.Continue` accepts a single valid W3C `traceparent` from a trusted upstream. The [Blood HTTP parser](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/http) rejects malformed or duplicate parents. The request still runs and can start a new trace.
* Nested wrappers prefer an active local context. `tracing.remote(req)` exposes the HTTP parser's incoming context for applications with a different trust policy. The header proves nothing about identity or authorization.

While the route runs, `tx.trace` is the optional parent for calls such as `std.Log.span_at(.Info, "books", tx.trace, "lookup")`. End child spans before returning. `tracing.traceparent(tx)` produces the current span's canonical outgoing header value when available. Pass it only to destinations you trust. The layer never echoes the incoming header or sends anything downstream.

## Interpret the records

The span at target `eagle.endpoint`, message `endpoint.dispatch`, includes the declared route pattern, method and request ID on entry, then the status and buffered response size on exit. A 5xx sets the span error flag. A routing error uses `unmatched`. No raw path, query, request headers, body or application state is recorded.

When dispatch identifies a failure, the end record also includes `failure_source`
(`routing`, `rejected` or `fallback`) and `failure_status` (the original status).
For example, a fallback that selects 409 followed by middleware that returns
200 reports both numbers. A direct 409 response omits both failure fields.
The span error flag still follows the status at span exit. No typed error
payload enters the record.

A matched span covers the inner site's enter, action and leave callbacks, including early returns. For an explicit pipeline the inner site controls the work. A miss covers its routing error callback. The wrapper restores the previous context before the endpoint calls `before_send`. A final response hook can still change the status or body. Use the [endpoint observer](../logger/) for that final application response. Transport admission, worker wait and socket delivery lie outside this span.

Run `blood test pkg/endpoint/tracing` for nested work, explicit middleware, rejected requests, duplicate parents and a silent sink. The [wire test](../../../tests/monitor/spans.py) checks propagation, simultaneous event logs and ring overflow.
