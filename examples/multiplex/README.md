# Concurrent requests on one connection

This [HTTP/2 example](../../pkg/endpoint/http2/README.md) uses two workers, two total admission slots and an inline health check. The first two commands build and run a cleartext listener on loopback. Use an HTTP/2-capable client with prior knowledge.

```sh
blood build multiplex.main -o build/multiplex
build/multiplex
# In a second terminal
curl --http2-prior-knowledge 'http://127.0.0.1:4150/api/books/42?edition=2'
```

Pass a temporary localhost certificate and its matching PEM key as positional arguments to use TLS 1.3 with HTTP/2. The key and certificate must be test data. Set `BLOOD_PORT` to change the port and `BLOOD_RESPONSE_MS` to set the worker response deadline in milliseconds.

Passing only `--channels` starts a plain
[HTTP/1.1 and Phoenix socket listener](../../pkg/endpoint/channelhttp/).
It uses the same admission choices as the negotiated listener. With
linked reads, the health route exposes `X-Started` to distinguish an actual
new delay from the brief overlap of the waiting and stopped counters.

```sh
build/multiplex --channels
# Or exercise both worker modes against disposable listeners.
python3 tests/chat/plain_http.py build/multiplex
python3 tests/chat/linked_http.py build/multiplex
```

Set `BLOOD_LINKED=on` to let a disconnected read release a waiting
worker early. This also works with `--negotiate`, `--channels` and
`BLOOD_STREAMS=on`. The [delay handler](linked.blood) watches its own
request while waiting. `/health` reports live waits in `X-Waiting` and
the count stopped early in `X-Stopped`. In this mode, a half-close can
signal departure for an HTTP/1.1 read. Writes retain their usual policy.
Run `node tests/http2/linked.mjs build/multiplex` to check stream resets,
peer departure, mixed-protocol saturation and deadline recovery.

The [paired measurements](../../bench/results/48dc6de/) compare this
mode with ordinary workers. During setup the driver enables
`BLOOD_WAIT_PROBE=on` on the ordinary buffered listener to observe the
active handler count. It disables this counter for the throughput runs.

To accept HTTP/1.1 and HTTP/2 on the same TLS listener, add `--negotiate`. Replace these paths with a local test identity. Either protocol uses the same book handler and the same two workers.

```sh
build/multiplex localhost.pem localhost-key.pem --negotiate
# In a second terminal
curl --cacert localhost.pem --http1.1 'https://localhost:4150/api/books/42'
curl --cacert localhost.pem --http2 'https://localhost:4150/api/books/42'
```

The independent Node 24 client opens its own listeners. It creates temporary test keys with OpenSSL, validates the server certificate and negotiates HTTP/2. No JavaScript dependency is required by the server.

```sh
node tests/http2/listener.mjs build/multiplex
node tests/http2/bench.mjs build/multiplex 100 --negotiate
```

The first command checks headers, status, HEAD, cookies, binary flow control, body limits, simultaneous streams, overload, cancellation, reconnection, deadlines and graceful drain. The second warms each connection with ten pairs, starts a 20 ms request followed by a fast lookup and records when each full response arrives. With `--negotiate` it repeats the paired test on two connections sharing a TLS port, alternating which HTTP version gets the slow request. The JSON includes completion order and client-visible latencies, including Node, loopback and scheduling overhead.

## Compare shared and reserved capacity

[The admission example](admission.blood) partitions delay requests by
their numeric duration. Start a server with one of these `BLOOD_LINKED`
values. The default `off` keeps the original untracked pair of workers.

| Mode | Workers and admission | What to try |
| --- | --- | --- |
| `on` | Two tracked workers, two slots | Two long delays fill the listener |
| `keyed` | Two workers, four slots | Two matching delays occupy one worker and one waiting slot. A third gets 503 |
| `reserved` | Two delay workers and four delay slots, one separate worker and slot | Four delays leave capacity for a book lookup |
| `payload` | Two workers, four slots and an 8 KiB [payload budget](../../pkg/endpoint/#limit-admitted-body-bytes) | Two 4 KiB POSTs to the same delay leave a worker available for a GET |
| `both` | The same reservation, with a per-duration queue | Two distinct delay values can run while a book lookup uses the separate worker |

Every slot counts queued work, running handlers and replies awaiting
collection. A reservation also keeps ordinary work from borrowing idle
delay workers. Requests to `/health` run inline and report the active
waits and interrupted handlers. The checks exercise downloads alongside
saturation and verify both HTTP versions share these limits.

The `payload` mode adds `POST /delay/{ms}` for testing. This mode opts
into `DisconnectPolicy.All` so a stream reset can cancel a waiting
POST. The delay handler writes nothing. Keep the default read-only
policy for applications whose writes must finish after a disconnect.
While requests are running or waiting, read `X-Held-Bytes` and
`X-Body-Refusals` from `/health`. The budget also applies to `/echo`.
Use the route's `max_body` setting to cap a single upload before admission.

```sh
node tests/http2/lanes.mjs build/multiplex
BLOOD_LINKED=both build/multiplex
```

## One port for the API and live channels

The optional `--channels` listener also serves the [chat example](../chat/rooms.blood). Use only local test data. Any visitor can choose a display name. Start the server with a temporary localhost certificate and matching private key.

```sh
build/multiplex localhost.pem localhost-key.pem --channels
```

The room endpoints are `/socket/websocket` and `/socket/longpoll`. WebSocket uses an HTTP/1.1 upgrade and long polling can use either protocol. The [combined checks](../../tests/http2/channels.mjs) create a temporary identity and start an isolated process. The browser test trusts only the temporary key for this run. It connects the published Phoenix client over both transports, verifies HTTP/2 poll requests and checks cross-transport presence and messages.

```sh
node tests/http2/channels.mjs build/multiplex
npm ci --prefix tests/chat --ignore-scripts
CHROMIUM_PATH=/usr/bin/chromium node tests/http2/channels.mjs build/multiplex --browser
```

## Keep unfinished HTTP/2 uploads bounded

Set `BLOOD_H2_PENDING_BYTES=1048576` to let all HTTP/2 connections
share 1 MiB of [pending upload space](../../pkg/endpoint/http2/#limit-pending-http2-request-bytes).
Choose zero for the default per-connection limits or a value of at
least 1 MiB. This covers payloads being received. The `payload` mode
above separately bounds requests admitted to the worker queue.
The HTTP/1.1 input path retains its existing limits on a mixed port.

`node tests/http2/listener.mjs build/multiplex` exercises both listeners,
with and without channels, including stream resets and lost connections.

## Compare the listeners under load

Use an optimized build and an idle host. The server and driver share CPU time. Both drivers validate every response. The commands start and stop their own local listeners.

```sh
blood build multiplex.main -o build/multiplex
node tests/http2/bench.mjs build/multiplex 100 --compare
node tests/http2/load.mjs build/multiplex 1200 4 250
```

[The pair driver](../../tests/http2/bench.mjs) starts a delayed and a fast request together. Both latencies begin at the first submission. The comparison adds both negotiated listeners, including two streams on one TLS connection and a pair of separate TLS connections in both HTTP version orders.

[The sustained driver](../../tests/http2/load.mjs) keeps one TLS connection open per sample. It compares the HTTP/2-only listener, negotiated HTTP, the combined channel listener, and that same listener with a continuous stream of Phoenix heartbeats. Each heartbeat pairs a waiting GET with a POST on a different stream. Its round trip includes both replies. Application throughput and latency exclude the two heartbeat streams. Server CPU time includes the entire load on Linux.

The three workloads use eight inline health clients, two clients running worker lookups, or one delayed client and one worker lookup. Each client waits for its own response before sending another request. Fast clients can finish many more requests, so inspect each path separately. Arguments after the binary set measured milliseconds, rounds and warmup milliseconds. Each round rotates the adapter order. The last outstanding requests remain in the elapsed time.

[The mixed-traffic benchmark](../../bench/results/00ea52f/) compares this same binary with and without a continuous Phoenix long-poll client on one TLS connection.

```sh
node tests/http2/load.mjs build/multiplex 1200 4 250
node tests/http2/bench.mjs build/multiplex 100 --compare
```

`BLOOD_BODY_MS` sets the absolute input deadline for each HTTP/1.1 request and HTTP/2 stream after the head arrives (1 to 600,000 milliseconds, default 15,000). The [body tests](../../tests/http2/bodies.mjs) leave an upload incomplete while checking unrelated requests. The example accepts `BLOOD_RESPONSE_BYTES` (512 to 4,194,304, default 1 MiB), `BLOOD_IDLE_MS` (1 to 600,000, default 30,000) and `BLOOD_HTTP1_REQUESTS` (1 to 100,000, default 1,000). The shared listener also respects any smaller socket limits. For example, a 350 ms HTTP/2 idle timeout leaves the example's one-second long poll intact while a stream is waiting.

## Stream a report or subscribe to changes

For cleartext HTTP/1.1, run `BLOOD_STREAMS=on build/multiplex --channels`.
Open `curl -N http://127.0.0.1:4150/events/books`, then publish a change
from another terminal with `curl -d 'shelf updated' http://127.0.0.1:4150/publish/books`.
The same port serves WebSockets, long polls and chunked downloads.

Set `BLOOD_STREAMS=on` to enable [the streaming exchange](reports.blood) over cleartext prior knowledge, HTTP/2-only TLS or negotiated TLS. To serve HTTP/1.1 chunks and HTTP/2 DATA frames from the same routes, start `BLOOD_STREAMS=on build/multiplex CERT_PEM KEY_PEM --negotiate`. Switch to `--channels` to accept WebSocket upgrades and long polls as well. The example has no access control. Use disposable local data. The optional `BLOOD_PULL_MS` sets a 1 to 600,000 ms deadline for a download. A report contains 1 to 256 blocks of 32 KiB each.

```sh
BLOOD_STREAMS=on build/multiplex
# In other terminals
curl --http2-prior-knowledge -N http://127.0.0.1:4150/events/books
curl --http2-prior-knowledge -d 'shelf updated' http://127.0.0.1:4150/publish/books
curl --http2-prior-knowledge http://127.0.0.1:4150/export/64 -o build/report.bin
```

The POST handler runs on a worker and returns the number of subscribers whose queues accepted the event. The listener delivers events and produces report chunks when clients have room. The [adapter guide](../../pkg/endpoint/http2/STREAMS.md) describes the callback and shutdown contracts.

```sh
node tests/http2/streams.mjs build/multiplex
node tests/http2/chunks.mjs build/multiplex
node tests/http2/load.mjs build/multiplex 1200 5 200 --streams > build/stream-load.json
```

The load driver compares buffered HTTP/2, the streaming listener without an active stream, four paused 8 MiB exports, eight event subscriptions with heartbeats and continuous checked 1 MiB downloads. A single TLS connection carries the selected traffic and ordinary queries together.

### Mixed traffic on the channel listener

Run `node tests/http2/load.mjs build/multiplex 1200 5 200 --combined` against the same release build. The driver compares the buffered channel listener with an idle exchange, then adds concurrent long-poll heartbeat pairs. With those heartbeats still active it tests four paused HTTP/1.1 downloads, one continuously verified HTTP/1.1 download and one continuously verified HTTP/2 download. Ordinary requests and heartbeat pairs share a single HTTP/2 connection in every case. The HTTP/1.1 transfers each need an additional connection. The driver reports actual connection counts per sample.

The optional `--isolate` comparison keeps heartbeat pairs active. It repeats the HTTP/1.1 download on the driver and on an independent Node worker thread. It also compares HTTP/2 downloads on the application socket, on a second socket with the same driver, and on a second socket with its own worker thread. All transfers run the same byte checks. This removes one source of client contention and still shares the host CPU and network stack.
