# socket

A loopback server for [channels](..) with WebSocket and long-poll transports. Serve `channels.SocketHandler` and ordinary HTTP routes on the same port. The transport stays in Blood using the [Blood HTTP package](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/http), nonblocking descriptors and a readiness loop.

```blood
provide { std.sys.Host, std.tasks.PoolTasks } {
    provide { Pages, Rooms } {
        socket.serve_bounded(4130, socket.Options {}, http.WorkerConfig {})?
    }
}
```

The [chat example](../../../examples/chat) implements both layers. When the caller owns the listener and signal watcher, use `serve_bounded_on`. The server releases all accepted connections on exit.

## Ordinary HTTP work

To match ordinary requests before admission, the optional
[channelhttp adapter](../../endpoint/channelhttp/) connects this socket
owner to a linked endpoint. It runs inline routes on the owner and signals
disconnected HTTP readers. Use the following interface to send all ordinary
requests through the same bounded pool.

Implement the shareable [Requests](workers.blood) service. Register routes once in `routes`. The listener hands ordinary HTTP requests to a bounded Blood worker pool. A worker matches the request against the compiled router and calls `reply`. Each completion wakes the loop with the original connection token. A dropped connection or timeout cannot redirect a late answer to a later client.

To include queue time in a response measurement, implement
`worker_reply(req, received_ns)`. The worker calls it after matching
the route. Return `.Some(response)` to answer, or `.None` to continue
to `reply`. The timestamp comes from `http.RequestMeta.start_ns`.
The HTTP/1 listener samples its monotonic clock at worker submission,
with millisecond precision expressed in nanoseconds. This excludes the
time spent reading the incoming body.

Choose worker count, admission limit and maximum serialized response size in `http.WorkerConfig`. Zero workers selects Blood's runtime default, capped by available carriers. Admission counts queued, running and completed requests awaiting collection. Saturation yields 503 with the configured Retry-After policy. WebSocket and long-poll events bypass this HTTP admission budget. Keep channel callbacks short because they run on the owner thread.

The [buffered response writer](responses.blood) checks the status, header sizes and body before encoding. It checks the final number of serialized bytes and preserves any preceding `100 Continue` bytes if the response exceeds its budget. The bounded listener returns 500 and closes that HTTP/1 connection. HEAD omits the payload and retains the representation length. The [combined adapter](../../endpoint/http2/README.md) applies the same budget to its inline HTTP/1 replies.

`Options.response_ms` bounds how long a connection waits for an HTTP reply. A timeout returns 504 and the server discards any later result. A running handler still consumes admission capacity and must bound its own I/O. Shutdown joins executing workers, which can outlive the socket drain deadline.

For an existing non-shareable `http.App`, use `serve` or `serve_on`. These inline variants run ordinary route handlers on the event loop and suit handlers that return promptly.

## Paths and lifecycle

* `/socket/websocket?vsn=2.0.0` accepts HTTP/1.1 upgrades, preserves an initial pipelined frame, validates client masking and fragment order, handles ping, pong and close, and bounds the total size across fragments. By default the server selects only the `phoenix` subprotocol when offered.
* `/socket/longpoll?vsn=2.0.0` supports GET, POST and OPTIONS. An initial GET issues a random, local, expiring session token. A single waiting GET per token receives JSON strings and base64-wrapped binary packets. POST accepts a single frame or, by default, up to 100 newline-separated frames with `application/x-ndjson`. A malformed batch fails validation before any of its events run. The protocol returns logical statuses in a JSON envelope. See the [Phoenix long-poll client](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/longpoll.js). Treat the token as a bearer credential and exclude it from logs.
* Other paths use the provided ordinary HTTP router. The listener accepts HTTP/1.1 keep-alive, ordered pipelines, chunked request bodies, 100 Continue and explicit close. After an ordinary response the same connection can enter long polling or upgrade to a WebSocket.
* A custom multiplex adapter can use `watches` and `abandoned` to signal a buffered HTTP/1 worker on departure or timeout. The pair of connection token and request number identifies the job. By default a write-side half-close permits the worker to finish its response. A watched job treats it as departure. See the [shared HTTP/2 listener](../../endpoint/http2/#cancel-a-buffered-read).
* Closing a socket or expiring a poll session disconnects every associated channel join. A lagging receiver is disconnected on queue overflow. SIGINT or SIGTERM stops accepting, closes sessions, sends WebSocket 1001 and gives pending writes up to `drain_ms` before closing descriptors.

A new long-poll session and an expired one both return logical status
410. Only a newly admitted session carries a token. Each pending GET is
bound to the exact local peer and waiting connection. Once the session
ends, that GET returns a blank token and no messages, even if another
session has since occupied the same transport.

With the default settings, route resumption requests back to the issuing
process. To accept them on another listener, use the
[private peer exchange](../cluster/#long-polling-across-listeners).
The owner still makes all authorization and mailbox decisions. Enabling
`socket.Options.poll_relay` requires an attachment that implements
[`exchange`](attachment.blood). Wrappers must delegate it to their inner
attachment. The listener fails startup if the transport cannot bind.

## Expiring unread poll sessions

By default a successful long-poll POST or accepted GET renews the
session for `idle_ms` (60 seconds). Socket heartbeats arrive in POSTs.
A client can keep sending even when it no longer consumes replies.

To require regular reads, set a separate receive deadline.

```blood
let options = socket.Options {
    idle_ms: 60000, poll_ms: 10000, poll_receive_idle_ms: .Some(15000),
}
```

Here the deadline runs from admission or the start of the most recent
accepted GET. A request can wait 10 seconds for data, leaving five
seconds for handling the response, scheduling and transit. Successful
POSTs, denied requests and duplicate readers do not move the deadline.
The same owner timer ends the session, leaves its channels, releases
Presence and drops unread messages. Subsequent requests return a logical
410 with an empty token. WebSockets retain their 60-second idle timeout.

This follows [Phoenix's receive activity rule](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/transports/long_poll_server.ex#L75-L103).
Phoenix checks inactivity periodically. Blood schedules the configured
deadline directly and requires it to exceed `poll_ms`. Choose enough
margin for slow clients and any peer transit. The issuing owner enforces
its own deadline for both local and relayed polls. Require clients to
rejoin and reload current state after expiry.

## Automatic fallback and orderly leave

The stock Phoenix client can switch a V2 socket to long polling.

```js
const socket = new Phoenix.Socket("/socket", {
  authToken: () => proof,
  longPollFallbackMs: 2500,
})
socket.connect()
```

The client [probes the primary transport](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/socket.js#L483-L543)
and can remember long polling for this tab. A slow connection can
therefore cause two admission attempts. Authorize each independently.
Run slow joins on [bounded workers](../workers/) so they cannot delay the
heartbeat. A switch opens a new session and rejoins its channels. Keep
the same origin and authorization policy on both transports.

A [leave callback](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/channel.js#L206-L221)
can run before the [long-poll POST](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/longpoll.js#L160-L187)
gets sent. Disconnecting immediately can discard that batch and leave a
membership until the session expires. To leave promptly on a healthy
connection, queue a [heartbeat](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/socket.js#L421-L438)
after the leave. Wait for its reply on the same transport before closing.
Bound the wait. A timeout or reconnect leaves delivery uncertain. The
[Chromium test](../../../tests/chat/fallback.mjs) checks the result from
another member of the room.

## WebSocket controls and idle probes

The listener always answers a valid client Ping with its exact payload
when the socket has room. It accepts unsolicited Pongs. The default
configuration sends no probes and invokes no application callbacks.
These settings affect only upgraded WebSockets, including TLS, and are
independent of Phoenix heartbeats, long polls and HTTP keep-alive.

```blood
let options = socket.Options {
    websocket_controls: true,
    websocket_probe: .Some(socket.Probe { after_ms: 20000, timeout_ms: 10000 }),
}
options.validate()?
```

Enable either option independently. With `websocket_controls`, implement
this method on the existing [socket handler](../api.blood).

```blood
fn handle_control(_id: u64, event: channels.WebSocketControl, payload: [u8]) -> channels.ControlDecision {
    if event == .Pong && std.bytes.eq(payload, b"close") { .Close } else { .Keep }
}
```

The callback receives a local peer ID, `.Ping`, `.Pong` or `.ProbeReply`
and up to 125 borrowed bytes. A matching reply gets only
`.ProbeReply`. An empty control has a zero-length payload. Treat every
payload as untrusted binary and keep it out of logs. The callback runs
on the owner after frame validation and any configured session guard,
including when [event workers](../workers/) handle ordinary messages.
Keep it short. The default returns `.Keep`. Choosing `.Close` sends close
code 1008 after the automatic Pong, if any. Control payloads never enter the
channel serializer, PubSub or Presence. The low-level
[`Fragments.step`](frames.blood) still reports Pong as `.Continue`.

With `websocket_probe`, a complete incoming frame postpones a probe
until `after_ms` of silence. There is at most one outstanding Ping.
Its four-byte big-endian sequence is local to the connection and carries
no authentication information. The listener queues this frame without
compression even during a fragmented message. Only a byte-for-byte
matching Pong clears the deadline and restarts the idle interval.
A stale Pong, client Ping, heartbeat or application message leaves the
deadline unchanged. The probe uses the existing connection timer.
[Per-connection probe state](controls.blood) is one 32-bit counter and a
flag, at most eight bytes including alignment even when disabled. The
four-byte payload is constructed on the stack. Framing reuses the output
buffer, which can grow under its ordinary limits.
A wakeup for a Ping leaves pending joins intact.

* Both times must be positive and their sum must fit `idle_ms`. A Ping
  needs six bytes of output budget. Output overflow closes with 1013.
* The reply budget starts when the Ping is queued. Allow for slow writes
  and event-loop delays. Earlier idle, fragment and write deadlines still
  apply. A missing reply records a timeout and closes with 1001. The
  normal disconnect path releases all memberships and Presence records.
  A draining listener sends no new probes.
* Browsers reply automatically. An idle but reachable client can keep a
  session open indefinitely. Enforce application expiry independently.
  Each probe adds traffic and timer work per idle client. Prefer a generous
  interval unless the application needs prompt failure detection.

See [the wire checks](../../../tests/chat/controls.py) and
[the timing and memory comparison](../../../examples/chat/#websocket-controls).

## Staggering WebSocket shutdown

The default listener asks every connected WebSocket to close at once.
For a rolling restart, spacing out the closes can spread out reconnects,
as in [Phoenix's socket pool drainer](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/pool_supervisor.ex#L66-L132).

```blood
let options = socket.Options {
    drain_ms: 3000,
    websocket_drain: .Some(socket.DrainBatches { size: 200, interval_ms: 250 }),
}
```

On the first stop signal, the listener stops accepting, cancels pending
channel joins, ends long polls and stops reading application input from
established WebSockets. Worker results that arrive after cancellation
cannot create new memberships or publish Presence during later batches.
The first group receives close code 1001 immediately. Later groups keep
their writable interest and use their existing timer slots. The group
order follows the current connection table. Plan for earlier closes on
timeouts, overflow, authorization loss, or transport errors.

Batch size, interval and drain budget must all be positive when pacing
is enabled. The actual spacing is the smaller of `interval_ms` and
`drain_ms / groups`, rounded down to whole milliseconds. This leaves one
interval to flush the last group. A budget smaller than the number of
groups makes all closes immediate. On a negotiated HTTP/2 listener,
`endpoint.Limits.drain_ms` supplies the shared budget.

When every peer on the owner is leaving, the listener skips new local
Presence packets for those departures. In a room of 17 WebSockets closing
in groups of eight, the last nine readers would otherwise receive 80
extra messages before their close frames. This can overflow the queues
of later groups during a large restart. The [drain checks](../../../tests/chat/drain.py)
also cover a long-poll subscriber leaving the same room. To repeat
the 17-reader count, run `python3 tests/chat/drain.py build/chat --counts`.
The metadata observer and replication links still receive committed
changes subject to their normal limits.

A second stop signal skips remaining batches. The deadline bounds
descriptor draining, including ordinary HTTP responses. A slow receiver
may miss queued messages or its close frame. Running application workers
still need to finish before the listener returns.

### Watching a drain

The optional `Attachment.draining(status: socket.DrainProgress)` callback
runs on the owner. It receives aggregate counts only. A wrapper should
forward the report to `socket.Attachment.draining(status)` on its inner
layer. [Socket diagnostics](../diagnostics/#shutdown-progress) can retain
the latest report and invoke an application hook.

On the first stop signal with at least one WebSocket descriptor, the
listener reports `Started`. This includes immediate shutdown. `total`
counts upgraded descriptors, including `already_closing` sockets that
are flushing an earlier close. `batch_size`, `groups` and `interval_ms`
describe the schedule for the rest. The interval is zero for a single
group. HTTP requests, long-poll sessions and unfinished upgrades are
excluded.

Each intermediate sweep that releases sockets produces one `Progress`
update with cumulative `released` and `elapsed_ms`. A normal listener
exit produces one final report after the last attachment turn.

* `Complete` means every WebSocket descriptor had already closed.
* `Deadline` counts descriptors left when the drain budget expired.
* `Interrupted` counts descriptors left when a second stop signal arrived.

The final `released + forced` equals `total`. A write error or timeout
can release a socket before the final sweep. These counts measure
resource cleanup and cannot confirm frame delivery. Keep the callback
short. An owner I/O error or process crash can interrupt reporting.

## Public WebSocket connection errors

An ordinary denied WebSocket upgrade returns an empty 403. Applications
can select a more specific response with a numeric refusal code. The
[Phoenix connection error handler](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint.ex#L1101-L1116)
can write a response directly. Blood Eagle maps each allowed code to
fixed public text and typed headers when configuring the listener.

```blood
let options = socket.Options {
    websocket_errors: [
        socket.WebSocketError { code: 7, status: .RateLimited(30), text: "Try again soon" },
        socket.WebSocketError { code: 8, status: .Bearer, text: "Sign in first" },
    ],
}
```

Return `.Refuse(7)` in `SocketHandler.start_connect`, or in the
[connection lookup](../workers/#slow-connection-authorization) when a worker owns
that decision. A valid WebSocket request then receives HTTP 429,
`Retry-After: 30` and the configured text. A refusal never allocates a
peer or accepts queued application frames. An unmapped code, `.Reject`
or a final `connect` returning `.None` gives the ordinary 403. Long
polling keeps its logical 403 with an empty token. Origin, protocol,
overload, timeout and shutdown checks retain their existing responses.

Configure up to 16 unique codes with at most 2,048 UTF-8 bytes each.
`.Forbidden` sends 403, `.NotFound` sends 404, `.Bearer` sends 401 with
a bearer challenge and `.RateLimited(seconds)` sends 429 with a delay
from 1 through 86,400 seconds. The fixed bodies are plain text with
`Cache-Control: no-store`. Select a code from application policy and keep
credentials, request data and private reasons out of these strings.
Most browser WebSocket APIs expose only the connection failure to scripts.
Native clients and HTTP diagnostics can read the status and body.

Custom transports use `Hub.begin_handshake` and `Hub.take_handshake`
to catch `channels.ConnectRefusal { code }` separately from ordinary
denial or saturation. `begin_connect` and `take_connect` erase the code
and keep their two original `Access` failures.

## Named socket paths

Keep the two default literal paths for a single socket. To use several
paths or capture path parameters, compile a table **before** opening the
listener. The [table](mounts.blood) replaces both default paths. Include
a pair under `/socket` explicitly if clients still use it.

```blood
let paths = socket.Paths.compile([
    socket.Mount.at("chat", "/socket"),
    socket.Mount.at("reader", "/readers/{reader}/socket"),
    socket.Mount { name: "events", websocket: "/events/{project}/stream" },
])?
let options = socket.Options { mounts: .Some(move paths) }
```

`Mount.at` appends `/websocket` and `/longpoll` to the prefix. A custom
`Mount` can supply either or both paths. An empty path disables that
transport on this mount. The listener rejects a table combined with
non-default `Options.websocket` or `Options.longpoll` values.

The table uses the same [Blood router](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/router.blood)
as ordinary HTTP. Literals take precedence over parameters. A selected
socket path reserves all HTTP methods. The transport validates methods
after selection. Unrelated requests keep using the application router.
At most 32 names are accepted, each one through 64 ASCII letters, digits,
underscores or hyphens. Paths are at most 1,024 bytes with at most 16
distinct captures. Ambiguous patterns, repeated names and duplicate
captures in a pattern fail with `Configuration.InvalidPath`.

The initial callback receives `channels.Connect.mount` and
`channels.Connect.path_params`. The values retain their original percent
encoding. They stay separate from the query string, including query
fields with the same name. Check and authorize captures like any other
client input. A named poll session is bound to its exact original path,
including case and escape spelling. A token moved to another mount or
capture gets logical status 403, leaving the original session intact.
The guard's `resume` callback receives the captures again on valid requests.

In `SocketHandler.assign_socket`, use the trusted mount name to
[limit channels for a connection](../#per-connection-channel-limits).
For example, `if req.mount == "reader" { setup.limit_channels(2) }`
restricts readers on both transports while leaving other mounts at
the hub's configured limit.

A mount inherits the listener's [browser origin settings](#browser-origins).
Use [a mount override](#origin-rules-for-one-mount) for a stricter or
different trusted set.

A mount can also decline a listener-wide protocol feature. Set
`mount.require_v2 = true` to reject all non-V2 versions on both transports
even when `Options.legacy_json` is enabled. Clients omitting a version
still use V2. Set `mount.disable_deflate = true` to keep WebSocket
frames uncompressed on a path carrying sensitive data. The upgrade
succeeds without advertising the extension. Both flags default to false,
inherit disabled listener settings and appear in `Paths.resolve`.

Mounts share channel callbacks, the topic namespace, guard and limits.
A public subscriber can still receive a compressed copy of a broadcast
to a shared topic. To isolate a mount, authorize topics explicitly with
an application identity derived at connection time or use a separate
listener. Paths do not authenticate a caller.

An adapter can use `paths.transport(req.path())` to check whether a path
is reserved without allocating captures. Call `paths.resolve(req.path())`
when the names and values are needed. Both methods take a path without its
query string. The listener saves the router's spans on the request stack
during classification and copies capture values only at admission or a
guarded resumption. This avoids a second match and keeps capture data out
of persistent client state. Compare one lookup and two with
`blood bench -k bench_mount_ --json`. The in-memory comparison excludes
header parsing, the application callback and network I/O. The [HTTP/2 adapter](../../endpoint/http2/) borrows the
listener's compiled paths for all long-poll streams. WebSocket upgrades
continue to use HTTP/1.1. See the [named path example](../../../examples/chat/#named-paths).

## Persistent HTTP

Each connection dispatches one request at a time. While waiting for a worker
or long poll it parks at most one transport read of additional pipeline
bytes. The poller stops reading that connection until the current response
drains. Other connections can still make progress. Application callbacks
see only the current request buffer. Session tokens and origins reset after
every response. A timeout, framing error or connection close ends the
pipeline.

The parser uses Blood's `http.next_head` and `http.ChunkedDecoder`. The
application receives decoded body bytes and a separate raw trailer span.
Trailer fields never replace ordinary headers. A declared body above the
limit receives 413 before the server grants 100 Continue. The body limit
and chunk framing limit are independent.

For a buffered route the smaller of the route and listener limits applies.
The listener looks up the method and path after parsing the head, before
accepting a body. It checks each chunk size against the remaining allowance.
An oversized body ends the connection with 413. Unread bytes never become
a subsequent request. The socket paths retain their own admission rules.
A second listener can use `RequestDecoder.next_routed` with a compiled
router for the same checks, or `next` for one listener-wide maximum.

| Options field | Default | Meaning |
| --- | ---: | --- |
| `http_head_bytes` | 8192 | Total request head including request line |
| `http_headers` | 32 | Number of request fields |
| `http_body_bytes` | 262144 | Buffered entity bytes and fallback cap for an incremental body without a route limit |
| `http_input_bytes` | 65536 | Maximum bytes offered per delivery after body admission, from 1 to 65536 |
| `http_chunk_overhead` | 65536 | Additional chunk framing and trailer bytes |
| `http_requests` | 1000 | Responses per connection, set 1 to disable reuse |
| `http_keepalive_ms` | 15000 | Wait for the first byte of a subsequent request |
| `handshake_ms` | 5000 | Complete the first or subsequent request head |
| `http_body_ms` | 15000 | Complete a body after receiving its head |
| `response_ms` | 15000 | Wait for an ordinary HTTP worker |
| `http_write_ms` | 5000 | Flush an ordinary or long-poll reply |

## Incremental input

Use `serve_incoming_on` to bind an [Ingress](ingress.blood) service alongside ordinary HTTP workers, or `serve_duplex_on` when supplying the compiled router and worker lane. Existing listeners use `Ingress.Buffered`. The optional [intake pool](../../uploads/intake/) stages multipart files or opaque bodies on dedicated writers.

The listener checks the reserved paths first, then matches the head against the router. A `.Spool { max_bytes: ... }` route uses its compiled byte limit independently of the ordinary body cap. A `.Pipe` route without an explicit limit falls back to `http_body_bytes`. All other requests use the regular path. Larger TCP reads begin only after admission. HTTP framing and trailers stay with the listener.

To replace the destination, implement the service in the listener's task. Keep every call nonblocking.

1. `begin` receives a token, a wake target, a matched head with captures, the plan and the limit. Return `.Ready` to accept the first block, `.Wait` to suspend delivery or `.Reply(response)` to reject. HTTP/1 sends 100 Continue only after acceptance when requested.
2. `push` borrows decoded bytes for this call. Take a copy before handing them to a worker. A final call can be empty. Return `.Ready` for another block, or `.Wait` until a worker can proceed. Wake the poller and add the wake target to the set in `wake`. The listener resumes with `poll(token)`.
3. Return a terminal `.Reply` after the final block or on an early failure. A reply with unread HTTP/1 input closes that connection. On timeout or disconnect the listener calls `cancel` for outstanding tokens. Release responsibility once on either terminal path. HTTP/1 reuses the token on a later request, so discard late results from a cancelled job.
4. Register the poller in `attach` and release the registration in `detach`. Start and join any tasks in an enclosing scope. See [the worker lifecycle](../../uploads/intake/server.blood).

## Application choices

`Options` controls paths, connection count, HTTP request size, handshake, idle, long-poll and drain deadlines, and the hub's [limits](../hub.blood). Set `longpoll` to an empty string to disable it. `validate` identifies invalid limits or path combinations before startup. This server uses cleartext on loopback. Blood's WebSocket handshake implementation is pre-alpha and unaudited.

A connection callback receives the raw target, origin and a map with the first available value for each of `authorization`, `cookie`, `host`, `origin`, `user-agent`, `sec-fetch-site`, `sec-websocket-protocol` and `x-phoenix-authtoken`. It must authenticate if the application requires it. Authorize each topic separately in the join callback.

## Browser origins

The listener checks Origin on upgrades, preflight and every long-poll
request, including HTTP/2 streams. A rejected origin gets HTTP 403
before the connection or resumption callback. Duplicate Origin fields
get HTTP 400. These checks protect browser requests. Non-browser clients
can choose their own Origin, so authenticate credentials separately.

By default `origin_policy: .Host` accepts HTTP and HTTPS origins matching
the request Host, including any port. Select `.HttpHost` or `.HttpsHost`
to limit this implicit rule to one public scheme. The secure chat examples
use `.HttpsHost`. A deployment behind a proxy should choose the external
scheme and configure its trusted hosts explicitly.

Use `.Listed` to accept only the configured origins, ignoring Host as a
source of permission. This mode requires at least one entry. Other modes
add configured origins to their implicit Host rule.

```blood
let options = socket.Options {
    origin_policy: .Listed, require_origin: true,
    allowed_origins: ["https://books.example"],
    allowed_subdomains: ["https://staff.example:8443"],
}
options.validate()?
```

The exact list matches only the listed origins. Each subdomain entry
also accepts DNS descendants with the same scheme and port. This mirrors
[Phoenix's subdomain rule](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/transport.ex#L655).
The second entry accepts both `https://staff.example:8443` and
`https://east.staff.example:8443`. Use it only when every descendant is
trusted. Only the optional subdomain fallback validates the incoming
authority after an exact miss.

Startup checks both lists using `http.is_valid_host` and a hostname policy.
Use lowercase ASCII HTTP or HTTPS origins without paths, credentials,
wildcards, leading zeroes in a port, or default ports. Omit `:443` for
HTTPS and `:80` for HTTP. Use the browser's exact spelling for a dotted
IPv4 or bracketed IPv6 literal, such as `https://[::1]:8443`.

A subdomain rule accepts DNS hostname labels of 1–63 bytes, up to 253
bytes total. The exact list also accepts IP literals, underscores in a
local name and a final DNS dot. The listener compares the original bytes.
It does no Unicode conversion, Punycode validation or IP rewriting.
For an international domain, configure the ASCII name the browser sends.
A malformed configuration fails with `.InvalidOrigin`.

Using Blood's HTTP authority validator avoids linking the full URL and
Unicode conversion tables into a listener that only checks origins.
A custom adapter can call `options.allows_origin(host, origin)` after
checking header uniqueness and validating its own Host.

Missing Origin is allowed unless `require_origin` is set. Same-origin
browsers may omit it on GET, including long-poll requests. A required
Origin binds a long-poll session to that exact origin as well as Host.
An optional origin still binds a cross-origin session to the same page
origin. A second allowed page cannot resume that session.

### Checking admission allocations

The [native fixtures](../../../bench/layers/socket_admission.blood) use
one 33-byte Origin and four policies. They also send the Base64 encoding
of 128 KiB under a 256 KiB HTTP limit and a 64 KiB channel limit.
On Blood 0.0.25, the full URL parser and the decoded packet accounted for
the following heap traffic. The revised path borrows labels from the
validated authority and rejects the oversized packet before decoding.

| Check | Previous allocations / bytes | Revised allocations / bytes |
| --- | ---: | ---: |
| Same Host | 1 / 64 | 0 / 0 |
| Exact list | 0 / 0 | 0 / 0 |
| DNS parent match | 3 / 232 | 0 / 0 |
| DNS parent miss | 3 / 232 | 0 / 0 |
| Oversized binary poll | 1 / 131,080 | 0 / 0 |

```sh
mkdir -p build
blood bench bench/layers -k admission_ --samples 3 --json > build/admission.json
python3 tests/chat/allocations.py --admission build/admission.json
```

These figures exclude setup, HTTP parsing, network traffic and admitted
messages. The check uses allocation counters and successful fixture
checksums. It imposes no timing threshold.

### Origin rules for one mount

A named mount with `origins: .None` inherits the listener's complete
policy. Supply `OriginRules` to replace that policy on every request to
both transports. The rules default to `.Listed` and `require_origin: true`.
Compilation rejects an empty explicit list in that mode.

```blood
let readers = socket.OriginRules {
    allowed_origins: ["https://desk.example"],
    allowed_subdomains: ["https://staff.example:8443"],
}
let paths = socket.Paths.compile([
    socket.Mount.at("public", "/socket"),
    socket.Mount.at("readers", "/readers/{name}/socket", .Some(readers)),
])?
let options = socket.Options { origin_policy: .HttpsHost, mounts: .Some(move paths) }
options.validate()?
```

Here `/socket` inherits the same-host HTTPS rule and accepts a missing
Origin. Only the listed page and trusted staff sites can use
`/readers/ada/socket` from a browser. The listener checks preflight,
upgrades, initial polls and every resumption with the selected rules.
A rejected origin receives HTTP 403 before token lookup. A poll token
also remains bound to its original path, Host and page origin.

A custom adapter with a validated Host and unique Origin can use
`options.allows_origin_at(path, host, origin)` for the same selection.
Pass only the request path. The helper refuses unknown paths and paths
with queries or fragments. `options.allows_origin(host, origin)` alone
checks listener defaults. An explicit `OriginRules` value also has
`validate()` and `allows_origin(host, origin)`.

## WebSocket subprotocols and private headers

The defaults accept clients without a subprotocol and select only
`phoenix` when offered. Use an ordered list to require a match when a
client sends a protocol header, following the
[Phoenix transport policy](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/transport.ex#L391).

```blood
let options = socket.Options {
    subprotocols: ["books.v2", "phoenix"],
    require_subprotocol: true,
    connect_headers: ["traceparent", "tracestate", "x-reader"],
    connect_header_bytes: 512,
}
```

The first server preference in the client's list wins. Names are
case-sensitive. A mismatch or malformed offer receives 400 before the
connection callback runs. Setting `require_subprotocol` also rejects a
missing header. With that flag and no list, only `phoenix` is accepted.
Include `phoenix` in a custom list when using the stock client's
`authToken`. Credential entries are excluded from selection.
`channels.Connect.subprotocol` contains the agreed name, if any. It is
independent of the serializer selected by `vsn`. Long polling ignores
the WebSocket subprotocol policy.

The [negotiator](metadata.blood) permits up to 16 configured names of
128 bytes each. A configured policy also caps offers at 32 entries and
8 KiB total, within the listener's normal request head limit. A custom
adapter can call `options.select_protocol(offers)` after validating the
options. It must still authenticate credentials.

Choose up to 16 additional lowercase header names of 64 bytes each.
An explicit selection can carry trace context or an application hint.
Wildcards, duplicates, built-in names, hop-by-hop fields and reserved
transport names are rejected at startup. Present selected fields enter
`Connect.headers` on initial admission and guarded poll resumption.
The default 4 KiB budget counts names plus UTF-8 values and applies only
to the additional fields. The upper limit is 64 KiB. Duplicate selected
fields, invalid UTF-8 or a budget overrun return 400 on those requests.
The long-poll OPTIONS response includes the declared names.

Client headers are untrusted. Verify application identity separately.
Keep all connection data private, including the original subprotocol
header, which can contain the credential. The [worker pool](../workers/)
charges selected fields and the agreed name against its input budget.
See [chat](../../../examples/chat/#connection-metadata) for a running example.

## Connection admission

`channels.Connect.transport` distinguishes WebSocket, long poll and direct
application calls. `auth_token` exposes an optional unverified UTF-8 token to
the connection callback. The Phoenix JavaScript client supplies its
[`authToken` option](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/socket.js)
as a second WebSocket subprotocol or as the long-poll
`X-Phoenix-AuthToken` header. The default policy can echo `phoenix`. No policy echoes the token.
Duplicate credential or Origin fields, duplicate transport parameters and
malformed token encodings receive 400. Validate the value before accepting
the connection. Treat the complete request, headers and raw target as
sensitive.

The server starts [connection admission](../#authorize-a-connection-asynchronously)
after checking framing, origin, version and credentials. If the application
defers a lookup, the server holds the upgrade response or new long-poll
token privately for at most `handshake_ms` from that point. A pending
request uses one peer slot and a new poll also uses one poll session slot.
Only a final grant can release the 101 or logical 410 and token. A denied
lookup returns 403 by default. [Public upgrade errors](#public-websocket-connection-errors)
can customize explicit application refusals. Overload and timeout return 503 for upgrades and logical
500 for long poll. Long-poll errors contain an empty token. A closed
transport or reset HTTP/2 stream discards its request. The first shutdown
signal stops new channel admission, including HTTP/2 streams sharing an
established connection. Pending lookups cannot issue new tokens during
drain. A pipelined first WebSocket frame stays buffered until admission.
A waiting handshake only reads when that buffer is empty.

An established poll session can supply its token in
`X-Phoenix-LongPoll-Token` or the `token` query parameter. Prefer the header
for clients that support it. Conflicting values receive 400. Sessions are
bound to the original Host and the [configured origin policy](#browser-origins).
With optional same-host Origin, a browser can omit it on GET and include it on POST. Invalid
batches and duplicate waiting GETs do not extend session lifetime.

| Options field | Default | Meaning |
| --- | ---: | --- |
| `auth_token_bytes` | 4096 | Maximum decoded UTF-8 credential bytes |
| `poll_sessions` | 1024 | Simultaneous long-poll sessions, also subject to the shared hub peer budget |
| `poll_batch` | 100 | Maximum POST frames, checked before dispatching any frame |
| `poll_dispatch` | disabled | Optional [per-turn dispatch limits](#sharing-a-listener-during-a-large-post) |
| `poll_receive_idle_ms` | disabled | Optional [GET inactivity timeout](#expiring-unread-poll-sessions) |
| `poll_json_values` | unlimited | Maximum total JSON values across a POST, counting envelope values and object keys |
| `websocket_frame_bytes` | unlimited | Payload bytes per incoming WebSocket data frame. The total message limit still applies |
| `fragments` | 128 | Data frames per fragmented message, excluding control frames |
| `fragment_ms` | 15000 | Absolute deadline from the first fragment |
| `websocket_batch` | 8 | Already queued frames per ready write, 1 through 64 |
| `websocket_write_ms` | 15000 | Absolute deadline for blocked WebSocket output |

Set `poll_sessions` below the hub peer limit to preserve room for WebSocket
joins. A session at capacity receives logical status 500. An exceeded
fragment count or deadline closes that WebSocket with 1008. A stalled
writer is released at its deadline.

Set `websocket_frame_bytes` to a positive count to require smaller frames
without lowering the limit for a complete message. The listener checks
the declared payload of every data frame, including continuations, before
waiting for the body or decoding it. With compression the count covers
wire bytes before inflation. Headers and masking keys are excluded.
Exceeding either the frame or message byte budget closes with 1009.
Control payloads keep their separate 125-byte limit. Outgoing frames and
long-poll messages retain their existing budgets.

## Legacy JSON

Set `socket.Options { legacy_json: true }` to accept `?vsn=1.0.0` on the
same two paths. The default rejects that version. Unversioned connections
and `?vsn=2.0.0` retain V2 even when legacy support is enabled. This explicit
opt-in preserves existing unversioned clients. Unsupported versions and
duplicate selectors return HTTP 400. The accepted serializer stays with
the peer for the whole connection, including every resumed GET and POST.
Switching serializer returns HTTP 400 without consuming queued messages.

The [legacy codec](../#legacy-json) accepts JSON objects only. Phoenix
1.2.1's long-poll client expects objects in its `messages` array, so this
transport embeds those objects directly. Newer clients keep receiving
quoted JSON strings and binary wrappers. Authorization, deadlines, batch
limits and per-peer mailbox budgets apply to both versions.

A V1 reader normally skips binary events and stays joined. Set
`options.channels.legacy_binary_broadcasts = .Rejoin` to end just
the affected channel on a binary application broadcast. The client
can rejoin on the same connection. See the [scope and trade-offs](../#legacy-json).

## Application serializers

Set `options.channels.codec` to one [application serializer](../#application-serializers).
Choose a distinct version of 1–32 ASCII letters, digits, dots, hyphens or
underscores. The reserved strings `1.0.0` and `2.0.0` keep their built-in
meaning. By default clients must send the exact `vsn`. A V2-only mount
still rejects the new serializer. WebSocket subprotocol selection is
independent.

WebSocket frames carry the codec's text or binary bytes directly.
Long polling is disabled for that version unless `codec.poll` selects
`.Text` or `.Binary` for POST input. Each line of an NDJSON batch must
use that format. Text preserves application whitespace except line
delimiters. Binary input uses standard base64. GET responses always
escape custom text as a string, even when it starts with an opening
brace. Binary packets use the ordinary base64 object. A poll token
stays bound to the negotiated serializer.

Phoenix 1.8.19 [forces default callbacks when passed its exact LongPoll
class](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/socket.js#L258-L271).
The [chat browser test](../../../tests/chat/custom.mjs) passes a small
transport subclass to enable custom encoding and decoding. Use that
adapter explicitly. Phoenix's automatic long-poll fallback selects the
original class, so keep V2 if you need the automatic switch.

## Additional serializer versions

Exact version selection remains the default. To accept additional client
versions, register requirements before serving. For example, allow stable
patches in both protocol families and continue to read older JSON objects.

```blood
let options = socket.Options { legacy_json: true }
options.versions.allow(.V1, "~1.0.0")?
options.versions.allow(.V2, "~2.0.0")?
options.validate()?
```

Each rule selects an existing serializer. `allow` uses the
[Blood semver package](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/semver/README.md)
to compile Cargo syntax once. `~2.0.0` accepts
`2.0.7`, excludes `2.1.0` and excludes prereleases. Use
`>=2.0.0, <2.2.0` to include the next minor release. Use `=2.0.7` for a
single additional stable version. A bare version uses caret semantics.

For an existing [Phoenix serializer list](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex)
use `allow_phoenix` for each [Elixir Version requirement](https://github.com/elixir-lang/elixir/blob/v1.20.5/lib/elixir/lib/version.ex).
Both APIs add to one ordered list. Each rule uses the syntax you chose.

```blood
let options = socket.Options { legacy_json: true }
options.versions.allow_phoenix(.V1, "~> 1.0.0")?
options.versions.allow_phoenix(.V2, "~> 2.0.0 or >= 2.1.3 and < 2.2.0")?
options.validate()?
```

| Phoenix rule | Additional compatible versions |
| --- | --- |
| `2.1.3` or `== 2.1.3` | Exactly that release, including `2.1.3+build` |
| `~> 2.1.3` | From `2.1.3` through later 2.1 patches, including `2.1.4-rc.1`. Excludes every 2.2 prerelease. |
| `~> 2.1` | From `2.1.0` through later 2.x releases, excluding every 3.x prerelease |
| `>= 2.1.3 and < 2.2.0` | Also includes prereleases of 2.2.0 |

Use `<`, `<=`, `>`, `>=`, `==` and `~>` with optional spaces.
`and` binds more tightly than `or`. The legacy `!` and `!=` exclusions
still work. The parser requires all three version components except
for `~>`, which can omit the patch. The Elixir rules cap each numeric
component and each all-digit prerelease identifier at 14 digits.
Build metadata never affects range comparisons. Escape a plus sign in
the URL query as `%2B`. See [the wire tests](../../../tests/chat/custom.py)
for both dialects with the published Phoenix client.

* No `vsn` selects V2. Explicit `2.0.0`, `1.0.0` and the configured
  codec's own identifier keep their original meaning. Even a wildcard
  cannot override these selectors.
* For any other explicit `vsn`, the first matching rule wins. An
  unavailable format returns HTTP 400, with no fallback to another
  match. A V2-only mount rejects both legacy and custom matches.
  A WebSocket-only codec cannot admit a long poll.
* Each listener accepts up to eight requirements of 1–128 bytes each.
  Invalid syntax, excess rules or a rule for a disabled serializer
  fail configuration with `.InvalidVersion`. Enable `legacy_json` before
  serving V1 and configure a codec before serving `.Custom`. Select
  narrow ranges that your codec actually implements.
* The listener parses at most 64 bytes of decoded version text against
  these rules. The exact defaults bypass semantic version parsing.
  For a custom HTTP adapter, `options.serializer_for(version, transport,
  require_v2)` returns the selected serializer for one explicit,
  decoded value. It returns `.None` for invalid or unsupported versions.
* Every poll request must select the session's original serializer.
  A client may use a compatible version of that format. On a
  [forwarded poll](../cluster/#long-polling-across-listeners) both
  listeners evaluate the original query. Keep their formats and
  requirements aligned. These rules add no protocol conversion.

## Sharing a listener during a large POST

By default the listener decodes an entire POST and dispatches its frames
together. This makes a short POST inexpensive. Sending 100 events to 32
readers also requires 3,200 deliveries before another socket gets a
turn. Set [`poll_dispatch`](post.blood) to give those sockets time to run.

```blood
let options = socket.Options {
    poll_dispatch: .Some(socket.PollDispatch {
        packets: 16, pending: 16, pending_packets: 1024, pending_bytes: 524_288,
        pending_json_values: 65_536,
    }),
    poll_json_values: 16_384,
}
```

The owner still validates the whole body before dispatching any frame.
A batch of up to 16 frames runs immediately. A larger batch reserves a
slot on the owner, then runs up to 16 frames in wire order each turn.
Between turns the listener checks for other ready requests, worker
completions, deadlines and shutdown. Validation still takes one turn
and a single callback runs to completion. Use the [worker adapter](../workers/)
for slow handlers. The limit applies per active POST, so 16 simultaneous
batches can dispatch up to 256 frames in a turn.

The listener accepts 1–1,024 frames per turn and 1–256 pending
batches. The combined pending packet limit must exceed the per-turn
limit and may reach 65,536. The pending byte limit must be 1 byte to
64 MiB. Only listeners with long polling enabled can stage batches.

One session may have a pending GET and a staged POST. An additional
POST for that session gets logical 500. The owner also returns 500
before dispatch if admitting the batch would exceed any pending limit.
The entire batch stays charged until completion or cancellation.
A waiting GET and an independent small POST can progress even with a
full staging queue. Relayed GETs and POSTs have separate waiting limits
on each side of the peer link.

Mailbox limits still apply. For example, 100 chat
messages that each generate a reply and a broadcast back to the sender
can produce 200 packets. The default 128-packet mailbox can overflow
if a GET does not consume messages in time. Size the channel mailbox
and [GET page limits](#bounding-a-long-poll-reply) for the workload.

The GET can return replies for an earlier part of the batch while more
frames remain. The POST acknowledges success after the owner accepts
the final frame. Work handed to a channel worker may finish later.
An overflow, session loss or revocation can stop later dispatch.
The listener checks access before each frame on guarded
sockets. It discards remaining frames on stream reset, observed
disconnect, shutdown or `response_ms` expiry. Peer cancellation can
take time to arrive. Already dispatched work can have visible effects.
Use application-level identifiers to guard against duplicate work when
recovering from an ambiguous failure.

The pending byte count covers the original POST body. For application
serializers it also considers the total [admission size](../codec.blood)
of the frames, charging the larger amount. Each frame contributes the
larger of its input bytes and the normalized header and payload returned
by the codec. Decoded JSON can still need more heap space.

Use `poll_json_values` to bound one POST during validation. The optional
`pending_json_values` independently caps JSON across parked batches.
It counts every envelope and payload value, including object keys. An
application serializer contributes the larger of its declared JSON wire
count and normalized JSON count. A finite pending limit enables an
extra counting pass on newline-delimited JSON when the individual limits
leave counting off. Zero allows staged batches of pure binary frames.
The default is unlimited. An inline batch uses no pending capacity.
Capacity errors return logical 500 before any dispatch. A single
request over its validation limit still returns logical 413. Keep both
limits finite when handling dense JSON. Capacity is checked after
validation, so a single POST can temporarily allocate more than the
pending budget.

A V2 heartbeat with an empty object uses six JSON values. A parked
batch of 100 such heartbeats fills a pending limit of 600. A separate
connection can still send one heartbeat inline. A second batch needing
more JSON capacity gets a logical 500 and the optional observer records
`Overload` with cause `Capacity`. Setting the per-request limit to 599
would reject the first POST with 413 and record `Failure` with cause
`JsonValues`.

An adapter using `Server.begin_poll` should
call `take_poll` once per waiting stream per turn, schedule another turn
immediately when `StreamWait.deadline()` is zero, and call `cancel_poll`
on reset. The built-in HTTP/1, HTTP/2 and private peer adapters do this.

## Long-poll adapters

The listener and alternative HTTP adapters can use the same
[poll codec](poll_codec.blood). After authorizing a session and bounding
the request body, call
`socket.decode_poll(bytes, options, ndjson, hub.serializer(peer))`. The
result contains a prepared frame per line. A malformed line or too many
lines fails with `PollError.Batch`. The body and frame byte limits return
`PollError.MessageBytes`. The [per-frame JSON budget](../#limiting-json-input)
and cumulative POST budget return `PollError.JsonValues`. None of these
failures dispatches an application event, even on a valid earlier line.

Before allocating a decoded binary packet, the listener checks how many
bytes the Base64 digits can represent, including the effect of final
padding. If that size exceeds the message limit, it returns the byte
error even for malformed text. Blood's strict decoder validates the
alphabet and padding on admitted lines. The same size check precedes
decoding the unpadded Phoenix WebSocket credential. The listener scans
offered protocols one field at a time, borrowing from the header.

```blood
let options = socket.Options {
    channels: channels.Limits { json_values: 16_384 },
    poll_json_values: 32_768,
}
```

A finite POST budget counts every text frame before materializing its
payload and subtracts that count from the budget for the next line.
Binary frames consume no JSON values. The bundled listener replies with
logical status 413 on either budget violation. The same per-frame budget
applies to WebSocket text after decompression. A violation closes the
connection with 1009. Both limits default to `std.u64.MAX`.

On success, check the session before each dispatch and call
`hub.receive_prepared(peer, move frame)` in order. Each frame sees the
effects of earlier joins or leaves. Application-level failures do not
undo earlier events. Preparation retains decoded objects for a single
batch, so choose the HTTP body limit with JSON expansion in mind.

After authorizing a waiting GET, `socket.drain_poll(mut hub, peer, token)`
returns the complete JSON body as bytes and removes the delivered packets.
Serve it as HTTP 200 with content type `application/json` and no caching.
The logical status is 200 for data, 204 when empty, 410 for an absent peer
or 500 for a full mailbox. The last two omit the token value. Close a full
session and require a new connection. The adapter still owns admission,
timers, origin and credential checks, including revocation before writing.

### Bounding a long-poll reply

The default HTTP/1.1 listener drains the current mailbox into one GET response.
A large reply can spend extra time on the socket thread and occupy a
large write buffer. To page the output, set one or both limits.

```blood
let options = socket.Options {
    poll_output: socket.PollOutput { packets: 16, bytes: 65_536 },
}
```

The byte limit counts the entire JSON body, including the envelope,
token, separators and the wire cost of each packet. Version 2 text
needs JSON escaping, binary needs a base64 wrapper and version 1 keeps
its objects. The packet limit must be positive and the listener byte
limit must be at least 128. Unset fields default to `std.u64.MAX`.
The POST limits and the per-peer mailbox budget remain independent.

Each GET returns the longest ordered prefix of complete packets that
fits. Later packets stay queued for the next authorized GET. Smaller
pages bound work per reply at the cost of more HTTP requests. Leave
enough space for the largest expected individual event and Presence
snapshot. If the next packet cannot fit alone, the listener returns
logical 500 with a blank token and disconnects that session for overload.

The [HTTP/2 listener](../../endpoint/http2/) also limits each page to
the effective response budget. It reserves the canonical status line,
headers, optional reflected Origin and exact Content-Length digits
before taking packets. This uses the same accounting as the endpoint,
before HTTP/2 framing and header compression. It also reserves the
opening token and POST acknowledgement before admitting a connection or
passing a batch to application code. When a long Origin leaves room for
only a failure, the stream returns logical status 500 and an empty token.
If even that envelope cannot fit, it returns HTTP 500.

A custom stream adapter can pass that budget to
`server.begin_poll(token, request, now, response_bytes)`. A pending
stream retains this budget. An optional last argument to
`server.take_poll(mut wait, now, response_bytes)` can tighten it.
Omitting both caps leaves only the configured poll limits.

For a custom transport, `socket.drain_poll_page(mut hub, peer, token, limits)`
returns `None` if no whole packet can fit or the envelope exceeds the
budget. That outcome consumes no packets. Retry with more space or end
the session. Enforce a separate budget for HTTP headers.

### Reusing long-poll broadcast output

Like [Phoenix 1.8.19](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L94-L155),
the hub already encodes one public packet per serializer. A long-poll
reader still needs that packet escaped as a JSON string or converted to
a [base64 object](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/transports/long_poll_server.ex#L144-L157). If many readers wait for the same large updates, the
listener can reuse that part of the response.

```blood
let options = socket.Options { poll_shared_bytes: 65_536 }
```

The default is zero. Set a budget from 256 through 1,048,576 bytes on
a listener with polling enabled. With at least two sessions, the
[listener](poll_cache.blood) saves up to 16 encoded fragments for one
pass over ready clients. Mailboxes below 256 queued bytes skip the
lookup. Each fragment needs at least 256 encoded bytes and must fit
the remaining budget. A full cache falls back to normal
encoding. The budget counts the fragment data, with a small separate
cost for the index. Each client still owns its pending HTTP output.
Slow or later readers may need the encoding again on a subsequent pass.

Only a [shared packet key](../#writing-to-a-custom-transport) from the
same hub can select a fragment. Serializer versions with different wire
formats have distinct keys. The listener checks authorization, accounts
for the complete page and consumes each reader's own queue entry. Tokens,
headers, separators, private responses and intercepted replacements stay
outside the cache. V1 objects already write directly. Standalone
`drain_poll` and `drain_poll_page` calls have no listener cache.

The first reader pays for a copy. Sparse readers and small updates can
make reuse cost more than it saves. Compare the [chat workload](../../../examples/chat/#shared-broadcasts)
on your deployment before enabling it.

## WebSocket compression

Compression is off by default. Enable it for a listener whose messages are
safe to compress, for example a public feed of long text updates.

```blood
let options = socket.Options {
    deflate: .Some(socket.Deflate { min_bytes: 1024 }),
}
```

Do **not** enable this when secrets and client-controlled content can
share a message. Even over TLS, compressed lengths can reveal information
about secrets. Resetting history between messages removes one source of
leakage and leaves this same-message risk. The policy applies to all
WebSocket topics on the listener. Use separate listeners for distinct
trust boundaries. See [RFC 7692 §8](https://www.rfc-editor.org/rfc/rfc7692.html#section-8).

At an HTTP/1.1 upgrade, the [negotiator](deflate.blood) accepts a compatible
`permessage-deflate` offer with a 32 KiB server window. Both endpoints
reset history after every message. Multiple extension header fields,
an offer field over 2 KiB and unsupported offers fall back to ordinary
WebSocket frames. A later compatible offer in the same field can win.
Long polling and ordinary HTTP remain unchanged.

| Deflate field | Default | Meaning |
| --- | ---: | --- |
| `min_bytes` | 512 | Smallest outgoing message considered for compression |
| `outbound_bytes` | 65,536 | Largest outgoing message considered, at most 1 MiB. Zero enables receive-only compression |
| `wire_bytes` | 65,536 | Maximum compressed input payload across fragments, at most 16 MiB |
| `decoded_bytes` | 65,536 | Maximum expanded input before parsing or dispatch, at most 16 MiB |
| `shared_bytes` | 65,536 | Encoded broadcast frames reusable during one poll turn, at most 1 MiB. Zero disables reuse |
| `max_blocks` | 128 | Per-stream block budget, 1 through 4,096. The decoder allows two extra blocks to finish a sync flush |

Both input limits are capped by the channel message limit. Individual
frame bytes, fragment counts and deadlines still apply. The [decoder](extension_frames.blood)
allows interleaved control frames, verifies expanded text as UTF-8 and
hands a complete packet to the normal channel serializer. Oversize data
closes with 1009, malformed compressed payloads or text with 1007 and
invalid reserved bits with 1002. Exhausting the block budget or the eight
stream decoder passes per message closes with 1008. The last pass can
consume a synthetic terminator after a [complete DEFLATE stream](https://www.rfc-editor.org/rfc/rfc7692.html#section-7.2.3.4).

Inflating input and compressing eligible replies use Blood's standard
DEFLATE codec synchronously on the listener. A message that would grow
stays uncompressed. Its encoding attempt still costs CPU. A compressed
input spends eight of the 32 frame credits per turn. Outgoing batches
retain their original byte budget even when compression is effective.

The listener can reuse the encoded frame when several recipients have
the exact same shared broadcast at the front of their queues. Each peer
still passes its own checks and consumes its own packet. The cache covers
at most 16 distinct packets in one readiness sweep, bounded by
`shared_bytes` across the entire listener. Frames that could not shrink
use a marker instead of a second copy. The sweep releases all entries
before the next poll. Private replies, intercepted replacements, plain
recipients and later sweeps never reuse these encodings. A slow recipient
can incur another encoding attempt when it resumes. Narrow the limits or
disable compression when latency matters more than link capacity.
[The chat benchmark](../../../examples/chat/#measure-websocket-compression)
compares wire size and latency with and without each direction enabled.

### Use the codec with a custom WebSocket transport

Validate the upgrade and extension field count before calling
`config.accept(offers)` with the value of the sole
`Sec-WebSocket-Extensions` header. `config` is the listener's
`socket.Deflate` value. On success append the returned header, including
its CRLF, to the server's authorized upgrade response. Keep the same
settings for that connection.

After accepting the extension, create one `socket.Fragments.new()` per
connection and decode **every** incoming frame through
`config.decode(mut fragments, mut receive_buffer, offset, message_limit)`.
The input is a Blood `std.bytes.Bytes`. The decoder restores its bytes
before returning. Advance by `step.consumed` relative to the offset.
Keep partial input on `.More`. Dispatch the complete packet on `.Data`,
answer `.Ping` and terminate after `.Close` or `.Reject`. The adapter
owns the read, write and fragment deadlines.

Use `config.append(mut output_buffer, packet)` for server data packets on
that connection. Continue framing control messages without compression.
For upgrades without an accepted offer, use `Fragments.step` and ordinary
uncompressed server frames throughout.

## WebSocket output

A sender often queues an event reply and a broadcast in the same turn.
The socket owner combines already available frames in order before a
nonblocking write. There is no timer or minimum batch size. One frame goes
out immediately if it is the only one queued. The wire retains a separate
WebSocket header and opcode for each frame.

A write stops at the configured frame count or a 16 KiB buffer. A larger
first frame is allowed to travel alone, bounded by the mailbox byte limit.
A packet that does not fit stays at the front of its mailbox for the next
turn. This bounds extra work on a busy socket and retains one outstanding
buffer per client. Set `websocket_batch` to one to issue individual writes.

### Idle WebSocket memory

Each client reuses up to 16 KiB of read capacity and 16 KiB of write
capacity between messages. After complete frames have been consumed,
the owner preserves a small trailing prefix of the next frame and releases
the large allocation. On output the owner waits for both the final byte
and any pending transport flush. Partial frames, fragment assembly,
blocked writes, queued mail and TLS records have separate storage and
limits.

The owner can reuse one empty buffer of at most 128 KiB per direction
across connections. A large read may copy up to 16 KiB of prefix when
borrowing it. Simultaneous large frames can still need independent
allocations until consumed. No cleanup timer runs on idle connections.
See the [wire and memory check](../../../examples/chat/#websocket-buffer-retention)
for a matched workload.

## Revocable application sessions

For a session that can end independently of its socket, provide a
[`channels.Guard`](../guard.blood) layer and use
`serve_bounded_guarded_on(listener, signals, options, workers)`. Applications
providing a custom transport or attachment use
`serve_bounded_guarded_using_on`. The other entry points skip these checks
and do not rebuild connection information for established poll sessions.

```blood
provide { Rooms, Pages, SessionGuard(store) } {
    socket.serve_bounded_guarded_on(listener, signals, options, workers)?
}
```

For TLS, provide `secure.Encrypted(owner)` and `socket.Attachment.None`
alongside your guard, then use `socket.serve_bounded_guarded_using_on`.
An attached cluster or diagnostics layer can replace the empty attachment.

* `active(identity)` validates the server's private identity before each
  inbound packet and before the listener drains new or pending data.
  Return false to discard queued data and disconnect. WebSockets close
  with 1008 when possible. A partially sent frame requires closing the
  connection immediately. Bytes already sent cannot be recalled.
* `resume(identity, request)` checks an established long-poll GET or POST
  against fresh request information. Bind it to the original application
  session. Rejection returns logical 403 without consuming queued data
  or invalidating a different client's authorized session.

Both callbacks run synchronously on the socket owner. Use bounded,
in-memory checks. Revoke the identity in that store before completing
logout. An idle socket discovers revocation on its next activity or timer.
The listener never scans idle sockets after unrelated requests. A
submission already authorized can finish. If authorization changes during a
multi-event POST, earlier events can already have run.

## Idle connections

An early loop checked every connection after every event. The heartbeat benchmark with 256 parked clients exposed that work on an unrelated request. The loop now schedules only ready descriptors, notified mailboxes and due timers. Each connection has a reusable timer slot and a distinct monotone poll token. A descriptor reused after close cannot receive a stale event. Use the [chat benchmark](../../../tests/chat/bench.py) on an otherwise idle host when comparing versions. Concurrent compiler jobs made wall-clock timings too noisy to claim a portable speedup.

Long-poll sessions outlive individual connections. The
[session owner](sessions.blood) keeps one indexed timer per session, plus
a reverse lookup from peer ID to timer slot. Moving the last entry
after removal repairs both indexes. The session limit also respects the
Blood timer slot ceiling. A successful GET or POST extends the deadline
in the session. When the old timer fires, the owner checks the current
deadline before expiring that session. Revocation moves its timer to zero.

When a message arrives, the [scheduler](sessions.blood) looks up the
peer's session and wakes its current GET, if any. Only WebSockets need
a separate peer-to-connection map. Cancelling a waiting GET leaves
queued messages for the next reader. Once the server has drained a
page into a response, a connection loss can still lose that page.
A stale cancellation cannot clear a replacement session, even on
the same connection.

Multiple [HTTP/2 streams](../../endpoint/http2/poll.blood) can share
one connection wake. The adapter checks each waiting stream, removes
reset streams before accepting replacements and cancels any remaining
waits on connection close.

An overloaded or explicitly disconnected peer has a mailbox notification.
The owner schedules healthy recipients and records failed polls before
acknowledging one batch. Then it releases those polls and checks any new
notifications. A Presence departure can itself overflow another session.
A previous single pass lost that second failure and left a slot occupied
until timeout. Every additional pass must remove at least one session.
Idle, unrelated sessions are left alone.
See [6,400 checked overflows](../../../bench/results/a9f8ba0/) with up to 1,023 bystanders.

## Extending the poll loop

The optional [Attachment service](attachment.blood) shares this owner's hub
and poller with a second event source. Provide it around `serve_linked_on`
or `serve_bounded_linked_on`. Register descriptors with tokens from 2⁶²
to 2⁶³ exclusive. Ignore all other tokens. `turn` receives the readiness
batch after local reads and before mailbox delivery. Return the maximum
poll wait in nanoseconds. Report queued work from `pending` to force
another turn after local cleanup. Deregister all descriptors on exit.

The standard entry points select an inline no-op layer. The
[cluster adapter](../cluster/) uses this hook for bounded peer links.

## Choosing the transport

Plain listeners use [Wire.Tcp](wire.blood). The
[optional secure adapter](../secure/) serves HTTPS, WSS and long polls over
Blood TLS 1.3 on the same port. For an alternate wire, provide `Wire` and
`Attachment` to `serve_using_on` or `serve_bounded_using_on`.

The loop accepts one nonblocking descriptor per client and transfers its
ownership through `open`. The assigned slot is dense and reusable after
`close`. The poll token is unique for the life of the loop. A negotiating
wire receives readiness through `negotiate`. Both operations return a stage
of `Read`, `Write`, `Open` or `Closed`. A closed stage must already have
released its descriptor. All other paths reach `close` after deregistration.

After negotiation, reads and writes report the number of application bytes
moved. Flag buffered records to resume reads without another network event.
Flag pending output to keep writable interest until `flush` succeeds.
`shutdown` can leave a final alert waiting for a flush. An application
response is reusable only once the transport drains.

The [HTTP/2 listener](../../endpoint/http2/) can offer a larger read while
uploads are active. Implement `Wire.read_batch` to append up to its byte
limit in one nonblocking operation. Return `.None` without consuming input
or modifying the buffer to use `read` instead. This is the default.
`read_body` remains a separate operation for HTTP/1 body intake.

## Read-only diagnostics

Wrap an attachment with [diagnostics.Observe](../diagnostics/). The observer
receives bounded, typed events for connection admission, channel activity,
protocol errors, overload and disconnection. It also samples socket queues
and local memberships. A graceful exit offers a final turn for observations
produced by the last sweep. A fatal I/O error can bypass that turn.

The [inspector example](../../../examples/inspector/) adds protected HTML,
JSON and Prometheus routes through ordinary HTTP workers. Without an
observer the listener installs no diagnostic routes or history.

## Frame ownership

An unfragmented inbound data or control frame now transfers the decoder's
payload directly to the receiving event. In the Blood 0.0.23
`bench_websocket_binary_frame` case, decoding a masked 16 KiB payload
fell from two allocations and 32,784 heap bytes to one allocation and
16,392 bytes. The JSON `bench_websocket_decode` case went from four
allocations to three. Both reported zero extra buffer copies. Fragmented
data still needs a separate assembly buffer.

For outbound data, both bundled transports call
[`Hub.write_next`](../#writing-to-a-custom-transport) to encode into their
own buffer while borrowing the queued packet. A WebSocket frame consumes
its queue reference once the complete frame is buffered. Long-poll GETs
write each message directly into the response envelope. A large broadcast
therefore needs one pending body across the owner before per-connection
framing. Each transport still owns its authorized outgoing bytes until
the write completes or the client disconnects.

## Add a negotiated protocol

[The HTTP/2 adapter](../../endpoint/http2/channels.blood) implements [Multiplex](multiplex.blood) for a TLS listener that also accepts WebSockets. The socket server owns each registered connection and the shared worker wake queue. The selected codec takes responsibility for stream framing and deadlines. It receives one step when a descriptor is ready, a deadline arrives or the owner needs to send data. A long poll shares the same origin checks and session state through the [stream interface](poll_stream.blood). Cancel its wait on stream reset and on connection release.

See the [combined listener](../../../examples/multiplex/README.md) for a complete example. A normal socket listener needs no HTTP/2 dependency.

## Observe presence

To observe public device changes on a fixed set of topics, implement
[`channels.PresenceHandler`](../#observe-public-metadata-on-the-server).
Wrap a peer attachment or `socket.Attachment.None` in
`socket.ObservePresence`. Use a serving entry point that accepts an
attachment, for example `socket.serve_bounded_guarded_using_on`.

```blood
provide { socket.Attachment.None } {
    provide { RecordActivity(book), socket.ObservePresence(config) } {
        socket.serve_bounded_guarded_using_on(listener, signals, options, workers)?
    }
}
```

`config` is a `channels.PresenceWatch` and `RecordActivity` is an
application layer. The [publisher example](../../../examples/publisher_chat/)
also wraps the observer in a publisher queue for ordinary HTTP workers.
The listener calls `init` after successful registration and drains the
journal after each inner turn. On graceful shutdown, it disconnects
remaining clients and drains any final changes before calling `stop`.
No observer runs unless provided.

To consume changes on another task, use
[`channels.EnqueuePresence(box)`](../PRESENCE_INBOX.md) in place of
`RecordActivity(book)`. Pass the inbox into the serving function by
reference. Its `stop` callback closes the inbox after final delivery.
