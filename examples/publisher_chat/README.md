# Publish from an HTTP worker

This loopback demo serves ordinary HTTP requests, WebSockets and Phoenix
long-poll on one port. A bounded [publisher](../../pkg/channels/publisher/)
queues commands for the socket owner. Optional encrypted peer links let
you test local and cluster delivery with the same clients. This demo also
accepts [`BLOOD_POLL_PEERS`](../cluster_chat/#sharing-a-long-poll-endpoint)
for optional private long-poll routing on those authenticated links.
A trusted peer receives the client's credentials and response. Keep
the separate HTTP publisher key out of all socket requests.

Run the example from the workspace root with a fresh local demo key.

```sh
blood build publisher_chat.main -o build/publisher_chat
export BLOOD_PUBLISH_KEY="$(openssl rand -hex 24)"
BLOOD_PORT=4160 build/publisher_chat
```

Connect a Phoenix Socket v2 client to `/socket` with a public `name`
parameter and join `room:books`. The local example accepts self-selected
names of 1 through 32 bytes. Every member of this room receives presence changes.
The client transport and local HTTP use cleartext on loopback. Use only
synthetic identities and temporary data. Group IDs are public and the
example does not authenticate the socket names.

`GET /health` is public. Every other route requires
`Authorization: Bearer <BLOOD_PUBLISH_KEY>`. The service refuses to
start without an admin key of at least 24 bytes. The admin key stays in
the HTTP producer process. Never embed it in a client page.

| Request | Behavior |
| --- | --- |
| `GET /stats` | Local admission, delivery, stale and disconnect counts |
| `GET /presence-events` | Optional aggregate counts from the server-side presence observer |
| `GET /timer-stats` | Optional timer queue counts and delivery outcomes |
| `POST /private/later/{ms}` | Schedule a private state update for the saved membership |
| `POST /private/replace/{ticket}/{ms}` | Replace the latest pending reminder and receive a new ticket |
| `POST /private/cancel/{ticket}` | Cancel the most recently scheduled pending timer |
| `GET /presence` | Read all current public groups on this node, including peer replicas |
| `GET /presence/{name}` | Read just this public name or an empty object |
| `POST /publish/local` | Broadcast the JSON object as a local `message` |
| `POST /publish/cluster` | Broadcast locally and to every connected peer |
| `POST /publish/from/{scope}` | Broadcast to `room:books` while skipping only the saved membership |
| `POST /receipts/{scope}` | Return the local socket counts for a public post |
| `POST /receipts/from/{scope}` | Return the counts while skipping only the current saved sender |
| `POST /private/push` | Deliver a private `notice` to the saved return address |
| `POST /private/reply` | Complete a saved `delay` request |
| `POST /private/call` | Return this authenticated caller’s query object and the saved subscription’s latest value |
| `POST /private/notify` | Trigger a local refresh of subscribed panels |
| `POST /private/info` | Save the object in private state under `last` and push `updated` |
| `POST /private/cast` | Use the separate one-way cast handler to save `last` and push `casted` |
| `POST /disconnect/local/{name}` | Close all local sockets for the public name |
| `POST /disconnect/cluster/{name}` | Request closure on local and connected owners |
| `POST /disconnect/{scope}/{name}/{kind}` | With socket groups enabled, close this user's WebSockets (`ws`) or long polls (`poll`) |

Set `BLOOD_SOCKET_GROUPS=1` on participating nodes to demonstrate
[private socket assignments](../../pkg/channels/#private-socket-assignments).
The owner records the selected transport and uses it to match an extra
public group on disconnect. `POST /disconnect/local/sam/poll` closes
Sam's polls on this node. `POST /disconnect/cluster/sam/ws` closes
Sam's WebSockets across connected peers. The existing account route
closes both kinds. The sample relies on demonstration names. Use
verified identities in a real application.

The presence routes return the local view of `room:books`, using the
same group format as a client snapshot. No join or saved return address
is required. Peer changes are visible once this node has processed them.
Both routes wait up to three seconds. A snapshot above 64 KiB returns
413 with no partial groups. Responses are marked `Cache-Control: no-store`.

Set `BLOOD_WATCH_MESSAGES=64` before starting to observe the same room
from [server callbacks](../../pkg/channels/#observe-public-metadata-on-the-server).
The setting chooses the journal capacity from 1 to 1,024. Zero or an
unset value disables the observer and its route unless the inbox is enabled. With the observer enabled,
`GET /presence-events` shows current device and key counts plus local,
replicated, owner-loss and resync totals. It never exposes names or device
metadata. A resync replaces the current counts without inventing totals
for missed joins and leaves. Check `available` before using the counts.

Set `BLOOD_TIMER_LIMIT=64` to enable
[delayed messages](../../pkg/channels/publisher/#delayed-private-messages).
With a saved address, post a JSON object to `/private/later/250`. A 202
reply gives a local timer ticket. After at least 250 ms the application
updates the original membership's private state and sends `updated` to
that client. A new join never inherits the old timer. The example keeps
just the latest cancellation handle. Posting its ticket to the cancel
route returns 204 when cancellation succeeds and 410 if the handle is
absent or the owner has already claimed the timer. Zero or an unset limit
disables the timer routes.

When either optional feature is enabled, graceful shutdown prints a report
containing `publisher`, `activity` and `timers`. Otherwise it prints the
publisher statistics directly.

### Replace one reminder

When several edits need only one follow-up, start a reminder with
`POST /private/later/60000`. If the response is ticket 7, post the
latest JSON object to `/private/replace/7/250`. The original member
now receives one `updated` event with the new fields after at least
250 ms. The timer uses its existing slot. Keep the new ticket from
the 202 response for another change. A failed replacement does not
cancel a pending event.

This route requires the same authenticated producer as the other
commands. The example retains only the latest handle. A missing,
superseded or already claimed ticket gets 410, as does a saved target
from a different join. The server rejects malformed data with 400.
See the [publisher contract](../../pkg/channels/publisher/#replace-a-pending-notification)
for capacity, cancellation and delivery semantics.
The [one-slot comparison](../../bench/results/317dcb0/) measures updating a pending
reminder in one HTTP request against cancelling and submitting again.

### Command bodies

Send a JSON object for each publish or private command. Disconnect
commands ignore the body. The call route waits on an HTTP worker for
at most three seconds. It returns 200 with a private JSON answer, 410 for
a stale target or 504 when the worker stops waiting. The [receipt routes](../../pkg/channels/publisher/#waiting-for-one-local-dispatch)
use the same three-second deadline. They return 200 with local delivered,
refused and filtered counts, or 410 for a stale saved sender. A 504 ends
the wait. A post already in progress can still reach subscribers, so
retrying can send it twice. The counts exclude deliveries on other nodes.
Other producer routes use asynchronous admission. A 202 response contains a monotone queue
ticket. A full mailbox returns 429. There is no delivery acknowledgment.
This example limits the queue to 64 KiB and defaults to 256 entries.
Set `BLOOD_PUBLISH_LIMIT` to choose a smaller count.

A join payload of `{"subscribe":true}` saves a private address as soon
as the hub has queued the join reply and presence snapshot. The channel
event `remember` can save or replace that address later. `delay` saves its
reply address without acknowledging.
Only one concurrent producer can queue that reply. Attempts to acknowledge
`remember` or an already completed delay return 409. Capacity refusal
leaves the delayed reply available to retry.
`state` reads just the requesting membership's state. A reused client
reference cannot reclaim the target of a departed subscription. One
return address per process keeps this example small. Real applications
should authorize separate addresses for their own jobs and subjects.

## Server messages on workers

The example normally applies private changes on the listener. Set
`BLOOD_INBOX_WORKERS` to 1–4 to run private changes, casts and panel
refreshes on [worker tasks](../../pkg/channels/workers/#defer-server-messages).
A saved reminder also uses this path when it fires. On the books channel,
the client request `state` and the authenticated `POST /private/call`
also use this queue. Either reads the updated state when admitted
behind a successful change. The query's value goes only to the waiting
HTTP producer. Clients see ordinary pushes from the changes. With
workers disabled both requests run directly on the owner.

[The selector](inbox_work.blood) checks the trusted server source, topic
and event name. The client cannot submit a private change by sending
the same event name over its socket. The optional authenticated
`GET /inbox-work` reports pool counters, including peak input bytes and
jobs. It is available only with workers enabled.

| Example limit | Value |
| --- | ---: |
| Pending jobs across the pool | 16 |
| Jobs per membership, socket and topic | 4, 8, 12 |
| Input bytes shared across the pool | 98,304 |
| Result bytes per job | 32,768 |
| Deadline including queue time | 1,500 ms |

HTTP 202 acknowledges the publisher queue. A busy worker pool can refuse
a later admission. Inspect both sets of counters. No client reply follows
a refused, expired or oversized server request. The call route returns
429 on worker admission refusal, 410 for a retired membership,
413 for an oversized result or 504 on timeout. Its HTTP worker waits
up to three seconds for a private answer. This can occupy an HTTP slot
even while other sockets remain responsive.

Pausing a panel cancels older refreshes and releases its waiting slots.
A submitted worker retains its own slot until it returns. This lets an
immediate resume accept a new refresh even when all four slots were
previously held by the old selection, provided the shared pool and
byte budgets still have room.

To simulate slow I/O on a test machine, set `BLOOD_INBOX_DELAY_MS` to
0–2,000. Its default is zero. With workers disabled, a nonzero delay
intentionally blocks the socket owner for each recipient. With workers
enabled it sleeps on the selected worker. Delays beyond the deadline
exercise cancellation.

```sh
blood build publisher_chat.main --release --frozen -o build/publisher_chat
python3 tests/cluster/inbox_work.py build/publisher_chat --browser
python3 tests/cluster/inbox_work_bench.py build/publisher_chat >build/inbox-work.json
python3 tests/cluster/inbox_work_bench.py --check build/inbox-work.json
```

The [transport test](../../tests/cluster/inbox_work.py) covers both
transports, two concurrent targets, ordered queries, calls across rejoin,
group replacement, a saturated queue, oversized output,
timeout and shutdown under load. The browser option uses the same
Chromium setup as the other publisher checks. The
[measurement](../../tests/cluster/inbox_work_bench.py) starts a private
publication, times an independent heartbeat before reading the HTTP reply,
and verifies every recipient's visible counter. In a second workload, two
large and one small publication contend for the input and topic limits.
The driver checks how many items fit, the reasons for each refusal and the
release of all input credits after delivery. See the
[paired release results](../../bench/results/f9677ed/) for the cost of
immediate callbacks, slow lookups and a full event queue.

The [encoding comparison](../../tests/cluster/inbox_encoding.py) uses
two releases with the same worker and queue limits. For each JSON shape
it verifies all recipients or refusals, every version and a final
heartbeat on each connection.

```sh
python3 tests/cluster/inbox_encoding.py build/publisher_chat \
  --baseline build/publisher-before >build/inbox-encoding.json
python3 tests/cluster/inbox_encoding.py --check build/inbox-encoding.json
```

The [paired encoding results](../../bench/results/4d8c207/) compare listener CPU,
input credits and observed delivery times across JSON shapes.

The [recorded private calls](../../bench/results/14ae76c/) compare
ordering over both transports, listener cost and event queue memory.

The [private query comparison](../../tests/cluster/call_workers.py)
measures the synchronous path before and after adding worker dispatch,
then the cost of an ordered worker read and the time for an unrelated
heartbeat during a delayed read.

```sh
python3 tests/cluster/call_workers.py build/publisher_chat \
  --baseline build/publisher-compact >build/call-workers.json
python3 tests/cluster/call_workers.py --check build/call-workers.json
```

## Share limited capacity across panels

When only the first few panels can fit in a shared budget, the same panels
can monopolize successive refreshes. Set `BLOOD_NOTIFY_ORDER=rotating`
to move the first visit by one member per notification. The default value
is `membership`. Both modes preserve the order of updates already accepted
for an individual panel. A rejected refresh still requires an application
resync if the panel must learn every change.

The [transport check](../../tests/cluster/inbox_rotation.py) alternates four
WebSockets and four long-poll sessions. Each of eight publications fits a
single callback under the example's 96 KiB input budget. The test waits
for each callback to finish before publishing the next update and repeats
with two visits per owner turn. It checks every client's visible count.
See [the measured distribution and owner costs](../../bench/results/a87c438/).

```sh
python3 tests/cluster/inbox_rotation.py build/publisher_chat >build/rotation.json
python3 tests/cluster/inbox_rotation.py --check build/rotation.json
```

## One refresh for several independent panels

Join `panel:books` and `panel:totals` from any mix of local WebSocket
and polling clients. The server subscribes each authorized panel to a
[private inbox group](../../pkg/channels/#private-inbox-groups).
Post a JSON object to `/private/notify` with the same admin authorization.
The worker queues one notification. The owner's handler updates each
panel's private count and pushes `updated` with a value such as
`{"version":"v1"}`. The posted object stays on the server.

Send `pause` on a panel to stop receiving updates while staying joined.
Send `resume` to subscribe again. The next update continues the panel's
count without replaying missed events. The handler authorizes only the
fixed panel group and ignores any requested name in the payload.

The private group deliberately shares its name with the public
`room:books` topic. Joining that room selects no private notifications.
Joining a panel grants no public room subscription. Each listener has
its own group, including when two listeners share a cluster. Leaving
and rejoining a panel resets its version independently of the others.

Measure the same flow with Python's standard library.

```sh
python3 tests/cluster/group_bench.py build/publisher_chat --samples 200 --rounds 3
```

The probe alternates the test order, opens a fresh loopback listener per
case and verifies every panel's version and the final notification count.
It reports HTTP admission and time until the client has read and decoded
every frame for 1, 8, 32 or 64 panels. The latter includes sequential
client reads. On Linux the listener's main-thread CPU time excludes the
producer worker and test driver. The posted private field spans 32 or
32,768 bytes. Every panel receives only its small version update.

Set `BLOOD_NOTIFY_BATCH=8` to let the owner service other sockets after
eight private recipient visits, even across several queued updates.
The [publisher limit](../../pkg/channels/publisher/#limiting-private-callbacks-per-turn)
defaults to zero, which finishes every selected group in its original
turn. Compare both with simultaneous producers and a separate guest.

```sh
python3 tests/cluster/group_bench.py build/publisher_chat --samples 50 --rounds 4 \
    --panels 1 64 --bytes 32 --burst 8 --notify-batch 0 8
```

For bursts larger than one, each sample sends the requests over separate
persistent connections before timing a guest WebSocket heartbeat. It then
reads all HTTP replies and all panel updates, checking ticket coverage
and per-panel order. Admission and visibility times include the heartbeat
and all requests in the burst. Listener CPU time is per notification.
The heartbeat competes with real work, but its exact scheduling relative
to the producers varies.

The [paired measurements](../../bench/results/ed59258/) show the trade-off for 64 panels. A 32-visit budget reduced the median guest heartbeat time in two burst comparisons. Reading all the updates took about 20% longer.

### Private group allocations

The [owner benchmark](bench_notify.blood) registers subscriptions before
measurement. Each callback checks the real topic, join reference and
payload kind and accepts the event without emitting a packet. This
isolates the cost of finding and notifying the current members from
HTTP, network I/O, the publisher queue and rendering a panel.

```sh
blood bench examples/publisher_chat -k notify_ --frozen --samples 3 \
    --warmup-ms 1 --min-ms 1 --json > build/notify.json
python3 tests/cluster/group_allocations.py build/notify.json
```

Blood 0.0.25 on Linux x86-64 reported these warmed heap counters per
notification. The original group implementation at `e2cad95` used one
temporary member list on each delivery. An isolated owner fixture with
that code measured 32 bytes for one panel and 520 bytes for 64. A
bounded vector per hub now retains the allocation for reuse and clears
its length after each delivery. This costs memory up to the peak group
size even after the last member leaves.

| Input | Panels | Allocations | Heap bytes |
| --- | ---: | ---: | ---: |
| Empty JSON object | 1 | 0 | 0 |
| Empty JSON object | 64 | 0 | 0 |
| Reusable 32 KiB binary | 64 | 1 | 32,776 |
| New 32 KiB binary passed by reference | 64 | 2 | 65,552 |
| New 32 KiB binary passed by ownership | 64 | 1 | 32,776 |
| New 32 KiB binary, eight visits per turn | 64 | 1 | 32,776 |

The last three rows include input construction. The callbacks see the same
bytes in all cases. The publisher already owns its queued input, so `notify_owned`
can transfer it directly to the message shared by the callbacks.
The check enforces allocation budgets and a saving for ownership
transfer. Larger JSON objects and application actions can allocate
additional memory.

## Two local nodes

Use the [cluster example's certificate setup](../cluster_chat/) with the
same `BLOOD_NODE`, `BLOOD_PORT`, `BLOOD_PEER_PORT`, `BLOOD_PEERS` and
node-specific `BLOOD_MESH_TLS` values. Launch `build/publisher_chat` with
independent admin keys on each node. Unprotected peer links are disabled
in this demo. Without a configured cluster, cluster routes return 409.

The optional `BLOOD_PEER_IP` and address-qualified `BLOOD_PEERS`
entries use the [same private IPv4 settings](../cluster_chat/#static-peer-addresses).
Only the authenticated peer listener moves. The publisher's HTTP,
WebSocket and polling clients continue using `127.0.0.1`.

Disconnection affects current sessions. A client may reconnect. Persist a
revocation in the application's authorization store to bar further access.

## Verify

```sh
blood test pkg/channels pkg/channels/publisher --engine native --all-errors
python3 tests/cluster/publisher.py build/publisher_chat
npm ci --prefix tests/chat --ignore-scripts
python3 tests/cluster/publisher.py build/publisher_chat --browser
python3 tests/cluster/publisher.py build/publisher_chat --samples 300
python3 tests/cluster/publisher.py build/publisher_chat --timer-samples 100
python3 tests/cluster/timer_update.py build/publisher_chat >build/timer-update.json
python3 tests/cluster/timer_update.py --check build/timer-update.json
```

The Python harness uses OpenSSL to make temporary peer identities.
The browser check additionally requires Chromium or `CHROMIUM_PATH`.
It loads the pinned Phoenix client on a same-origin page for each node
and sends admin requests from the test process. The tests exercise
cross-node delivery order, private state changes, stale references,
held polls, group closure and graceful shutdown. The browser also
disconnects one device at a time from the other node. Each Phoenix
client reconnects, rejoins both channels with new references and
receives new private pushes. Its Presence list must match the surviving
device's list, with exactly one old reference replaced. A group close
alone leaves those reconnects possible. Revoke the application grant
separately when implementing logout.

The sample probe uses
a persistent HTTP connection and measures time from POST to receipt of
the queue ticket and to receipt of both that ticket and the observer's
WebSocket message. A separate call probe measures a worker's round trip to
the local channel owner and back to the HTTP client. Both include request
parsing, response serialization and worker dispatch.

The timer probe uses a persistent HTTP producer and a WebSocket recipient.
It schedules a five-millisecond update with zero or 128 long-lived timers
already waiting and verifies each received payload. `roundtrip_minus_delay`
subtracts the requested interval from the elapsed time between sending
the request and receiving the event. It includes network, scheduling,
parsing and application costs.

## Following book alerts from another channel

A Phoenix client can also join `room:alerts` and subscribe to book messages
without joining `room:books`. Start with a connected client named `socket`.

```js
const alerts = socket.channel("room:alerts")
alerts.on("headline", post => console.log(post))
alerts.join().receive("ok", () => alerts.push("watch_books", {}))
```

Post a JSON object to `/publish/local` from a separate authenticated
HTTP client. The channel receives a `headline` with that object. Send
`alerts.push("unwatch_books", {})` to stop receiving headlines. A rejoin
also starts with an empty subscription list.

To keep the original `message` event name, select this form at join.

```js
const original = socket.channel("room:alerts", {original: true})
original.on("message", post => console.log(post))
original.join().receive("ok", () => original.push("watch_books", {}))
```

Choose one form of `room:alerts` per connection. Both apply the same
authorization. The [stock client test](../../tests/chat/publisher_client.mjs)
combines original posts on WebSocket and long polling with a third
reader receiving headlines. The first two readers can share one
encoded public push when their join references match.

To see both channels on the same connection, keep alerts subscribed,
join `room:books` with `{"subscribe":true}`, then have the authenticated
HTTP producer post to `/publish/from/local`. Only alerts receives a
headline on this socket. Other local readers still get the public post.
Use `/publish/from/cluster` to include all connected nodes. Both routes
use the server's saved target. They return 409 before any target is
saved. Leaving and rejoining invalidates the old target. An accepted
command using that address increments `stale` and sends nothing until
the producer uses a fresh target.

The [receipt comparison](../../bench/results/fa86e6f/) measures
how long it takes to return local outcomes for ordinary and
saved-sender posts to one or 16 WebSockets.

The [broadcast comparison](../../bench/results/3fe590e/) measures
delivery to one or 16 followers across both the original producer
route and the saved-sender route.

The [policy](rooms.blood) selects a fixed source upon a watch request.
It forwards only the room's public JSON posts. Alerts receive no
presence traffic, private notifications or permission to send events
on the source. They never appear in `GET /presence`. Cluster posts
use the same [subscription policy](../../pkg/channels/#following-another-topic-from-one-joined-channel)
on each receiving node.

## Background Presence reader

Set `BLOOD_PRESENCE_INBOX=8` for a separate
[Presence inbox](../../pkg/channels/PRESENCE_INBOX.md) on `room:books`.
The setting allows 1–1,024 queued changes. Zero disables the inbox routes.
Enabling the inbox also enables the count observer, with a default owner
journal of 64 messages if `BLOOD_WATCH_MESSAGES` is zero or unset.

Use the same synthetic bearer token for both endpoints. Only trusted
consumers should see public device names and metadata.

| Request | Result |
| --- | --- |
| `GET /presence-inbox` | Queue counts, serialized byte charges and reader status |
| `POST /presence-inbox/take/{ms}` | Take one item on an HTTP worker, waiting 0–2,000 milliseconds |

An ordinary response contains `topic`, `source` and a public `diff`.
Sources are `local`, `peer` and `owner_loss`. When the consumer falls behind
or the owner journal overflows, a response with source `resync` supplies
the complete map as `current`. Replace cached state, or invalidate it if
`current` is null. A 204 means the wait ended without an item. A second
simultaneous reader gets 429. A closed, drained queue returns 503.

The [wire tests](../../tests/cluster/publisher.py) cover a blocked reader
alongside WebSocket heartbeats and ordinary requests, ordered overflow,
long-poll batches, peer disappearance and recovery. To measure one
WebSocket join and leave, compare the listener alone, a count-only
observer, a queued reader and a one-entry inbox under sustained overflow.

```sh
python3 tests/cluster/inbox_bench.py build/publisher_chat --samples 200 --rounds 2 > build/inbox.json
```

Each round uses fresh processes and reverses the order from the previous
round. The driver checks deliveries and reports round-trip latency and,
where Linux exposes it, main-thread CPU time. Queue reads and checks happen
outside the measured interval.

## Local server subscriptions

Set `BLOOD_SUBSCRIBER_LIMIT=8` to enable two independent, initially empty
[PubSub inboxes](../../pkg/pubsub/) for `room:books`. The setting limits
the number of messages **per inbox**, with a separate 64 KiB byte limit.
Zero disables this attachment and its HTTP routes. Use a synthetic
`BLOOD_PUBLISH_KEY` as the bearer token for every subscription operation.
Each ID belongs to one trusted local consumer.

| Method and path | Result |
| --- | --- |
| `POST /subscriptions/{id}` | Subscribe 0 or 1, returning 204 even if already present |
| `GET /subscriptions/{id}` | Read pending, byte, acceptance and drop counts plus reader state |
| `POST /subscriptions/{id}/take/{ms}` | Consume the next item, waiting at most 0–2000 ms on a worker |
| `POST /subscriptions/{id}/leave` | Stop new deliveries, retaining already queued messages |
| `POST /subscriptions/{id}/retire` | Stop this reader, wake a parked receive and block admission until handoff |
| `POST /subscriptions/{id}/handoff` | Retire the old consumer and subscribe its empty inbox to the books room |

To replace a consumer, stop issuing its requests and finish any active
read first. To wake an idle worker immediately, POST to `retire` on a
different connection. The first call returns 204 and sets `retired`
on that inbox. A repeated stop returns 409. Previously accepted messages
and loss counts can drain. A read on the retired, empty inbox returns
503. This [one-inbox stop](../../pkg/pubsub/#stopping-one-task) leaves
the other subscription running.

A successful [handoff](../../pkg/pubsub/#replacing-a-task-consumer)
returns 200 with the old discarded count, logical bytes, pending gap and
lifetime accepted and dropped totals. It returns no message contents.
The other inbox keeps its own messages, even when both shared the same
body. A 429 leaves the active reader and its subscription intact.
Requests on the old consumer's behalf remain possible with the shared
demo key. This example assumes trusted tasks.

The [consumer replacement comparison](../../bench/results/e5da181/)
measures the blocked read alongside another live subscription, then
checks ordinary handoff costs and allocations.

Set `BLOOD_FEED_BATCH=8` to collect at most eight posts per listener
turn for these inboxes. See [the queue and loss rules](../../pkg/pubsub/#sharing-the-owner-with-other-work).
The default zero drains the whole feed.

The [task delivery comparison](../../bench/results/89ad724/)
reports heartbeat latency on both transports during the same burst,
time to the last observed delivery and listener CPU.

The [burst driver](../../tests/cluster/feed_fairness.py) starts one
listener per trial, with a separate socket sending heartbeats. It enables
a test-only authenticated `POST /feed/emit` with
`BLOOD_FEED_PROFILE_READERS` set from 1 through 64. Keep that variable
unset outside the test. This mode pre-subscribes the given number of
task inboxes to books, posts `BLOOD_SUBSCRIBER_LIMIT` binary samples
through a remembered channel, checks each inbox on exit and shortens
shutdown to a one-millisecond drain. The burst size comes from the
process configuration. Client channel events cannot invoke the route.

```sh
blood build publisher_chat.main --release --frozen -o build/publisher_chat
python3 tests/cluster/feed_fairness.py build/publisher_chat >build/feed.json
python3 tests/cluster/feed_fairness.py --check build/feed.json
python3 tests/cluster/feed_fairness.py build/publisher_chat --poll >build/feed-poll.json
python3 tests/cluster/feed_fairness.py build/publisher_chat --shutdown
```

The shutdown check requests termination after observing only part of a
1,024-post burst at the last inbox. A successful process exit verifies
every post in every inbox. A machine that finishes the burst before the
first observation will need to repeat the shutdown probe.

The [task feed allocation comparison](../../bench/results/5b8de0a/)
tracks how many times a post is copied between public broadcast
capture and inspection on a task.

Measure the switch without starting the listener.

```sh
blood build publisher_chat.main --release --frozen -o build/publisher_chat
python3 tests/cluster/handoff_profile.py build/publisher_chat >build/handoff.json
python3 tests/cluster/handoff_profile.py --check build/handoff.json
```

The [driver](../../tests/cluster/handoff_profile.py) sets
`BLOOD_HANDOFF_PROFILE=1` to run the [local comparison](handoff_profile.blood)
before opening any sockets. It times a handoff and a manual disconnect,
drain and subscribe loop with producers stopped. Only the handoff can
switch during publication without application coordination. Both keep
other inboxes live. Filling the queues happens outside each timing.
The [paired results](../../bench/results/86c2725/) include the largest
allowed backlog and a second inbox holding shared messages.

A successful receive returns 200 with the original JSON payload, event,
topic, remote node and incarnation. Local messages have node 0 and an empty
incarnation. A 204 means no event was available before the deadline. A
409 contains the number lost after earlier messages were admitted. A 429
means another reader is waiting or building its response for that
inbox. The worker borrows the message using `with_delivery` and decodes
its JSON bytes once. Simultaneous readers on the two inboxes can use
the same backing bytes for a large post. Applications can also consume
raw binary messages directly from the broker.

Try posting `{"text":"hello"}` to `/publish/local` with no socket clients,
then take the event from each subscribed inbox. A cluster broadcast also
arrives on a connected peer, even if that peer has no socket members.

Run `python3 tests/cluster/publisher.py build/publisher_chat --subscriber-samples 500`
with an optimized binary from the repository root. The measurement holds
one persistent HTTP connection and one WebSocket constant. It samples
request-to-acknowledgement and request-to-WebSocket delivery with zero,
one and two extra inboxes for 32-byte and 1024-byte text fields. It verifies
every queued copy by draining batches outside the timed interval. Zero
disables capture. The two other runs enable the same feed with different
numbers of receivers.

## Sending to just one connected node

On an encrypted listener, `GET /destinations` returns the authenticated
peer list. Each object has decimal string fields `node` and `incarnation`
so full-width identifiers survive browser JSON parsing. Pass both to
`POST /destinations/{node}/{incarnation}` with the JSON object to publish
on `room:books`. These routes require the same bearer token.

For [per-peer topic routes](../cluster_chat/#per-peer-topic-routes),
`GET /destinations/books` lists only peers permitted for `room:books`.
Sending directly to an excluded destination returns 409. To allow a
group disconnect across a restricted link, add `"disconnects":true` to
both declarations for that link. A declaration with only `node` and
`disconnects` permits controls while excluding books and Presence.

An HTTP 202 acknowledges local admission only. A disconnected peer or an
address retained across a process restart increments `stale`. Refresh
the peer list to target a restarted node. This route never retargets the
new incarnation automatically. Without an authenticated peer attachment
the discovery and publishing routes return 409.

## Tracking application tasks

Set `BLOOD_LEASE_LIMIT=128` for up to 128 independent task records in
`room:books`. Zero disables this feature and the associated routes.
Every request requires the admin bearer token. Each start returns a slot
and a decimal ticket prefixed with a fresh listener identifier. The
HTTP layer checks both before using the owner's private lease handle.
Use only public JSON metadata. It is visible to clients and peers.

| Method and path | Effect |
| --- | --- |
| `GET /leases` | Read owner counts without identities or metadata |
| `POST /leases/start/{name}/{ms}` | Register a device with a JSON object, returning HTTP 201 and its address |
| `POST /leases/renew/{slot}/{ticket}/{ms}` | Extend its deadline without replacing the public reference |
| `POST /leases/update/{slot}/{ticket}/{ms}` | Replace its public JSON object and deadline |
| `POST /leases/patch/{slot}/{ticket}/{ms}` | Change only the indicated public fields and renew the deadline |
| `POST /leases/release/{slot}/{ticket}` | Remove one task's public record |

A patch body such as
`{"put":{"step":"upload"},"remove":["pending"],"expected_ref":null}`
retains all other fields. Supply the last observed `phx_ref` in place of
null to require an unchanged record. A stale reference returns 409.

Successful renewal, replacement, patch and release return 204. Expired or stale
addresses return 410, metadata above the tracker limit returns 413 and
exhausted capacity returns 429. Durations range from 1 to 86,400,000 ms.
After a listener restart, a new slot with the same sequence number has a
different ticket. The example uses one shared local admin role.

Run `python3 tests/cluster/publisher.py build/publisher_chat --projection-only`
to start two TLS peers, synchronize 257 devices and release all but 32
on the first peer. The check compares full and individual Presence
reads on both peers after edits, abrupt disconnection and recovery.

Run `python3 tests/cluster/lease_bench.py build/publisher_chat --samples 500 --rounds 3`
to measure renewal, metadata replacement and receipt at one WebSocket
client. Each round compares zero and 128 unrelated parked deadlines,
alternating their order. The harness checks each changed device reference
and excludes setup and warmup from the reported samples.

## Peer retries

The demo retries failed peer connections after 100 ms. Set
`BLOOD_MESH_BACKOFF_MS=5000` to spread repeated failed dials over
increasing delays capped at five seconds. This can delay recovery and
the next Presence snapshot. See [the retry policy](../../pkg/pubsub/mesh/).

## Resolve public labels in the background

Set `BLOOD_PROFILE_DELAY_MS` to 1–2,500 milliseconds to try a slow
directory lookup. Zero or unset disables it. This example uses synthetic
names and returns the public label `Reader <name>` on `room:books`.
The [worker](profiles.blood) occupies one independent task for the
listener's lifetime. It enables the count observer and defaults to an
eight-message inbox. Set `BLOOD_PRESENCE_INBOX` to choose a different
capacity. The worker owns the only inbox reader, so the manual
`POST /presence-inbox/take/{ms}` route is unavailable in this mode.
`GET /presence-inbox` still returns counters.

The listener sends device references immediately, then sends public
labels in a second diff. The worker asks for the latest complete key set
once per burst, makes up to three attempts on transient overload and
abandons superseded results. A failed lookup can leave devices without
labels. Keep access decisions in the join. See the
[background profile contract](../../pkg/channels/PROFILES.md) for
quotas, cache eviction and the effect on Phoenix client callbacks.

While a directory is configured, push `reading` to set a status on that
device. The server ignores the payload. The status change supersedes an
outstanding lookup by default. Set `BLOOD_PROFILE_FOLLOW_METADATA=1` to
let public labels follow the latest local status. This requires a nonzero
delay. An arrival, departure or peer change still invalidates the lookup.

For a directory based on names alone, set `BLOOD_PROFILE_FOLLOW_KEYS=1`
with a nonzero delay. That includes local edits and also keeps a pending
lookup through changes on another node or an extra tab opening under
an existing name. A name appearing or disappearing still requires
fresh work. See [the invalidation rules](../../pkg/channels/PROFILES.md#keep-a-lookup-while-names-stay-the-same).
The `--key-churn` check keeps one long-poll reader connected while
three WebSocket tabs join and leave under that name on a second node.
It checks which lookup first returned a label and whether the surviving
reader still has the same device reference. See the
[two-owner results](../../bench/results/e8801c9/).

The [wire suite](../../tests/cluster/profiles.py) covers both transports,
heartbeat and HTTP progress during a slow lookup, one-slot inbox
overflow, stale work, encrypted peer loss and shutdown. The optional
browser check uses the same test dependencies as the
[chat client](../../tests/chat/). Use a fresh process for each run.

```sh
blood build examples/publisher_chat --frozen -o build/publisher_chat
python3 tests/cluster/profiles.py build/publisher_chat --browser
python3 tests/cluster/profiles.py build/publisher_chat --key-churn
python3 tests/cluster/profiles.py build/publisher_chat --samples 200 --rounds 3 > build/profiles.json
blood bench examples/publisher_chat -k profile_ --frozen --samples 3 \
    --warmup-ms 1 --min-ms 1 --json > build/profile-counts.json
python3 tests/cluster/presence_allocations.py --profiles build/profile-counts.json
```

The timed wire driver measures unrelated WebSocket and long-poll
heartbeats followed by a fresh HTTP health request with profiles off,
one lookup pending, and one cached profile. On Linux it also reports
listener CPU time per set of three operations. A run is rejected if the
pending lookup finishes early. Add `--baseline PATH` for an older
executable built with the same Blood version and settings. The in-process
fixtures separate join and leave, rendering 64 public names, refreshing
64 profiles and suppressing unchanged results. The paired status edit
fixtures take one ticket, change one device and return an empty directory.
The default rejects the superseded ticket. The opt-in run accepts the
unchanged directory. Both write exactly one status diff. A second pair
parks 255 distinct task leases alongside one reader and caches all 256
labels before editing that reader's status. These fixtures omit thread
and network costs.

Blood 0.0.25 on Linux x86-64 reported these warmed allocations. The
64-reader refresh includes constructing a synthetic public directory,
validating the batch and encoding one shared diff. The borrowed transport
reads each packet through `hub.write_next`. The owned transport takes a
separate packet using `hub.pop`. Both drain all mailboxes each iteration.

| Operation | Allocations | Heap bytes |
| --- | ---: | ---: |
| Join and leave, default | 37 | 7,744 |
| Join and leave, count observer | 43 | 8,112 |
| Join and leave, profile support idle | 44 | 8,176 |
| Join, prepare one profile and leave | 65 | 9,800 |
| Status edit during one lookup, default or following edits | 52 | 8,848 |
| Status edit with 256 cached labels, either setting | 53 | 9,280 |
| Snapshot, 64 distinct public names | 18 | 14,520 |
| Snapshot with 64 cached labels | 20 | 23,752 |
| Refresh 64 unchanged labels | 326 | 31,280 |
| Change 64 labels, borrowed output | 347 | 62,065 |
| Change 64 labels, owned output | 410 | 322,822 |

A local status edit replaces one device on the same public key. The
listener skips its directory scan when all changes in the observer turn
were such edits. A departure in that turn still triggers eviction in
either order. Warm allocation counts matched before and after the
change. The saved work is checking which names remain present.

An initial implementation rebuilt the worker's table and copied the
devices of each changed group. The same owned refresh needed 850
allocations and 470,462 bytes. Unchanged results still used 355 and
136,968 bytes. The example now reserves its known row counts, transfers
the validated map to the owner and encodes borrowed devices. For large
audiences the choice of transport still matters. The extra 63 copies
in the owned fixture cost about 255 KiB per update.
