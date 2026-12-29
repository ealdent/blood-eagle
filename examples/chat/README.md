# Chat

This local example exposes Phoenix Socket v2 text and binary messages, grouped presence and two interchangeable transports. Display names are self-selected. There is no account authentication, history or persistent storage. The optional shared token demonstrates a connection check. Use disposable test data only.

```sh
blood build chat.main -o build/chat
python3 tests/chat/listener.py build/chat
python3 tests/chat/bench.py build/chat > build/chat.json
BLOOD_PORT=4130 build/chat
```

Use an existing Phoenix client with `new Phoenix.Socket("/socket", {params: {name: "ada"}})`. Join `room:books` after connecting. Push `"message"` with `{body: "Hi"}` for a room broadcast, `"typing"` for a broadcast to other subscribers, `"away"` to change presence status, `"reading"` to set a separate presence flag or `"echo"` with an ArrayBuffer for a binary reply. Push `"stop"` to end that join. `/health` serves a regular HTTP response alongside both transports.

`rooms.blood` maps connection query parameters to an identity, checks topic names, and constructs replies and broadcasts. `main.blood` chooses the regular HTTP routes and wires the [socket server](../../pkg/channels/socket). The server uses a bounded HTTP pool for ordinary routes. Inspect a room with `GET /rooms/books` and read the current number of lookups from `X-Room-Lookups` on `/health`. `POST /echo` returns the decoded request body and exposes the raw trailer length in `X-Trailer-Bytes`.

| Setting | Default | Purpose |
| --- | ---: | --- |
| `BLOOD_NAMED_SOCKETS` | 0 | Enable the default socket and a separate path with a reader name |
| `BLOOD_CONNECT_INFO` | 0 | Select custom metadata and WebSocket protocols at 1, also require a subprotocol at 2 |
| `BLOOD_LEGACY_JSON` | 0 | 1 accepts `vsn=1.0.0` on both transports, 2 also requests a channel rejoin on binary broadcasts |
| `BLOOD_CHAT_CODEC` | 0 | Set to 1 for the compact protocol or 2 for compact with recovery on oversized public binary broadcasts |
| `BLOOD_CODEC_REQUIREMENT` | unset | Additional application versions, requires the compact protocol |
| `BLOOD_V1_REQUIREMENT` | unset | Additional legacy versions, requires `BLOOD_LEGACY_JSON` set to 1 or 2 |
| `BLOOD_V2_REQUIREMENT` | unset | Additional compatible V2 versions |
| `BLOOD_SOCKET_ORIGIN` | unset | Exact trusted browser origin |
| `BLOOD_READER_ORIGIN` | unset | Separate exact origin required on reader mounts when named sockets are enabled |
| `BLOOD_SOCKET_SUBDOMAINS` | unset | Trusted parent origin and all subdomains, with matching scheme and port |
| `BLOOD_SOCKET_TOKEN` | empty | Optional ephemeral value required from the client’s `authToken` option |
| `BLOOD_JSON_VALUES` | unlimited | Maximum structural values in one JSON text frame |
| `BLOOD_POLL_JSON_VALUES` | unlimited | Total JSON value allowance for one long-poll POST |
| `BLOOD_DEFLATE` | 0 | WebSocket compression. 1 enables both directions, 2 accepts compressed input only and 3 disables broadcast frame reuse while keeping compression |
| `BLOOD_DRAIN_MS` | 1000 | Listener shutdown deadline in milliseconds |
| `BLOOD_WS_DRAIN_BATCH` | 0 | Number of WebSockets to close per group, zero closes all immediately |
| `BLOOD_WS_DRAIN_INTERVAL_MS` | 200 | Requested delay in milliseconds between close groups |
| `BLOOD_WEBSOCKET_BATCH` | 8 | Queued WebSocket frames per write, 1 through 64 |
| `BLOOD_WS_CONTROLS` | 0 | Enable the example control callback at 1 |
| `BLOOD_WS_PING_MS` | 0 | Start probing after this much silence in milliseconds, zero disables probes |
| `BLOOD_WS_PONG_MS` | 10000 | Maximum time in milliseconds to return the matching Pong |
| `BLOOD_WS_FRAME_BYTES` | message limit | Incoming payload bytes per WebSocket data frame, 1 through 65,536 |
| `BLOOD_FRAGMENTS` | 128 | Maximum data frames per message |
| `BLOOD_FRAGMENT_MS` | 15000 | Maximum time to finish a fragmented message |
| `BLOOD_POLL_SESSIONS` | 1024 | Long-poll session admission limit |
| `BLOOD_POLL_RECEIVE_IDLE_MS` | unset | Require a new GET within this many milliseconds, above the 1,000 ms wait. By default both GET and POST renew the session. |
| `BLOOD_POLL_BATCH` | 100 | Frames per long-poll POST |
| `BLOOD_POLL_DISPATCH` | unset | [Frames per turn](../../pkg/channels/socket/#sharing-a-listener-during-a-large-post) for a large validated POST |
| `BLOOD_POLL_PENDING_BYTES` | 524,288 | Aggregate wire or normalized bytes in staged batches. Requires `BLOOD_POLL_DISPATCH`. |
| `BLOOD_POLL_PENDING_JSON_VALUES` | unlimited | Aggregate JSON values in staged batches. Requires `BLOOD_POLL_DISPATCH`. |
| `BLOOD_POLL_REPLY_PACKETS` | unlimited | Whole messages per GET response, 1 through 65,536 |
| `BLOOD_POLL_REPLY_BYTES` | unlimited | Encoded JSON body bytes per GET response, 128 through 16,777,216 |
| `BLOOD_POLL_SHARED_BYTES` | 0 | Bytes of [shared poll fragments](../../pkg/channels/socket/#reusing-long-poll-broadcast-output) per listener pass, 256 through 1,048,576 when enabled |
| `BLOOD_PORT` | 4130 | Local port |
| `BLOOD_DELAY_MS` | 0 | Simulated room lookup delay, 0 through 10000 ms |
| `BLOOD_MAX_IN_FLIGHT` | 32 | HTTP admission budget, 1 through 65536 |
| `BLOOD_HTTP_REQUESTS` | 1000 | Maximum requests on a persistent connection |
| `BLOOD_HTTP_KEEPALIVE_MS` | 15000 | Wait for the next HTTP request |
| `BLOOD_HTTP_BODY_MS` | 15000 | Wait for an incomplete request body |
| `BLOOD_RESPONSE_MS` | 15000 | HTTP reply deadline, 1 through 60000 ms |

## Shared broadcasts

A normal join receives public `message` and binary `attachment` events
from the room. Attachments are limited to 16 KiB. Both events return
a private acknowledgement to the sender. To exercise per-reader delivery
use the [join policy](presentation.blood) in a Phoenix client.

```js
const room = socket.channel("room:books", {delivery: "tagged"})
room.on("tagged", data => console.log(data))
room.join()
```

A tagged text post carries `{reader, post}`. A tagged attachment keeps its
bytes. Both use the reader's join reference. A `muted` reader skips these
two events. Both modes retain Presence and receive `typing` notices from
other participants. Omit `delivery` for ordinary broadcasts. Unknown
modes reject the join. The client chooses a display preference here,
so use application authorization separately for any private data.

```sh
blood build chat.main --release -o build/chat
python3 tests/chat/poll_fanout.py build/chat
python3 tests/chat/poll_fanout.py build/chat --samples 100 --rounds 3 > build/fanout.json
```

The [wire checks](../../tests/chat/poll_fanout.py) mix V1, V2 and
application readers with a WebSocket sender. Timed runs start a fresh
process for each setting and alternate the order of the disabled and
64 KiB configurations. Each round issues a GET per reader before sending
one event. It waits for the sender's reply and echo and validates every
response. The JSON records wall time, response body bytes and, on Linux,
the main server thread's CPU time and process memory before warm-up
and after timing. The mixed case alternates application and V2 readers
on the same binary broadcast, starting with the application codec.
See [measured CPU time, latency and memory](../../bench/results/7a079c9/)
for 1, 8 and 32 waiting readers.

## Optional application protocol

Run `BLOOD_CHAT_CODEC=1 build/chat` and request `vsn=3.0.0` to exercise
the [example codec](compact.blood). This version belongs to the example,
not to Phoenix. The same rooms still accept V2 and optional legacy JSON.
Send each message as a compact JSON object with `j` and `r` references,
`t` for the topic, `e` for the event and `p` as an object or a base64
string for binary data. A reply adds `s` for status. The client supplies
`encode` and `decode` to Phoenix.Socket. For long polling, supply the
[transport adapter](../../tests/chat/custom.mjs) too.

`BLOOD_CHAT_CODEC=2 build/chat` chooses the same format with a
[4 KiB binary broadcast limit](compact.blood). Send an 8 KiB attachment
from a V2 channel. V2 clients and private replacements can receive it.
Ordinary compact readers instead get `phx_error` and automatically
rejoin on the same transport. Other joined rooms stay live. The
[rejoin policy](../../pkg/channels/#recovering-a-failed-broadcast)
sends no replay. A client must refresh any application data it missed.
The [browser test](../../tests/chat/custom.mjs) checks fresh Presence
references after recovery and sends a command on each unaffected room.

The [version configuration](versions.blood) accepts optional
[semantic version rules](../../pkg/channels/socket/#additional-serializer-versions).
For example, `BLOOD_CHAT_CODEC=1 BLOOD_CODEC_REQUIREMENT='~3.0.0' build/chat`
accepts the same format from a client sending `vsn=3.0.24`. Exact versions
keep their meaning. Additional versions are tried in application, legacy,
then V2 order. The reader mount still requires V2.

Prefix any of the three requirements with `phoenix:` to use the
[Elixir comparison rules](../../pkg/channels/socket/#additional-serializer-versions)
from an existing Phoenix endpoint. For example, the following command
accepts later V2 patches and V2 clients from 2.1.3 through the 2.1 series.
The same rules apply to WebSocket upgrades and every poll.

```sh
BLOOD_V2_REQUIREMENT='phoenix:~> 2.0.0 or ~> 2.1.3' build/chat
```

After installing the pinned browser test dependencies, run
`python3 tests/chat/custom.py build/chat`. It checks negotiation, mixed
rooms, Presence, binary echo, malformed batches and poll page limits.
The browser repeats the mixed-format run with ranged V2 and application
versions on both transports. Use `blood bench examples/chat -k vsn_ --frozen --json`
to compare default selection, an exact match with eight installed rules,
the first and last matching rules, and an unsupported version. The
Phoenix fixtures use eight compound rules with an explicit exclusion.
Measurements start after query decoding and rule compilation.

On Blood 0.0.25 all eight stable-version fixtures reported zero
heap allocations and zero buffer copies per selection. This excludes
parsing a request and compiling the requirements. Build metadata and
prerelease suffixes can cost more. Repeat the allocation check with

```sh
blood bench examples/chat -k vsn_ --frozen --samples 3 --warmup-ms 1 --min-ms 1 --json > build/versions.json
python3 tests/chat/allocations.py --versions build/versions.json
```

## Verification

To spread WebSocket reconnects during a rolling restart, set
`BLOOD_WS_DRAIN_BATCH` to a positive group size. The listener shortens
the delay when necessary to fit the [shutdown budget](../../pkg/channels/socket/#staggering-websocket-shutdown).
Run `python3 tests/chat/drain.py build/chat` to check the close groups,
a parked long poll, an active HTTP worker and a second stop signal.

The standard-library Python test opens real sockets. It covers origin checks, framing, cross-connection presence, text and binary delivery, rejoin, stale messages, long-poll, limits and SIGTERM. The mixed test fills both HTTP slots with slow lookups, confirms another request receives 503, and observes socket and long-poll joins before either lookup finishes. A separate test verifies 504 and discarding a late response. The [persistent connection checks](../../tests/chat/persistent.py) exercise request ordering, chunked uploads, explicit shutdown and switching from HTTP to the socket transports. The benchmark compares new and reused HTTP connections and emits raw per-roundtrip nanoseconds, median, p95 and throughput. It includes the Python client and checks every reply. On Linux it also reports average server main-thread CPU microseconds per operation from the child process’s scheduler counters. This excludes background worker threads. Heartbeat samples vary the number of parked connections. Broadcast samples vary fan-out and finish after every client reads the message.

The browser check launches a separate chat process with its own port and a random, disposable token passed through the Phoenix client’s `authToken` function. The [Phoenix 1.8.19 client](https://github.com/phoenixframework/phoenix/blob/v1.8.19/priv/static/phoenix.js) and Playwright are locked test-only dependencies.

Two further runs enable [legacy JSON](../../pkg/channels/socket/#legacy-json)
and serve four unmodified clients on one port. The test uses the pinned
[Phoenix 1.2.1 client](https://github.com/phoenixframework/phoenix/blob/v1.2.1/web/static/js/phoenix.js)
and Phoenix 1.8.19 with both WebSocket and long-poll transports. They
exchange chat messages and synchronize presence, updates and a departure.
An 8 KiB attachment reaches both modern clients. With `BLOOD_LEGACY_JSON=1`
legacy readers skip it. With `BLOOD_LEGACY_JSON=2` those readers receive
`phx_error` and automatically rejoin on the same transport. Both runs
check agreement on Presence references and delivery of a later text post.
The older client has no `authToken` option, so this separate fixture uses
disposable names without the optional token check.

```sh
npm --prefix tests/chat ci --ignore-scripts
CHROMIUM_PATH=/usr/bin/chromium python3 tests/chat/browser.py build/chat
```

## WebSocket controls

For the [control example](rooms.blood), set `BLOOD_WS_CONTROLS=1`.
A Ping or unsolicited Pong containing exactly `close` requests a 1008
close on its own socket. A Ping still receives its Pong first. To
[detect idle failures](../../pkg/channels/socket/#websocket-controls-and-idle-probes),
set `BLOOD_WS_PING_MS=20000 BLOOD_WS_PONG_MS=10000`. These values
must total at most 60 seconds. The two features work independently.

```sh
python3 tests/chat/controls.py build/chat
python3 tests/chat/controls_bench.py build/chat-before build/chat-after > build/controls.json
```

Use matched release builds on an otherwise idle Linux host. The driver
alternates the order of the earlier build, the new default, controls
only and controls with a 45-second probe delay. The active comparison
warms 256 connected sockets and measures client Ping and Phoenix heartbeat
round trips on one. The memory columns report changes from server startup
to the warmed group in KiB. These include all process allocations.
A separate run answers five actual probes per socket across 64 idle
sockets and verifies every final heartbeat. The measured intervals include
loopback delivery and client scheduling. The CPU total covers handling the
probe replies and the final heartbeats. The [matched releases](../../bench/results/204ad36/)
show interval jitter, startup memory growth and the variation across passes.

## WebSocket buffer retention

Run the [Linux probe](../../tests/chat/retention.py) against a compiled
chat listener. It opens separate rooms for 128 clients, sends a heartbeat
on each, echoes one binary packet per connection in sequence, pauses
1.5 seconds and verifies all the heartbeats again. It samples the
server's resident and private dirty memory from `/proc/PID/smaps_rollup`
at each step. The delta compares private dirty pages after resumed
heartbeats to the warm connections before the burst.

```sh
blood build chat.main --dev -o build/chat
python3 tests/chat/retention.py build/chat --bytes 512
python3 tests/chat/retention.py build/chat --bytes 61440
python3 tests/chat/retention.py build/chat --bytes 65500
```

In matching Linux runs built with Blood 0.0.25, keeping each connection's
largest empty buffers charged about 129 KiB per socket after the large
echoes. [Reusing empty buffers on the owner](../../pkg/channels/socket/#idle-websocket-memory)
kept the additional memory near 256 KiB for the entire listener.

| Payload bytes | Earlier delta | Reuse delta |
| ---: | ---: | ---: |
| 512 | 132 KiB | 132 KiB |
| 61,440 | 16,516 KiB | 256 KiB |
| 65,500 | 16,516 KiB | 256 KiB |

These process measurements include allocator behavior. The workload
has one message in flight and measures neither simultaneous peak memory
nor throughput. Add `--samples 250` for a separate repeated-echo timing on
one connection after the memory samples. The driver prepares masks before
timing and checks every received byte. Two [paired release runs](../../bench/results/78640ff/)
confirmed the retained memory reduction across 28 large-message pairs.
The CPU and latency differences varied with the run.

## Browser origin settings

By default this cleartext demo accepts requests with no Origin, or with
a same-host HTTP or HTTPS origin. Set `BLOOD_SOCKET_ORIGIN` to a canonical
origin such as `https://books.example`. Set `BLOOD_SOCKET_SUBDOMAINS` only
when every subdomain of a DNS parent is trusted. Either setting selects
[explicit origin checks](../../pkg/channels/socket/#browser-origins)
and requires an Origin on every socket request. The two settings combine.
Same-origin browsers may omit Origin on GET, so leave both unset to run
the supplied browser tests. Authentication remains independent.

To compare exact and subdomain checks, run
`python3 tests/chat/mount_bench.py build/chat --origins --samples 100`.
Each phase uses the same request Origin and literal socket path. The
measurements cover an upgrade and close, a long-poll heartbeat and
an ordinary keep-alive health check. The second pair reverses the
order of the policies.

## Connection metadata

With `BLOOD_CONNECT_INFO=1`, the example prefers `books.v2` to
`phoenix` when both appear in the WebSocket offer. The application
requires `X-Reader` to equal the display name for `books.v2`. If supplied
on another connection, the field must also agree with that display name.
These are self-selected values. Use a separate authentication policy.

The listener also makes `traceparent` and `tracestate` available to the
connection callback. The three extra names and values share a 128-byte
budget. `BLOOD_CONNECT_INFO=2` requires a matching offer on every upgrade.
Run `python3 tests/chat/metadata.py build/chat` to exercise selection,
credential handling and [metadata limits](../../pkg/channels/socket/#websocket-subprotocols-and-private-headers).

## Named paths

With `BLOOD_NAMED_SOCKETS=1`, connect with
`new Phoenix.Socket("/readers/ada/socket")`. The
[named path table](../../pkg/channels/socket/#named-socket-paths) supplies
`ada` separately from query parameters. The application rejects a
conflicting `name` in the query. Display names remain self-selected.
The original `/socket` clients and named clients share rooms. The reader
path always uses V2 and uncompressed frames. Enabling `BLOOD_DEFLATE`
or `BLOOD_LEGACY_JSON` with named sockets affects only `/socket`.
A shared message can still reach a compressed subscriber on that path.

The [reader setup](rooms.blood) allows two channels per connection.
`/socket` keeps the hub's default of 32. The [browser test](../../tests/chat/phoenix.mjs)
tries a third reader room on both transports. The client receives
`too many channels joined`, can still post to the first room, then
automatically joins the third after leaving the first. Check the
[admission rules](../../pkg/channels/#per-connection-channel-limits)
before choosing an allowance for a real application.

Measure connection setup separately from route matching and HTTP.

```sh
blood bench examples/chat -k reader_connections --samples 5 --min-ms 15 --warmup-ms 10 --json --frozen
```

The [fixture](bench_connections.blood) admits 512 readers to a fresh hub
per iteration, reusing one parsed request. On Blood 0.0.25 x86-64 Linux,
applying the reader limit raised cumulative heap allocations from 518,084
to 537,388 bytes per iteration (+3.7%). Both builds made 25 allocations
and zero buffer copies. The owner stores one extra 64-bit limit per peer,
including peers that use the hub default. The counters include growing the
peer table and temporary storage, so the difference is not a live memory
estimate. To reproduce, copy the same fixture into revisions `56b484ca`
and `367fca96`, then run the command in each checkout. Other builds shared
the machine, so this comparison covers allocation counts and bytes only.

Set `BLOOD_READER_ORIGIN=https://desk.example` alongside
`BLOOD_NAMED_SOCKETS=1` to replace the listener origin policy only on
`/readers/{reader}/socket`. The example then requires that exact Origin
for a reader upgrade, preflight and every long-poll request. The original
`/socket` keeps the listener policy. A reader origin configured without
named sockets fails startup.

```sh
python3 tests/chat/mounts.py build/chat
python3 tests/chat/mount_bench.py build/chat --samples 100 > build/chat-mounts.json
python3 tests/chat/mount_bench.py build/chat --mount-origins --samples 100 > build/chat-origins.json
```

The wire check verifies both transports, token binding and mixed-room
broadcasts. The benchmark compares ordinary keep-alive requests, a fresh
WebSocket upgrade and close, and a heartbeat over a persistent long-poll
connection. It runs the same executable with literal comparisons and with
the compiled table. Both the fixed and captured routes are exercised.
The second command using `--mount-origins` keeps both mounts enabled and
compares inherited and mount-specific rules using the same exact origin.

## Measure JSON decoding and channel lifetimes

`BLOOD_CHAT_PROFILE=1` runs the [local Blood profile](profile.blood)
and exits without opening a listening socket. Each JSON line contains
one Blood benchmark report, including per-operation allocation counts,
heap bytes, sample times and a checksum.

```sh
blood build chat.main --release -o build/chat-release
BLOOD_CHAT_PROFILE=1 build/chat-release > build/chat-cost.jsonl
python3 tests/chat/allocations.py --chat build/chat-cost.jsonl
```

The four V2 inputs are a heartbeat, a small review, 16 KiB of text
and 128 nested records. They include decoding the complete Phoenix
envelope. The next three cases each join and leave a topic on one
existing connection and drain the join reply, leave reply and close.
They compare no private setup, a 16-byte string and a 1,500-byte string.
All three exclude connection admission, encoding the private setup and
network I/O. The final two rows repeat the unassigned case after registering
the example codec. One keeps V2 and the other selects the new version.
The [allocation check](../../tests/chat/allocations.py)
compares assigned sockets with the unassigned baseline in the same run.
On a local Linux x86-64 release run with Blood 0.0.25, one join and leave
used three allocations and 408 cumulative heap bytes for V2 whether or
not the codec was configured. Selecting the example used five allocations
and 376 bytes. The decoder takes two separate copies of the JSON bodies
and the encoder reserves smaller output buffers. This measures the small
empty-object fixture. Large bodies can make the extra copies more costly.
It enforces separate bounds on the decoder cases and imposes no timing
thresholds. Use an idle host and the same build settings to compare times.

On Blood 0.0.25 for Linux x86-64, joining and leaving with the
1,500-byte private string dropped from 15 allocations and 4,360 heap
bytes to 13 allocations and 1,272 bytes. This matches the unassigned
case. The decoder used no heap for the heartbeat, two allocations
(368 bytes) for the review, three (16,760 bytes) for the text and 392
(75,080 bytes) for the nested records. These decoder allocation counts
were unchanged when we removed the initial payload scan.

## Measure JSON value limits

```sh
python3 tests/chat/values.py build/chat
python3 tests/chat/value_bench.py build/chat --samples 100 > build/chat-values.json
```

The wire check verifies [JSON limits](../../pkg/channels/#limiting-json-input)
for plain, compressed and legacy messages. It checks that a rejected
long-poll batch delivers none of its frames and that a binary echo can
share a batch with text frames using the full JSON allowance.

The benchmark compares uncounted and pre-counted JSON heartbeats with
24 and 12,008 values over a persistent connection. Success samples include
a POST and the corresponding GET. The separate rejection case has a
limit of 64 values and times only the failed POST. Compare it separately.

## Measure WebSocket compression

[WebSocket compression](../../pkg/channels/socket/#websocket-compression)
is opt-in. Leave it off when messages can combine secrets with text chosen
by a client. The following commands exercise a disposable local server.

```sh
python3 tests/chat/deflate.py build/chat
BLOOD_DEFLATE=1 python3 tests/chat/browser.py build/chat
python3 tests/chat/deflate_bench.py build/chat --samples 200 > build/deflate.json
python3 tests/chat/deflate_fanout.py build/chat --samples 100 > build/deflate-fanout.json
```

The first check uses Python zlib as an independent peer for fragmented
and complete streams, regular and compressed recipients of the same
broadcast, malformed input, expansion limits and receive-only mode.
The browser check uses the pinned Phoenix client and Chromium's native
WebSocket extension with a long-poll peer.

The benchmark varies small, repetitive and incompressible binary echoes,
using separate runs for plain, receive-only and two-way compression,
then reversing the order. Requests are encoded and masked before timing.
Each round trip includes reading, inflating and checking the reply on the
client. Wire payload counts exclude frame and transport headers.
Server main-thread CPU cost uses Linux scheduler counters when available.

The fanout check sends the same uncompressed request to a room with 1, 8
or 32 subscribers and checks every reply and broadcast. It compares plain
frames, one compression per recipient and reuse of an already compressed
broadcast for clients ready in the same poll turn. The last two cases
should transmit the same number of bytes. Compare server CPU separately
from loopback elapsed time, which includes the client's decompression
and validation for every recipient.

## Compare queued WebSocket writes

The sender in this test receives a correlated reply and a broadcast for
each message. A single client submits bursts of 1, 4 and 16 messages.
Every reply and broadcast is parsed and checked in order. The same
executable runs with write limits of 1, 8, 8 and 1 to reduce run-order bias.

```sh
python3 tests/chat/batch_bench.py build/chat --samples 250 >build/chat-writes.json
```

On Linux, add `--count-writes` with `strace` installed for a separate
system-call count. That pass counts server `sendto` calls during startup,
the health probe, upgrade, join and up to 32 four-message bursts. It records
only aggregate call counts. No traced runs contribute latency samples.

In one Blood 0.0.23 Linux release run, 32 four-message bursts produced
260 server `sendto` calls at limit 1 and 35 at limit 8, including startup
and join. Across two 180-sample runs per setting the four-message median
fell from 88–92 µs to 46–48 µs. Concurrent builds made tail latencies
unstable. The system-call count explains the choice of eight without
implying a portable latency guarantee.

## Measure long-poll retirement

```sh
python3 tests/chat/poll_sessions.py build/chat --samples 100 > build/chat-sessions.json
```

The [driver](../../tests/chat/poll_sessions.py) holds 0, 64, 512 or
1,023 independent long-poll sessions while filling one more session's
128-packet mailbox. It times only the next heartbeat POST, which
overflows the queue and retires the session. The driver checks the stale
token after each sample and verifies all parked sessions still work at
the end. The timed path includes HTTP, channel dispatch and cleanup on
one loopback connection. Main-thread CPU comes from Linux scheduler
counters when available.

The regular listener suite also fills two joined sessions in both
orders. One overflow generates a Presence departure that overflows the
other peer. An observer must see both departures, both session slots must
be immediately reusable and neither old token may resume.

## Measure interleaved POSTs and heartbeats

[Release measurements](../../bench/results/c05ebe5/) compare the default
with 16 events per turn. In a room with 32 readers, a 100-event POST
left a separate WebSocket waiting a median of 265 µs for a heartbeat.
Pacing reduced this to 130 µs and raised listener CPU by 23% for the
request pair. Short POSTs still run inline.

Build the example in release mode. Run both settings against the same
binary. Use `--baseline path/to/older-chat` for a third comparison.

```sh
python3 tests/chat/dispatch_bench.py build/chat --quota 16 --samples 100 >build/chat-dispatch.json
BLOOD_NO_VERDICT_CACHE=1 blood test pkg/channels/socket --show-output -k 'staging 100 poll frames'
```

The benchmark sends one or 100 typing events from a long-poll session,
then sends a heartbeat on a separate WebSocket. It checks every fanout
delivery after the timed phase. `heartbeat` measures the independent
socket's round trip. `both_replies` starts before posting and ends once
both replies arrive. `frames_per_second` counts input frames over that
second interval. `heartbeat_before_ack` counts replies observed before
the POST response became readable. Pairs alternate the order to reduce
sensitivity to changes in system load.

The socket test compares heap allocation for validating a whole batch
with the cost of reserving it on a fresh owner. The staged path reuses
the same vector and decoded messages. The test allows an additional
4 KiB for admission and the owner's first map allocation.

The fixture measures cumulative heap allocations on the owner thread
from validation through admission. Here are Linux native Blood 0.0.25
results for 100 frames. After four valid lines, the decoder reserves
the remaining slots. Each validated frame stores the envelope, a JSON
or binary body, and its admission limits. The owner attaches current
private socket and membership state only when dispatching that frame.

| Payload in each frame | Input bytes | Original staged bytes | Reserved staged bytes | Reserved and compact staged bytes |
| --- | ---: | ---: | ---: | ---: |
| Empty object | 4,189 | 101,448 | 42,440 | 23,016 |
| 128 numbers | 30,589 | 1,653,448 | 1,594,440 | 1,575,016 |

Reservation alone reduced the retained slots from 50,176 to 39,200 bytes.
Keeping owner state out of the slots reduced them to 20,800 bytes. In both
cases the compact path spent 1,176 bytes on admission after validation.
With `BLOOD_POLL_PENDING_JSON_VALUES=16384`, exact counting charged 600
values for empty objects and 13,600 for the numeric payloads. The extra
scan incurred no additional heap allocation in either fixture. The test
charges all allocations during the operation, including temporary storage.
Use `BLOOD_POLL_JSON_VALUES` to bound dense input during validation and
`BLOOD_POLL_PENDING_JSON_VALUES` to bound it across parked requests.
The reservation skips excess lines, short batches and unusually short
lines. Every frame still passes the normal validation path.

## Measure long-poll batches

```sh
python3 tests/chat/poll_bench.py build/chat --samples 200 >build/chat-poll.json
python3 tests/chat/poll_bench.py build/chat --samples 200 --page-bytes 1024 >build/chat-pages.json
python3 tests/chat/poll_bench.py build/chat --samples 200 --page-packets 8 >build/chat-packets.json
```

The client sends 1, 16 or 48 newline-delimited JSON messages per POST,
then receives every reply and broadcast on the same HTTP connection.
It checks the first full exchange and compares the bytes of every page
on each repeat. Timings cover the POST and all GETs. With 48 messages,
the 96 replies and broadcasts took one 8,214-byte page at the defaults.
A [1,024-byte limit](../../pkg/channels/socket/#bounding-a-long-poll-reply)
took nine pages with a largest body of 1,008 bytes. An eight-packet limit
took twelve pages with a largest body of 750 bytes.

Each batch retains the
decoded messages until every line has passed validation, bounded by the
HTTP body, per-message and frame-count limits. Structured JSON in memory
can occupy more space than the encoded strings.

For an allocation comparison, run
`blood bench bench/layers -k longpoll_batch --samples 7 --min-ms 20 --json`.
This isolates 16 heartbeat envelopes with nested JSON, application dispatch
and one response body. A Blood 0.0.23 Linux release run measured 100 heap
allocations and 25,120 bytes per batch. An equivalent local harness around
the earlier parse-twice and per-packet string path measured 253 allocations
and 49,120 bytes. Those counts exclude HTTP parsing. Concurrent builds
made wall-clock comparisons unreliable. This is why the listener keeps
one prepared batch and writes outbound strings and base64 directly into
the response buffer.

## Recover just one room

Send `"recover"` with an empty object to exercise a
[recoverable channel error](../../pkg/channels/#close-or-recover-one-channel).
The example acknowledges the request, ends this join and emits
`phx_error`. A Phoenix client normally rejoins, receiving a new presence
reference. A parallel room on the same connection stays joined. The
`"stop"` event sends `phx_close` for an intentional channel exit.

The browser suite checks automatic rejoin with both client generations
on WebSocket and long polling. The current client also checks that an
unrelated membership retains its original reference.
