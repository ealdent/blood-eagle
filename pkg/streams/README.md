# Streams

`streams` builds on Blood's HTTP exchange. Application code supplies chunk production, event topics and optional replay. The exchange owns framing and socket backpressure. See [the streaming example](../../examples/streaming) for a complete server sharing a port with bounded file workers.

## Chunked responses

Implement `streams.App`. Register an inline route with `b.add_stream(.Get, "/report.csv", 1)?` and return `streams.stream("text/csv", key)` from `handle`. The key is an application-chosen integer. The adapter keeps a separate cursor for every connection, even if two clients request the same key.

```blood
fn chunk(_meta: http.RequestMeta, cursor: streams.Cursor, mut out: std.bytes.Bytes) -> http.PullStep {
    out.push_str("row ${cursor.chunks}\n")
    if cursor.chunks == 9 { .Done } else { .More }
}
```

Provide your app and `streams.Inline(streams.Limits {})` to [endpoint.run](../endpoint/README.md). Register blocking requests with `.Worker {}` and supply a separate `http.WorkerHandler`. Return pull responses from the inline app. The next call receives updated byte and chunk counts. `.Done` may carry the final bytes. `.Wait` pauses until another reactor turn, so arrange a ticker or server wake. `.Abort` closes without a success terminator. `closed` receives the last cursor on completion, overflow or disconnect, including admission failure before the first chunk.

The defaults allow 64 concurrent pull responses, 64 KiB per chunk, 256 MiB total per response and one minute from request start. Admission overflow returns 503. A zero-length `.More`, late chunk or oversized chunk aborts an already-started response. Limits are checked around the callback. A callback that blocks or allocates excessive data can still stall the reactor. Keep it short, check `cursor.remaining`, and use the endpoint's write timeout for stalled peers.

## Server-sent events

Provide `http.SseHub.Memory(config)` around the endpoint and every publisher. Subscribe from the inline GET handler after authorization. Handle HEAD separately without subscribing. The SSE hub shares delivery with workers and releases subscriptions on disconnect.

```blood
let ready = http.SseFrame { event: "ready", id: "1", data: "{}" }
return streams.events(meta, "public:updates", [ready])
```

`streams.publish(topic, frame)?` returns the number of accepting connections. `streams.push(conn, frame)?` targets one. Both validate event and ID lines, and payloads may contain multiple lines. The default logical frame limit is 16 KiB. The live output queue allows 256 KiB per connection with a 15-second write timeout and a 15-second heartbeat. Set `http.SseHubConfig.max_pending_per_conn` separately to bound the number of queued logical frames. The queue can reject a frame for one subscriber while delivering it to others.

Use one `History.new(capacity)` per topic when replay is needed. Save `history.record(event, data)?`, then publish the returned frame outside any lock. Pass the request's `Last-Event-ID` to `history.after(last_id)` and use the resulting frames as the initial batch. A missing or stale cursor requires a fresh application snapshot. Keep history under the application's ownership, serialize snapshot and subscription decisions appropriately, and keep replay batches within the hub limits.

Run `blood test pkg/streams` for cursor accounting, admission, deadlines, replay and queue isolation.

## Stream a file

Use [filestream](files/) for a regular file that should outlive the HTTP worker that authorized and opened it. A separate set of reader tasks supplies chunks as the connection makes progress. The same listener can use this adapter and the ordinary inline callbacks on different routes. Keep [buffered responses](../controller/README.md#send-a-download) for smaller files that benefit from connection reuse.
