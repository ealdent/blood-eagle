# Incremental HTTP/2 and negotiated HTTP/1.1 responses

Use a pull response when the application can produce a bounded piece at a time. Use server-sent events (SSE) for subscriptions. Both share a connection with ordinary inline and worker routes. Pausing a download leaves the worker pool free. A sender still shares the connection's flow-control window and the underlying socket with all the other streams.

## Wire an exchange

Provide the ordinary endpoint site, an HTTP exchange for the extra routes and an event hub for one listener. The example uses the independently replaceable [streams adapter](../../streams/README.md) to track cursors. A pull-only app can provide `http.SseHub.None` instead.

```blood
provide { std.sys.Host, std.tasks.PoolTasks, http.SseHub.Memory(http.SseHubConfig {
    max_pending_per_conn: 32,
}), MySite, endpoint.Silent, Reports, streams.Inline(streams.Limits { concurrent: 4 }) } {
    http2.serve_streams(4150, table(), http2.Options {}, endpoint.defaults())?
}
```

[Reports](../../../examples/multiplex/reports.blood) implements `streams.App`. It registers `/export/{count}` and `/events/{topic}` with `RouterBuilder.add_stream`. The exchange and the ordinary site register into one builder. Use distinct route IDs. The exchange runs only for stream routes. The GET declaration has no automatic HEAD fallback. Use an explicit route when the application needs HEAD.

For a caller-owned listener, use `serve_streams_using_on` with the same signal watcher, wire and `endpoint.Application` as [the buffered adapter](README.md). With TLS, select HTTP/2 or enable negotiation to accept HTTP/1.1 on that port. For WebSockets and long polling on that port, call `serve_channels_streams_using_on` with a negotiated TLS wire, the exchange and an event hub. Set `Options.negotiate` to true. The [example](../../../examples/multiplex/reports.blood) selects this combination with `BLOOD_STREAMS=on build/multiplex CERT_PEM KEY_PEM --channels`.

The [socket listener](../../channels/socket/multiplex.blood) owns the event wake handle from registration until the last connection closes. The [HTTP/2 handler](channels.blood) drains publications on that wake and resumes only the affected connections. Long-poll clients and WebSocket peers use the channel hub independently. Ordinary application handlers can publish to the event hub from either version of HTTP. All exchange callbacks run outside the codec state mutex.

## HTTP/1.1

For cleartext HTTP/1.1 with channels, pass the same exchange and event
hub to `serve_channels_streams_using_on` and supply `socket.Wire.Tcp`.
Keep `Options.negotiate` enabled to install the HTTP/1.1 chunk writer.
The TCP wire always selects HTTP/1.1. This listener never guesses the
protocol from incoming bytes. See the [TCP example](../../../examples/multiplex/plain.blood)
and [integration checks](../../../tests/chat/plain_http.py).

Both TLS listeners serve the same exchange routes over HTTP/1.1 and HTTP/2. Each HTTP/1.1 response has its own [chunk writer](chunks.blood). The listener owns transfer framing, dates and connection persistence. A stream uses chunked encoding. A buffered rejection has a length. HTTP/1.0 requests for a stream receive 505.

The listener pauses the producer during outstanding writes. At most one response on a connection can be active. The listener parks pipelined input until it sends the final chunk. Use another connection for requests during a subscription. A timeout or overflow after the head closes the affected connection without the final chunk so the client can detect truncation. During graceful drain, event subscriptions finish with a final chunk and finite exports can complete until the drain deadline.

The [HTTP/1.1 checks](../../../tests/http2/chunks.mjs) cover reuse, ordering, cross-protocol publication, disconnection, overflow, pull timeouts and shutdown on both listeners.

## One request

1. The router checks the policy and path at the request head. The listener buffers the body within the route and connection limits. Authorization in `Exchange.check_head` runs **after** buffering. For early authorization, add the [incremental input service](README.md#receive-uploads-alongside-other-streams) and choose an upload route.
2. The [adapter](sources.blood) issues a fresh connection ID for each exchange. It identifies one HTTP/2 stream, even when many streams on one socket subscribe to the same topic. The handler can return a buffered reply, a pull or SSE. The exchange can edit the final head with `on_send`. Upgrades, pipe responses and worker body plans for these routes are unsupported.
3. The [producer loop](pump.blood) visits active streams in rotating order. Each gets up to 16 KiB of DATA per turn, limited by connection credit, stream credit and the available output budget. A partial application chunk stays with its own stream. The adapter waits for a window update before asking a blocked producer for more. An empty `Wait` schedules a retry. `More` must contain data and `Done` may be empty. An abort or invalid chunk resets that stream.
4. Worker code can call [`streams.publish`](../../streams/events.blood) on the same hub. The hub signals the poller. The [event dispatcher](events.blood) resolves each subscription ID to the original peer and stream, then encodes the event into that stream's byte queue. A stalled feed or a queue overflow resets the affected stream. A hub admission refusal happens earlier and is reflected in the publisher's count.
5. The adapter removes the subscription and calls `Exchange.on_close` once when it finishes, sees a reset, encounters a terminal error or releases the connection. Completion here means the codec accepted the final bytes. The peer can still disconnect before receiving them. Shutdown ends live feeds and lets finite responses drain within the listener deadline.

## Limits

- `Options.chunk_bytes` caps a produced chunk at 64 KiB by default. `buffered_bytes` separately caps the combined staged application data for one peer. These checks happen after a callback produces bytes. Keep callbacks bounded and nonblocking. Use `streams.Limits` to cap total bytes per pull and concurrent cursors across the whole exchange.
- `response_bytes` still applies to ordinary replies and stream headers. It does not cap the total streamed body. The [network checks](../../../tests/http2/streams.mjs) verify a multi-megabyte response with a 4 KiB buffered response budget.
- `pull_timeout_ms` bounds the whole pull, including time waiting for credit. `pull_retry_ms` controls the retry delay for `Wait`. These default to 60 seconds and 10 ms. The exchange can set a tighter lifetime.
- Each SSE feed has its own heartbeat interval, byte cap and write timeout in `http.SseConfig`. Queue bytes include field names, line splitting and delimiters. The hub's pending frame count is a separate bound. Set a publication size limit in the application too.
- TLS buffers, the HTTP/2 codec, socket queues, application allocations and retained buffer capacity have separate costs. Network backpressure cannot fix a callback that blocks the listener. The exchange runs on the reactor. Use ordinary worker routes for blocking I/O.
