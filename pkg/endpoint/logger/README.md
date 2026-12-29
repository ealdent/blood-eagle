# Structured endpoint logs

The [observer](observe.blood) converts application dispatch events into [bounded records](../../telemetry/README.md). Use `logger.Policy.Normal` for one completion per dispatched request, warning level for 4xx and error level for 5xx. Transport overflow, write timeouts and I/O errors are separate warnings. An admission refusal can produce a transport event without a completion or request ID.

```blood
provide { logger.Policy.Normal, logger.Observe(queue), vitals.Observe(meter) } {
    endpoint.serve_on_signals(port, table(), limits, signals)?
}
```

The [dashboard](../../../examples/monitor/main.blood) starts the writer in the same scope as the listener. Open the signal watcher before starting any tasks. Omit the Vitals wrapper when counters are unnecessary. A replacement policy can emit starts, omit health checks or sample by ID. See [the policy tests](observe_tests.blood).

`endpoint.start` carries the standard method, declared route pattern and request ID. `endpoint.stop` adds a static application stage, status, logical body sizes and elapsed nanoseconds inside dispatch. When `worker_timed` is true, `worker_delay_ms` is [pre-dispatch time](../README.md#worker-timing) in whole milliseconds. Ignore the numeric placeholder when the flag is false. A handler can finish after its caller has gone away. No request headers, query string, route parameter values or bodies are sent. `endpoint.close` carries the reason in the stage field. The listener's own parser and admission decisions precede application dispatch.

When the exchange retains an [explicit failure](../#observing-requests),
`endpoint.stop` also includes `failure_source` (`routing`, `rejected` or
`fallback`) and `failure_status`. A fallback may select a 404 that a later
hook changes to 410. That produces `failure_source=fallback`,
`failure_status=404` and `status=410`. The default level still follows the
final status. `Policy.finish` can use `event.failure` to override it.
Direct responses, even 4xx and 5xx, omit both fields unless the application
records a failure.

With a [worker delay limit](../#refuse-work-that-waited-too-long), an
admitted request can expire before dispatch. The built-in application
worker reports `endpoint.expired` at warning level by default. The log
contains the declared method and route, status 503, `worker_delay_ms`,
`limit_ms` and `retry_after_secs`. There is no start, completion,
request ID or handler duration. Override `Policy.expired` to change
the level or suppress this record. The caller can be a worker or the
[listener promoting a waiting request](../keyed/).

## Worker admission

To log an offer that fails before it reaches a worker, put
`endpoint.ReportRefusals` outside the final admission gate. This is
optional. For a simple pool with both [Vitals](../../vitals/) and logs,
use the following layers inside the observer scope shown above.

```blood
provide { http.WorkerLane.FromPool(pool), vitals.ObserveAdmission(meter),
    endpoint.ReportRefusals } {
    endpoint.run_application_pool(move config, pool, limits, signals)?
}
```

A failed offer produces one warning named `endpoint.refused`. It carries
the public method and route, status 503, `in_flight`, `max_in_flight`
and, if supplied, `retry_after_secs`. The counts belong to the gate that
declined the work. A per-key or byte limit can reject work while slots
remain free. No request ID, handler stage, body size or timing exists in
this record. A subsequent `endpoint.close` describes the connection.

Override `Policy.refused` to change the level or suppress the warning.
The callback runs on the listener. Vitals counts the refusal in
`ObserveAdmission` even when the log is suppressed or full.
The log excludes transport decisions made before a worker offer,
including a full HTTP/2 pending-body budget.

Both inline and worker routes call the policy synchronously. Keep it cheap. Only the consumer calls the configured log sink. A full buffer drops a log event without changing the HTTP response. Monitor loss via `queue.stats()` and separately check any sink error counters.
