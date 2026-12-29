# Bounded event delivery

Pass public application events to [Blood's structured log service](https://github.com/anomalyco/blood/blob/v0.0.25/std/log.blood) without waiting for a writer on each request. This package has no implementation dependencies and requests no capabilities. The application selects a sink. The [endpoint observer](../endpoint/logger/) and [dashboard](../../examples/monitor/) show how to connect it to request dispatch.

The optional [socket observer](../channels/diagnostics/logger/) can use the same buffer. A record defaults to HTTP fields. Its `context` also supports a socket observation, an observation loss count or a drain report. The consumer selects the matching fields before formatting. Socket, loss and drain events carry just the event, level, stage and context. Setting HTTP fields on them returns `Invalid`. A worker expiry carries a method, declared pattern, status 503, measured delay and a `Context.Expired` with the limit and retry interval. Its slot omits fields that cannot exist before dispatch. Supplying a request ID or parameters on that path returns `Invalid`. Each slot holds an inline record, a timed record, an expiry, a refusal or a signal. The [reservation benchmark](../../bench/layers/telemetry.blood) checks the cost of the default 256 entries.

A worker queue refusal carries the method, declared pattern, status 503
and a `Context.Refused` with the gate's current and maximum slot counts.
The retry delay is optional. The writer omits `retry_after_secs` when
the gate gives no hint and preserves a zero. The buffer rejects a
request ID, stage, timing, payload sizes or parameters on this path.

An HTTP record can carry a typed `failure` with its source and
original status. The [endpoint logger](../endpoint/logger/) translates
an explicit routing error, rejection or fallback into this value.
Only those records add `failure_source` and `failure_status` to the log.
Keep `status` for the final response. The buffer refuses failure fields
on non-HTTP signals, refusals and pre-dispatch expiry records.

## Ownership

Create one `telemetry.Buffer.new(capacity)?` with room for 1 to 65,536 records. Keep it alive for all producers and the consumer. Use one consumer for ordered output.

```blood
let events = telemetry.Buffer.new(256)?
defer events.release()
scope {
    let writer = fork { events.run() }
    defer {
        events.close()
        std.tasks.Task.join_ok<()>(move writer)
    }
    let admission = events.record(telemetry.Record {
        event: "catalog.lookup", id: 42, stage: "find_book", status: 200,
    })
    // Inspect admission or let the aggregate counters account for it.
    let _ = admission
}
```

`record` accepts a record or returns Full, Closed or Invalid. A full queue drops the incoming record. The selected capacity covers waiting records. The consumer may also hold one active record. The buffer never grows to fit a burst. Use `stats()` for a concurrent sample. The individual counters are atomic. Only after producers finish, the buffer closes and the writer joins can the final totals be compared exactly.

`run()` sends accepted entries to `std.Log` with target `eagle`. Choose a [Blood log layer](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/log) or a custom provider. `std.Log.Null` discards records. The log sink assigns timestamps when it processes each event. `drained` counts events handed off to the sink, which can have its own filtering or write errors. A stalled sink can delay shutdown. Use a bounded sink or a separate task calling `take()` for custom delivery. Queue contents do not survive process loss.

## What to record

Use public, static labels. An event name must be nonempty and at most 128 bytes. Method, pattern and stage are limited to 32, 1,024 and 128 bytes. Never copy raw request targets, credentials, user identities or client-supplied labels into them.

Records carry no parameters by default. For opt-in structured values, pass a decoded object to [parameters](parameters.blood). The returned type stores only the filtered JSON text. With `KeepOnly(["id", "order"])`, every other key's **value** becomes `[FILTERED]` even inside arrays and nested objects. With `DropMatching(["email"])`, any key containing the specified ASCII case-insensitive substring loses its value. Both rules also filter common credential fields such as password, authorization, cookie and token. Filtering leaves field names visible. Avoid dynamic or private keys and use an explicit allowlist for data you control.

The traversal accepts at most 256 values including the root, a depth of 16 below it, 128-byte keys and 4,096 encoded bytes. Filtered subtrees need no traversal. The parameter object is separate from request decoding and its limits. An error should omit parameters from the log. Never use the original input as a fallback.

Parameter filtering follows [Phoenix.Logger](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/logger.ex) with two deliberate differences. An allowed parent does not implicitly allow all children. Default endpoint events contain declared route patterns so that path values are excluded too.

The structured sink emits a numeric `worker_delay_ms` alongside `worker_timed`. Only events with a supplied delay set the flag. Absent delays and a measured zero have distinct meanings. See [endpoint worker timing](../endpoint/README.md#worker-timing).
