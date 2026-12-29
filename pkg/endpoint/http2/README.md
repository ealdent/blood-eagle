# HTTP/2

Serve concurrent streams on one connection with the same [endpoint](../README.md) application. The listener uses Blood's [HTTP/2 codec](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/http/h2) and the [nonblocking wire service](../../channels/socket/wire.blood). The basic listener uses a buffered request and response path. An optional negotiated listener adds WebSocket upgrades and long polling. The [multiplex application](../../../examples/multiplex/README.md) runs both cleartext and encrypted examples.

## Wiring

For a cleartext loopback listener, start a native task pool and provide your site and observer.

```blood
provide { std.sys.Host, std.tasks.PoolTasks, Demo, endpoint.Silent } {
    http2.serve(4150, table(), http2.Options {}, endpoint.defaults())?
}
```

The client must start with the HTTP/2 preface. HTTP/1.1 upgrade requests and CONNECT tunnels are unsupported. Use the [streaming listener](STREAMS.md) for incremental DATA frames and server-sent events. The dedicated HTTP/1 and socket listeners support streaming pipes and WebSocket upgrades. Request spooling is unavailable in this version of Blood.

Use `serve_using_on` to supply your own listener, signal watcher, `endpoint.Application` and `socket.Wire`. The caller retains both handles. Open the signal watcher before starting threads. A true secure flag tells the adapter to require the HTTPS scheme. The wire must perform the encryption. The [TLS example](../../../examples/multiplex/main.blood) uses `https.load(..., .Http2)` with `secure.Owner.new(move identity, true)` to require the negotiated application protocol `h2`. Use disposable credentials and local data with Blood's [experimental TLS implementation](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/tls/README.md).

## Serve both HTTP versions on one TLS port

Use `https.load(name, certificate, key, .Negotiate)`, create a `secure.Owner.negotiated(move identity)`, then provide `secure.Encrypted(owner)` to `serve_using_on` with the secure flag and `Options { negotiate: true }`. Close the owner after the listener stops. The [multiplex example](../../../examples/multiplex/main.blood) shows the complete setup.

TLS application-layer protocol negotiation (ALPN) chooses a codec for the life of each connection. The encrypted wire reports `Http2` for `h2` and `Http11` for HTTP/1.1 or a legacy client without ALPN. The listener refuses a wire that reports no selection in this mode. No HTTP/2 SETTINGS bytes reach an HTTP/1 client. The HTTP/2-only listener still requires `h2`. Cleartext stays HTTP/2 only.

Both versions share a compiled router, request IDs, middleware, worker queue, deadlines and total connection limit. [The HTTP/1 path](http1.blood) reuses the [socket decoder](../../channels/socket/framing.blood) for chunked bodies, trailers and Expect. Each connection admits one HTTP/1 request at a time, including the time to drain its reply. Pipelined bytes wait in order. A late result from an expired worker cannot satisfy a subsequent request. On shutdown HTTP/1 finishes an active request and closes. HTTP/2 sends GOAWAY.

For buffered routes the smaller of the listener and route body limits applies. A declared excess [gets 413 before 100 Continue](../../../bench/results/2159130/). Without a declared length, the listener checks each chunk size or DATA frame. An early refusal closes the HTTP/1 connection to discard unread input. On HTTP/2, other streams on that connection can finish normally. Use the [streaming listener](STREAMS.md) for incremental HTTP/2 and HTTP/1.1 responses and the socket adapter for upgrades. The [independent Node tests](../../../tests/http2/negotiation.mjs) check keep-alive, shared overload, pipelining and drain.

## Serve channels alongside both HTTP versions

[The combined adapter](channels.blood) gives the socket reactor ownership of acceptance, the TLS state, the poller and channel sessions. An HTTP/1.1 connection can upgrade to a WebSocket. An HTTP/2 connection can run independent long polls alongside regular requests. Both protocols serve the same application, use the same request ID sequence and share one worker pool. [The example](../../../examples/multiplex/main.blood) supplies an encrypted wire, an application, channel callbacks, a session guard and an optional attachment. Use `socket.Attachment.None` without an external source of events.

1. Call `serve_channels_using_on` with a negotiated TLS wire and `negotiate: true`. Use [`serve_channels_streams_using_on`](STREAMS.md) to add incremental downloads and event subscriptions on both protocols. The smaller connection and request body limits apply to both protocols. Endpoint limits control worker admission and drain. HTTP/2 options select the worker response deadline. The lower of the worker and `response_bytes` budgets limits ordinary inline and worker replies on either protocol. Both count the body sent plus serialized headers. HTTP/2 uses the HTTP/1 header serialization for this accounting, before compression. The smaller HTTP/1 request count, handshake, body and write deadlines apply where both configurations specify them. Socket options govern channel lifetimes.
2. A request for the configured long-poll path enters the socket hub directly. A waiting GET retains a session and one stream. It occupies no worker. Its poll deadline keeps the stream active even when another request refreshes a shorter connection idle timer. Stalled output and shutdown retain their own deadlines. A POST or a broadcast wakes the appropriate connection. The hub checks access before removing queued messages. Bytes already handed to the HTTP codec can still reach the client.
3. A reset or disconnect detaches the waiting GET and leaves its session available to resume until expiry. Every other in-flight worker result uses a ticket independent of the OS descriptor and stream number. The HTTP/1 channel listener closes a connection after a worker timeout. The buffered listener can reuse it.
4. HTTP/2 resets, writes, flow control and deadlines still run through the [same stream codec](io.blood). [The socket interface](../../channels/socket/multiplex.blood) returns late results to their originating codec. It retains exactly one poll owner and wake queue.

WebSocket uses HTTP/1.1 Upgrade. HTTP/2 extended CONNECT is unsupported. Long polling is available over both HTTP versions. The [wire and Chromium checks](../../../tests/http2/channels.mjs) cover resets, session migration across protocols, shared overload, the published Phoenix client and shutdown.

## Receive uploads alongside other streams

Bind [socket.Ingress](../../channels/socket/ingress.blood) and choose the incremental entry point. For temporary files, the [intake adapter](../../uploads/intake/) supplies the service and owns a fixed set of writers. All HTTP/2 listeners inspect HEADERS and DATA incrementally. Only the entry points below and their linked variants deliver blocks to a sink. The [complete example](../../../examples/intake/streams.blood) also installs a download producer.

| Listener | Wire | Additional service |
| --- | --- | --- |
| `serve_incoming_using_on` | Prior-knowledge TCP or HTTP/2-only TLS, `negotiate: false` | Application, Exchange, SseHub and Ingress |
| `serve_channels_incoming_using_on` | Negotiated TLS, `negotiate: true` | Same plus socket handler, guard and attachment |

Both listeners use [Blood's incremental decoder](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/h2/recv.blood). The negotiated listener also sends HTTP/1 uploads to the same service. The caller opens the signal watcher and listener, starts the sink's workers and joins them on exit. The [example](../../../examples/intake/main.blood) uses a socket handler that declines all upgrades.

1. The [input adapter](inputs.blood) matches the request head. Socket paths retain priority. For `.Spool` or `.Pipe` it passes the captures, declared length and policy to the consumer. Only the consumer can accept the request. A declared excess returns 413 before sending 100 Continue. The head has an empty body. Trailers can complete the stream and are validated by the codec. They are not passed back to the sink as request headers.
2. The codec returns connection credit independently of each stream's credit. An active writer gets one outstanding delivery. The listener releases that stream's credit after the consumer acknowledges the bytes. This allows a second stream to continue on the same connection while the first writer waits. The listener can still hold bytes within the initial stream window. Its per-connection input budget includes unread application blocks and buffered routes. Bytes already handed to the sink use the sink's own budget.
3. A compiled upload limit can exceed `body_bytes`. Without one, that option supplies the limit. Other routes retain the ordinary per-request cap. They still dispatch after the complete message and use their declared worker or inline policy.
4. On all HTTP/2 listeners `http2_body_ms` bounds the whole receive phase from the request head, including admission and waiting for a ready writer. Expiry returns 408. The last delivery starts `response_ms` and a late callback loses its reply with 504. An early refusal finishes its response before abandoning unread input. A reset or lost connection cancels active deliveries. Draining stops incomplete uploads. A running callback may still finish.

The [independent client](../../../tests/intake/streams.mjs) checks concurrent uploads, ordinary replies and a download on one HTTP/2 connection. It also checks admission shared with HTTP/1 on the same TLS port.

The [dispatcher](dispatch.blood) first asks Blood for a slice of a complete
DATA frame. Blood strips padding and accounts for the frame on both flow
control windows. The [input handler](inputs.blood) checks the entity byte
count against the stream, peer and any listener limits. A split frame follows the ordinary decoder
path and can transfer its buffer to an empty body. For a buffered request
the final block goes directly from either source into the request buffer.
The [parser](request.blood) uses the combined size for the synthesized
length, the body span and the route limit. Earlier bytes remain charged
until the input leaves the map. A streaming writer may wait for a later
turn, so it always receives owned storage. No request or writer keeps
a view into the network buffer across turns.

A [buffered upload](buffer.blood) keeps the parsed head bytes and drops
the separate decoded fields. With a positive Content-Length the handler
writes the canonical length once, then appends DATA after the head.
Storage grows on receipt. A large declaration alone cannot reserve that
much memory. When an unfinished stream grows to its declared size,
64 spare bytes cover a short trailer. Larger trailers use their actual
serialized size. With no length the adapter inserts the measured value
before the staged bytes at completion, in place when capacity allows.
Both paths parse the complete
request with Blood's HTTP parser and match the route again. Trailers
stay outside the entity. The [buffer tests](buffer_tests.blood) check
allocations, binary content, empty bodies and competing streams.

The input handler updates an open stream in its existing map slot.
It counts a block only after checking the stream's remaining allowance and
the total bytes held for the connection. Passing data to a sink frees
that buffer space while the stream's cumulative byte count stays intact.
[Input tests](input_tests.blood) interleave streams, including a deadline,
a refusal, an empty final frame and a stream that changes slots.

The decoder yields after 32 frame-processing calls per connection. When
a read contains a longer burst, the next turn resumes at the saved
offset. The adapter consumes the prefix once before the next socket read.
[Receive tests](turn_tests.blood) check sibling requests between groups
of DATA frames, absolute DATA offsets and a last frame split across reads.

In the [receiver comparison](../../../bench/results/5e99b0c/), a 48 KiB
request in three full frames allocated 154,000 heap bytes across its
lifetime, down from 220,108. The effect on socket traffic varied by
adapter and workload. Under 32 uploads on one cleartext connection the
listener used more CPU in seven of eight pairs.

For a body with no known length, the adapter keeps room for the length
field and final line break as it receives data. At exactly 64 KiB per
stream the [multi-window comparison](../../../bench/results/6175aac/)
measured 4,384,542 cumulative heap bytes for 32 streams, down from
6,476,244. The added space costs 40 bytes per growth when the field would
already have fit. The mixed cleartext workload still used more CPU in
eight of twelve pairs. All uploads in that workload declare their length.

With admitted bodies and a previous read of at least 4 KiB, the listener
offers the wire one larger read. `Options.batch_bytes` defaults to 32 KiB,
accepts up to 64 KiB and can be set to zero to disable batching. Buffered
bytes reduce the offer. The TCP wire accepts it. The TLS wire keeps its
ordinary reads. The decoder still yields after 32 frames. Buffered bodies
need no scan before the next deadline unless draining, handling a refusal
or servicing an upload writer.

An empty receive buffer larger than 16 KiB is released once no admitted
bodies remain. An incomplete frame keeps its bytes. This follow-up to the
measurement below trades another allocation on the next large transfer
for less memory held by idle connections. The [wire test](input_tests.blood)
checks the default 32 KiB offer, fallback and final capacity after drain.

The [five-build comparison](../../../bench/results/e820a23/) measured
2.161 → 1.888 µs of cleartext listener CPU per 1 KiB write at 32 streams
in the isolated repeat. Median health latency moved from 0.107 to
0.111 ms. Results for a single stream varied. On negotiated TLS with
one stream the median rate fell from 4,174 to 3,831 writes/s.

The codec batches stream window updates once available credit falls to
half the window or less. Bytes the writer has yet to acknowledge remain
charged. The [listener test](../../../tests/http2/listener.mjs) sends a
padded upload larger than one window, a sibling request and trailers.
The [intake test](../../../tests/intake/streams.mjs) stalls a writer while
another stream continues.

## Limit pending HTTP/2 request bytes

One connection can have many unfinished requests. The listener can
also have many of those connections. Set `Options.pending_body_bytes`
to cap their combined payload bytes. For example, with the defaults,
`http2.Options { pending_body_bytes: 8388608 }` allows at most 8 MiB
across HTTP/2 peers and at most 4 MiB on a single peer. The default
zero disables the extra limit. A positive value must accommodate
`body_bytes` so an otherwise valid buffered request can run alone.

- A buffered request with a declared length that exceeds current
  space gets 503 before 100 Continue. A declaration leaves capacity
  available to other streams. Every DATA frame, including the final
  block, must fit when received. The listener refuses only the stream
  that would exceed the budget, with 503 and a one-second `Retry-After`.
  A per-request or per-connection excess retains its 413 response.
- The [reactor](io.blood) processes one peer at a time. It subtracts
  the peer's previous bytes, checks each frame against the remaining
  allowance, then adds back the bytes still held at the end of the
  turn. A reset, deadline, handoff or closed connection returns space.
  Streams can spend it again on the same or another connection.
- Streaming uploads charge only data still queued for the sink.
  Buffered requests stop counting at dispatch. Use the separate
  [worker budget](../#limit-admitted-body-bytes) for completed bodies
  offered to a worker. On a negotiated listener the HTTP/1.1 input
  path retains its own limits.
- The count excludes headers, frame and socket buffers, unused storage
  capacity, bytes owned by a sink and response data. This is one
  listener's payload limit. Each listener has its own count.

A 503 at this limit calls `endpoint.Application.pending_refused`
once, before dropping the refused stream's bytes.
[Through Vitals](../../vitals/#diagnose-unfinished-uploads) you can
distinguish a length declaration from a DATA block that arrived
when space was short. A 413, a 408 or a worker refusal does not
trigger this hook.

See the [two-peer test](../../../tests/http2/pending.mjs) for cleartext,
TLS and a shared port with channels.

## Processing one buffered request

1. The codec checks the frame sequence and decodes compressed fields. The adapter matches the head to choose the body budget before accepting DATA. [Request conversion](request.blood) checks authority and scheme, combines Cookie fields, preserves trailers separately and uses the standard parser for request spans. The adapter accumulates bytes in a contiguous request buffer. A growing buffer or a missing length can require an additional copy.
2. The compiled router selects the same ID, parameters and body policy used by the HTTP/1.1 adapter. Discard requires an empty body. Buffer runs inline. Worker transfers the request to the bounded pool. Unsupported body plans return 501. An [over-limit request](../../../tests/http2/bodies.mjs) gets 413 as soon as the length or cumulative DATA exceeds the limit, even if the client has yet to send END_STREAM. A codec limit can reset a stream before application dispatch.
3. The [dispatcher](dispatch.blood) uses an independent ticket for each job. It looks up the original connection and stream before forwarding a completion. A reset removes the pending stream. A disconnected connection releases its slot. Neither can receive a late reply. Tickets for undelivered results count against the pool until collection.
4. [Reply conversion](response.blood) uses Blood's response serializer for header policy, excludes HTTP/1.1 connection fields, preserves repeated Set-Cookie lines and respects HEAD and bodyless statuses. Application status codes must be in the final response range. Unsupported or oversized replies become 500. The codec handles flow control and framing.
5. The reactor processes at most 32 decoder events per connection per turn and 32 accepts per listener event. The per-stream worker deadline returns 504. An exhausted worker budget returns 503 with Retry-After. Inline routes, including their middleware and observer, must stay cheap. They still run when the pool is full.

## Cancel a buffered read

Use [linked workers](../LINKS.md) when a handler can safely stop work
after a stream reset, a response timeout or a lost connection. The
[multiplex example](../../../examples/multiplex/linked.blood) provides
a site that can interrupt a simulated delay. The rest of the application
uses its ordinary handlers.

```sh
blood build multiplex.main --dev -o build/multiplex
node tests/http2/linked.mjs build/multiplex
BLOOD_LINKED=on build/multiplex
```

Give `serve_linked_using_on` the listener, signal watcher, secure flag,
options, worker limits, route declarations and one fresh `endpoint.Links`.
The site uses that same registry. Release it when the server returns.
For a custom body consumer or response stream, supply an exchange, event
hub and ingress with `serve_linked_incoming_on` and a shared
`endpoint.LinkedSite.new(move declarations)`. These links apply to
buffered worker routes. Uploads and response streams have their own
close callbacks.

For WebSockets and long polling on the same port,
`serve_channels_linked_using_on` takes the listener, signals, negotiated
options, socket options, worker limits, routes and registry. Use
`serve_channels_linked_incoming_on` with an ingress, exchange and hub for
streamed bodies or responses. Pass the shared linked site in place of
the route declarations. Both protocols charge the same pool. The socket
listener uses the connection token and the request number for each HTTP/1
job. HTTP/2 tickets come from a separate range. A channel join, event feed
or long poll is independent of these short-lived links.

The listener gives each job a unique ticket. Only its pending stream
can retire it. The site receives the corresponding client identity and
can watch for cancellation. An HTTP/2 reset releases just that stream's
waiters. A disconnected peer releases all its waiters. A response
timeout sends 504 and retires the same identity. A cooperative handler
can wake early, but the pool keeps charging the job until completion.
The default policy tracks GET and HEAD. It preserves queued writes and
cannot undo effects. A negotiated HTTP/1.1 read can observe a half-close
as departure. Pipelined bytes may delay that observation.

## Choose which workers can run a request

Use a separate budget for a class of slow routes with
[`endpoint.Split`](../reserve.blood). To limit one resource across paths,
use a [keyed lane](../keyed/) instead or add it to the reservation.
The HTTP adapters share the same `http.WorkerLane` across versions.
Opening a new HTTP/2 stream or changing the negotiated protocol does
not create a second budget. Inline handlers, pull producers and socket
work still have their own limits.

| Listener | Ordinary workers | Client tracking |
| --- | --- | --- |
| HTTP/2 with optional HTTP/1.1 | `serve_pools_on` | `serve_linked_pools_on` |
| Both versions with WebSocket and long polling | `serve_channels_pools_on` | `serve_channels_linked_pools_on` |

1. Start from aggregate `endpoint.Limits`. With channels, call
   `http2.channel_limits(options, limits)` before building pools so every
   worker shares the smaller response limit with the socket reactor.
2. Build one pool with `endpoint.worker_pool` or a pair with
   `endpoint.reserved_pools`. Use these same handles to provide the lane.
   For keyed admission validate the policy against its share of the
   budget. Callbacks run on the listener and must return quickly.
3. Pass the aggregate limits and a linear vector containing one
   `pool.share()` per distinct pool. The listener consumes the vector on
   every exit. Once started, it stops client tracking, closes all pools
   and joins the tasks before returning. Release your original handles.
   Each pool belongs to just one running listener. Blood's pool handles
   do not expose their configured sizes or identity, so the caller must
   supply the corresponding limits and distinct handles.
4. For client tracking, pass one linked site and a fresh registry.
   Register the same registry in any handlers that wait on a client.
   A job is tracked before the lane can hand it to a worker, including
   time spent waiting behind another request for its key. Provide
   `keyed.Watching(links)` after the application partition to release a
   cancelled waiter before the key becomes free. The wake matters here.
   A reset can be the only event while both workers are busy.

[See the complete setup](../../../examples/multiplex/admission.blood)
and [exercise simultaneous HTTP clients](../../../tests/http2/lanes.mjs).
In that setup the delay is a convenient reproducible key. A real
application could use a matched project ID.

## Bounds and lifetime

| Option | Default | Scope |
| --- | ---: | --- |
| negotiate | false | Allow both protocols on an encrypted wire that reports the selection |
| http1_requests | 1,000 | Maximum requests per negotiated HTTP/1 connection |
| http1_body_ms | 15,000 | HTTP/1 body deadline after a complete head |
| http2_body_ms | 15,000 | Per-stream deadline from a complete HTTP/2 head through the end of input |
| connections | 256 | Live peers, including handshakes |
| streams | 64 | Peer stream limit advertised to a client |
| body_bytes | 1 MiB | Per-request buffered body |
| pending_body_bytes | 0 | Optional listener total for HTTP/2 input payloads across peers |
| response_bytes | 1 MiB | Response including serialized header budget, also capped by the worker limit |
| buffered_bytes | 4 MiB | Separate per-peer budgets for inbound bodies, pending outbound bodies and staged output |
| handshake_ms | 5,000 | Initial handshake or first cleartext input |
| idle_ms | 30,000 | Inactivity while no worker response, long poll, pull or event feed is active |
| response_ms | 10,000 | Queue and execution time before the listener gives up on a worker response |
| write_ms | 15,000 | Stalled wire output |
| chunk_bytes | 64 KiB | Maximum single pull result |
| pull_timeout_ms | 60,000 | Total lifetime of one pull |
| pull_retry_ms | 10 | Retry interval when a producer returns Wait |

These budgets do not add up to a hard process memory ceiling. Decoded headers, growth of the receive buffer, admitted application work, TLS and codec state also consume memory. The idle timer is refreshed by progress on the connection. Each HTTP/2 stream has an absolute input deadline. Traffic on another stream cannot extend it.

The application observer sees dispatch and completion, worker admission overflow and resets of pending jobs. A handler's status and elapsed time reflect the application work even if its stream expired. The listener does not report a successful write for each stream.

SIGINT and SIGTERM stop admission, send GOAWAY and drain existing streams up to the endpoint drain limit. A second signal ends network drain. The owner closes and joins the worker pool before returning. Disconnects and deadlines discard the result of a running handler. Put time limits on downstream calls to bound shutdown time.

For another HTTP/2 transport, `http2.encode(move response, head_only, date, max_bytes)` consumes a buffered Blood response and returns a message with a status field, filtered headers and an owned body. Supply the server's HTTP date bytes. The budget counts the serialized HTTP/1 header block plus transmitted body bytes before HTTP/2 framing. An invalid status or over-budget response becomes an empty 500. The transport owns stream framing, cancellation and flow control. See the [encoder benchmark](../../../bench/layers/http2_response.blood).
