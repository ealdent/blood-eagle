# Chat with deferred lookups

Run a loopback chat server where the `room:slow` join and `lookup`, `announce`, `store` and `recover_after` events go to the [channel work pool](../../pkg/channels/workers/). The ordinary room callbacks handle messages, joins and presence. Two separate HTTP workers serve the status endpoints. The owner handles heartbeats and ordered completion delivery.

```sh
mkdir -p build
blood build worker_chat.main -o build/worker-chat
build/worker-chat
```

Use a Phoenix Socket v2 client on `/socket` at `http://127.0.0.1:4150` with a `name` parameter such as `reader`. Join `room:books`. A `lookup` push with `{"label":"review","delay":300}` simulates 300 ms of interruptible work and replies with `{"reader":"reader","label":"review"}`. The `announce` event also broadcasts a `reviewed` message. The `direct` event returns the same lookup result immediately on the owner for comparison.

Set `BLOOD_WORK_CONNECTS=1` to delegate initial connection lookups on
both transports. With that setting a client can pass `connect_delay=500`
alongside `name` to wait 500 ms before receiving a WebSocket upgrade or
long-poll token. The worker checks the configured test token and returns
a proposed subject. First the pool checks the 1,024-byte encoded
worker result limit. The owner then validates the display name against
the 32-byte policy, the original request and the current revocation list.
A 33-byte name yields a denial. A 1,600-byte subject exceeds the worker
budget first, so the connection receives an overload response. Try `blocked_connect` for worker denial or
`restricted_connect` for owner denial. Zero leaves connection checks on
the owner by default. Two allows both workers to handle connection
lookups at once.

When connection lookup is enabled, add `edition=large` or `edition=compact`
to the query. The worker checks the selected edition and the owner saves
a typed private preference for this socket. Join `room:slow` or `room:fast`
with `{"use_preference":true}` to see the resulting display label. A
`lookup` or `direct` push with that body also returns the label. Explicit
`label` values take precedence. Another socket using the same name keeps
its own selection.

Join `room:slow` with `{"label":"initial","delay":500}` to request a
profile lookup before joining. The worker waits, then returns a private
label. The existing room policy checks the request and stores the label
for later `store` events. The client receives `{"reader":"reader","label":"initial"}`,
then its presence snapshot. The worker denies the demo name `blocked`.
The owner denies `restricted` even after a successful lookup. A second
simultaneous join to this room gets `busy`. Other rooms, heartbeats and
lookups still have capacity while this single join occupies a worker.
`room:fast` produces the same profile directly for comparison.

Send `recover_after` with `{"delay":300}` to finish the current job with
a [recoverable channel error](../../pkg/channels/#close-or-recover-one-channel).
The owner returns an acknowledgement and `phx_error` for that membership.
Any waiting jobs for its old generation are discarded. Sending `recover`
instead lets the owner interrupt an in-progress job immediately. The
connection stays open for a fresh join.

Use `store` with `{"label":"first","delay":300}` to replace this membership's private state and receive its previous value. A second `store` queued behind it sees `{"label":"first"}`. An `overwrite` updates the state immediately on the owner. If that change overtakes a running worker, the older worker gets a channel-state error and cannot overwrite the newer value.

This example admits three jobs across two workers, with up to two events per channel membership. A third request on the same membership or a fourth global request gets a `busy` error. `GET /stats` shows aggregate pool counters. A result exceeding 1,024 bytes receives `result too large` for an event or join. An oversized connection result receives an overload response. The default deadline is 3,000 ms including queue time. Override it with `BLOOD_WORK_TIMEOUT_MS`. `BLOOD_PORT` selects a different loopback port.

Set `BLOOD_WORK_IDLE_MS` to change the 60,000 ms idle limit on poll
sessions and WebSockets. It must exceed the 500 ms long-poll wait.
The wire checks use 1,100 ms and hold a join beyond both a client close
and an idle expiry. Each cancellation releases the worker slot so the
same reader can rejoin with a fresh Presence entry.

Set `BLOOD_WORK_PER_PEER=1` to admit a single pending job across all
topics on one session. An independent session can still submit a lookup,
even when both sockets use the same name. Zero disables this extra cap.

Set `BLOOD_WORK_PER_TOPIC=1` on the plain listener to limit work from
one room across sessions. The first reader can hold a worker for
`room:slow`. Another reader gets a `busy` reply for that room, including
a deferred join. A lookup in another room can use the second worker.
The default is zero. Both limits can apply together. Check
`topic_rejected` and `peer_rejected` in the worker stats to see which
one refused the work. The [pool limits](../../pkg/channels/workers/#limits)
explain cancellation and queue accounting.

Use `BLOOD_WORK_INPUT_BYTES=1048576` to keep queued JSON in compact form
and limit outstanding inputs to 1 MiB. Zero keeps the decoded values and
disables byte accounting by default. See [the input budget](../../pkg/channels/workers/#bound-queued-inputs)
for included bytes and tradeoffs. `BLOOD_WORK_LIMIT` and
`BLOOD_WORK_PER_CHANNEL` override the total and per-membership job caps.

Use disposable data and credentials. Names are self-selected and public in this demo. Setting `BLOOD_SOCKET_TOKEN` requires a matching Phoenix `authToken` for new connections. An optional, separate `BLOOD_WORK_ADMIN` credential of at least 24 bytes enables `POST /revoke/{name}` with bearer authentication. Revoking a name fences subsequent replies and joins until restart. The in-memory demonstration records at most 64 names. Real applications should bind a server-verified session to the original request and to each resumed poll.

See [negotiated chat](negotiated/) to run this policy with WebSocket,
HTTP/2 long polling and ordinary HTTP over one TLS listener.

Both listeners also accept `BLOOD_POLL_DISPATCH=8` to [share the listener](../../pkg/channels/socket/#sharing-a-listener-during-a-large-post)
during a long-poll POST. Chromium sends 117 binary echoes in one browser
turn. The stock client splits them into batches of 100 and 17 and checks
the same connection receives each reply in order. The browser checks set
`BLOOD_POLL_PENDING_JSON_VALUES=0` so only pure binary batches can be
parked. Small JSON requests within one turn still run inline.
Use `BLOOD_POLL_PENDING_BYTES` to cap aggregate wire and normalized
bytes independently of the JSON value limit. Both settings require
`BLOOD_POLL_DISPATCH`.

Both listeners accept `BLOOD_POLL_RECEIVE_IDLE_MS` above the 500 ms poll
wait. This [receive deadline](../../pkg/channels/socket/#expiring-unread-poll-sessions)
lets a server expire a writer that has stopped reading responses while
keeping the original WebSocket timeout. Leave it unset to let successful
writes renew the session.

## Automatic fallback

The [browser test](../../tests/chat/fallback.mjs) uses the published
Phoenix client with a 550 ms fallback threshold. A 1,350 ms channel join
still completes on the original WebSocket because the listener answers
the health check immediately. A 1,350 ms connection check instead triggers
a fresh, authorized poll. The abandoned check is cancelled. A second
client in the same tab remembers long polling. A separate WebSocket
checks the resulting device count and departure.

The HTTP/1 run also revokes that poll user and verifies that the cached
transport still requires fresh admission. The [TLS run](negotiated/)
checks browser fallback to HTTP/2 on the named socket path. See
[automatic fallback and orderly leave](../../pkg/channels/socket/#automatic-fallback-and-orderly-leave)
for the long-poll batching behavior.

## Inspect worker timing

Set `BLOOD_WORK_TIMINGS=1` to collect [callback times and worker delays](../../pkg/channels/workers/#measure-callback-time-and-worker-delay).
The default is zero. This example registers `GET /timings` only when timing
is enabled and `BLOOD_WORK_ADMIN` has a valid value. With a disposable
admin secret in your environment, run the server in one terminal.

```sh
BLOOD_WORK_TIMINGS=1 BLOOD_WORK_CONNECTS=1 build/worker-chat
```

Connect a reader, join `room:slow` and send two `lookup` events to that
room in quick succession. Give the first event a 300 ms delay. From
another terminal with the same admin secret, fetch the sample.

```sh
printf 'Authorization: Bearer %s\n' "$BLOOD_WORK_ADMIN" |
  curl --silent --show-error --fail --header @- http://127.0.0.1:4150/timings
```

The first event contributes to `event.max_callback_ns`. The second
contributes its wait for the first result to `event.max_worker_delay_ms`.
Both callbacks count once. The `connect` and `join` groups describe the
two preliminary lookups, including calls denied later by the owner.
The existing `/stats` response stays unchanged.

## Public connection errors

Set `BLOOD_WORK_ERRORS=1` to enable the optional `X-Demo-Edition`
header. In this example a valid WebSocket upgrade requesting `preview`
receives a 429 with a 30-second retry delay. `subscribers` receives a
401 bearer challenge and `archived` receives 404. Other unknown values
get an empty 403. An absent header or `standard` proceeds to the usual
authorization. These names simulate an application refusal, without
implementing a rate limiter or subscriber database.

Both direct and deferred authorization select the same [public errors](../../pkg/channels/socket/#public-websocket-connection-errors).
The long-poll client receives only the logical 403 and an empty token.

## Verify and measure

```sh
python3 tests/chat/workers.py build/worker-chat
npm --prefix tests/chat ci --ignore-scripts
CHROMIUM_PATH=/usr/bin/chromium python3 tests/chat/worker_browser.py build/worker-chat
python3 tests/chat/worker_bench.py build/worker-chat --samples 250 --join-samples 250 --connect-samples 250 --input-samples 250 >build/worker-chat.json
python3 tests/chat/worker_memory.py build/worker-chat >build/worker-memory.json
python3 tests/chat/topic_bench.py build/worker-chat >build/topic-comparison.json
python3 tests/chat/topic_bench.py --check build/topic-comparison.json
```

To compare the measurement overhead, run the same benchmark again with
`--timings` and a different output path. The JSON field `worker_timings`
identifies the setting. Both runs measure client round trips and server
CPU without polling the reporting endpoint during a timed operation.

The Python wire checks exercise unrelated work, worker timing, admission, independent memberships on one connection, explicit leave and same-reference replacement, late completion, revocation, cancellation, timeout, output size and shutdown. The browser test uses the unmodified Phoenix client on WebSocket and long poll, switching which transport runs the slow handler. It opens the same room on a second socket, verifies that a waiting callback counts toward the room limit, then retries when a slot returns.

The [topic comparison](../../bench/results/ef75c8e/) starts a fresh server for each setting, alternating
which setting runs first. Two users submit slow lookups in one room.
It times a third user's lookup in another room once the first two are
running or one has received `busy`. The per-peer limit stays at one.
The JSON includes exact admission counts, a separate idle lookup sample
and elapsed times. Use `--check` to recheck a saved report.

On Linux the memory probe holds one callback open, then queues 48 frames
with 12,000 small numbers each. It records process memory before and after
filling the queue and after cancelling the membership. Each representation
runs in a fresh server and order alternates across rounds. This deliberately
exercises payloads with high decoded overhead. Results on small or
string-heavy messages can differ. Allocator caching can keep process
memory high after cancellation.

Use `--input-samples` to measure the corresponding processing cost for a
small JSON request and one with 4,096 numbers. These frames are masked in
advance so Python encoding time stays outside the timed operation.

The optional `--connect-samples` comparison runs full WebSocket upgrades
and new long-poll sessions with immediate and delegated authorization.
Each pass starts a fresh server. The cap of 1,000 samples leaves room
under the default active session limit for warmups. A separate case
measures heartbeats during an unrelated connection lookup. These costs
include connection establishment and the Python client.

The optional `--join-samples` comparison alternates `room:fast` and
`room:slow` with zero delay. Each cycle includes two round trips, join
and leave, including a presence snapshot and final close. A separate
case measures heartbeats on a socket awaiting its own delayed join.

The comparison alternates direct and deferred delivery for the same JSON result. It also measures a heartbeat on a busy connection and another reader's lookup while one worker is occupied. On Linux the main-thread CPU metric excludes workers. The all-thread estimate sums scheduler time across the process, returning null if a thread appears or disappears during the sample. For short operations, compare the cost of scheduling, copying and owner wake-up against inline execution.

## Socket lifecycle report

Set `BLOOD_WORK_LIFECYCLE=1` to print one JSON object to standard output
after a graceful stop. `websockets` and `polls` count accepted connections,
including sockets that never joined a channel. `assigned` and `released`
count those carrying private setup data at admission and removal.
The remaining counters classify each removal by reason. The report
contains no account names, peer IDs, credentials or payloads.

[Rooms](events.blood) forwards both socket callbacks. The optional
[summary layer](lifecycle.blood) updates fixed-size counters on the
reactor. Its local mutex has only one user until the listener returns.
The normal configuration uses a no-op layer. The [worker wire tests](../../tests/chat/workers.py)
cover failed handshakes, pending joins, explicit close, inactive polls
and shutdown with live sockets.
