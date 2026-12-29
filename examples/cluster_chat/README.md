# Local cluster chat

Use a trusted developer machine and disposable messages only. Local programs
can claim any configured peer ID in default cleartext mode. See
[encrypted links](#encrypted-links) for a protected example. By default, every published body and
self-selected display name goes to all configured nodes.

Build once from the repository root.

```sh
blood build cluster_chat.main -o build/cluster_chat
```

Run one command per terminal.

```sh
BLOOD_NODE=1 BLOOD_PORT=4141 BLOOD_PEER_PORT=4241 BLOOD_PEERS=2=4242 build/cluster_chat
BLOOD_NODE=2 BLOOD_PORT=4142 BLOOD_PEER_PORT=4242 BLOOD_PEERS=1=4241 build/cluster_chat
```

For more nodes, list every other node in `BLOOD_PEERS` as comma-separated
ID and port pairs, for example `2=4242,3=4243`.

Point a Phoenix v2 client at `/socket` on either HTTP port and supply a
`name` parameter. Join `room:books` or an edition-specific topic such as
`room:books:42` (0 through 65,535). The server broadcasts `message` objects
or bytes to all subscribers and `typing` to the other subscribers. Sending
`away` updates that device's presence metadata. Stop a process with Ctrl+C
to print the link counters. Restart it and join again to see the other
node's surviving devices.

Run the multiprocess tests and latency probe separately. They bind fresh
loopback ports and start their own listeners.

```sh
python3 tests/cluster/peers.py build/cluster_chat
python3 tests/cluster/bench.py build/cluster_chat
python3 tests/cluster/scaling.py build/cluster_chat --samples 100 >build/cluster-scale.json
```

See [cluster](../../pkg/channels/cluster/) for the ownership, limits and
delivery model.

## Subscriber preferences

Join `room:books` with `{"delivery":"private"}` for an `addressed`
push containing the reader's name and the original JSON object. Binary
messages retain their bytes and use the same private event name. A
`"muted"` subscriber skips messages. A `"normal"` subscriber receives
the shared broadcast. Each mode still receives typing and presence events.

For private JSON the [outgoing callback](delivery.blood) borrows the
shared message and the reader's name until serialization finishes.
Only the private output survives that callback. The example uses a
write-only JSON type for this projection. It passes each dynamic value
to the standard encoder and writes only the two fixed field names and
punctuation itself. [The native check](delivery_tests.blood) compares
the result byte for byte with an owned record. The
[64-reader measurement](../../bench/results/3eb734a/) shows how much
allocation this avoids. Keep the common broadcast path when all readers
can receive the same message.

For a temporary membership join with `{"delivery":"once"}`. When any
reader pushes `finish_chapter`, the owner broadcasts `chapter_end`.
A one-chapter reader gets a graceful channel close. A reader choosing
`{"delivery":"refresh"}` receives a channel error and Phoenix tries a
fresh join. Both [decisions](../../pkg/channels/#end-one-channel-from-a-broadcast)
suppress that broadcast for the selected reader. Ordinary members receive
`chapter_end` and stay joined. These are public demo preferences. A
chapter ending carries no access rights. The [native measurement](../../bench/results/149d704/)
compares ordinary broadcasts to a round where sixteen of sixty-four
readers end their membership and immediately join again.

Push `preferences` with a new `delivery` value to change just this
membership. A join that omits `delivery` uses the plain broadcast path
until rejoining. A fresh join uses its supplied parameters. The example
does not store preferences across joins. Public replication excludes credentials, preferences,
acknowledgements and private replacements. The optional
[private poll exchange](#sharing-a-long-poll-endpoint) transports the
resumption request and client-visible response. The original broadcast is
shared between the trusted peers.

```sh
python3 tests/cluster/intercepts.py build/cluster_chat
npm --prefix tests/chat ci --ignore-scripts
CHROMIUM_PATH=/usr/bin/chromium python3 tests/cluster/browser.py build/cluster_chat
```

The first check also runs as part of `tests/cluster/peers.py`. The browser
opens a same-origin page on each node and uses the official Phoenix client
to verify WebSocket and long-poll delivery across the link. It also
checks that updating and removing a second device leaves the other
node's device visible under the same public name. It then ends a chapter
twice, switching which of the two transports should close or recover.
Both readers must still be able to use a second room on their original
connection. All remaining members must agree on the refreshed device.

### Count messages per reader

A reader can receive a running total instead of every message body.
Join the books room with `delivery: "summary"`. On a sibling alerts
panel, opt in with the panel's own `preferences` request after joining.

```js
const room = socket.channel("room:books", {delivery: "summary"})
const alerts = socket.channel("alerts:books")
room.on("unread", ({count}) => console.log("Room messages", count))
alerts.on("recommendations", ({count}) => console.log("Panel recommendations", count))
room.join()
alerts.join().receive("ok", () => alerts.push("preferences", {delivery: "summary"}))
```

Each authorized `message`, including binary input, increments the room
count. Each recommendation visible to the panel increments its separate
count. The panel skips typing events in this mode. A local-only
recommendation changes only panels on its owner. Ordinary public
recommendations can still reach the main room.

The [outgoing rule](../../pkg/channels/#remember-a-decision-for-the-next-broadcast)
keeps only a mode and a counter. A new preference, `include_typing`
on the panel or a fresh join replaces that rule's map. The totals count
queued output during one subscription. They are unsuitable for a durable
unread count across disconnects. The [browser test](../../tests/chat/cluster_client.mjs)
resets one of four totals on two owners and checks the other recipients.
The [32-reader comparison](../../bench/results/ce9ef67/) measures the
cost of returning individual counts alongside unchanged rules.

## Skip one channel or the whole socket

A reader can join the books room and a read-only panel on the same
socket. The server authorizes the panel to follow two public events on
`room:books`. It never joins the room on the reader's behalf.

```js
const books = socket.channel("room:books")
const panel = socket.channel("alerts:books")
panel.on("recommend", book => console.log(book))
panel.join().receive("ok", () => {
  books.join().receive("ok", () => {
    books.push("typing", {})
    books.push("recommend", {title: "The Last Book"})
  })
})
```

The panel on this socket receives only the recommendation. A panel on
another socket receives both events. The sending room gets no echo of
either. [The handler](rooms.blood) uses the default socket exclusion for
typing and [channel exclusion](../../pkg/channels/#choose-which-sender-to-skip)
for recommendations. An alerts panel cannot post. Edition-specific
rooms do not feed it.

To [change the panel's filter](../../pkg/channels/#change-a-subscription-filter-without-leaving)
after it joins, call `panel.push("include_typing", {enabled: false})`.
This panel still receives recommendations. The room itself, other
panels and peer owners keep their own settings. Pass `true` to restore
typing notices. The server validates the boolean and only changes its
own private field. Rejoining starts with the original filter.

To reach readers on only this listener, push `recommend_local` instead.
It uses the same `recommend` event and local panel decision. The owner
omits that event from peer publications. Room membership still syncs.

The browser check above sends JSON and binary recommendations in
opposite directions. The wire check covers another reader on the same
listener and replaces the panel while the room stays joined.
A [16-reader measurement](../../bench/results/d4b3ac5/) compares the owner cost
with and without panels. In the room-only case both exclusion settings
allocated the same amount. Notifying the author's panel added one
allocation and 136 bytes.

## Legacy clients on a receiving node

Only the receiver needs to opt in. Set `BLOOD_LEGACY_JSON=1` to accept
Phoenix 1.2 clients and filter binary broadcasts for them. Set it to
`2` to [end the affected channel](../../pkg/channels/cluster/#channel-recovery)
so those clients can rejoin over the same transport. The default
accepts only V2. A missed event is never replayed.

The browser command above runs both policies. A Phoenix 1.8.19 sender
on the first process broadcasts 8 KiB of binary data. A modern poll
client on the second process receives the bytes. Phoenix 1.2.1 readers
on that process either keep their original joins or rejoin with fresh
Presence references. A second room on each connection stays joined.
The clients must agree on the same devices before the test finishes.

See [successful broadcasts with and without recovery](../../bench/results/56a3320/)
for two-node delivery times, allocation checks and the reproduction steps.

## Recovery and relay cost

The peer suite occupies 270 independent topics before a second process
appears. It checks the first, middle and final rooms, stops that process,
changes a local device during the interruption, then starts the peer again
and verifies its new snapshot. Run just that case with
`python3 tests/cluster/snapshot.py build/cluster_chat`.

A separate case in the same peer suite interrupts an owner after its
first page, reconnects that owner with the same process identity, sends
two pages for one display name and follows them with an update. An
existing WebSocket and a late long-poll reader must agree on the two
surviving devices and their final departure.

The scaling probe holds reader count constant across one, two and four
processes. A fourth case leaves every subscriber on one of four nodes.
The reported latency includes delivery and validation at all readers.
Linux scheduler samples include a final control event that confirms
the otherwise idle nodes consumed prior frames. Each result includes the
raw samples and CPU measurements for each owner and the Python driver.
The driver waits for each delivery before submitting another publication,
so this measures the round trip, with no backlog. For a network-independent
comparison, `blood bench bench/layers -k peer_relay --json` exercises
validation and local delivery to zero, one and sixteen subscribers.

Blood 0.0.23 on Linux reported these per-publication heap allocations
for a nested object with 1,024 bytes of message text. The benchmark
includes copying the owned input and draining client mailboxes.

| Local subscribers | Before | After | Heap bytes before | Heap bytes after |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 10 | 1 | 7,749 | 1,544 |
| 1 | 11 | 2 | 9,293 | 3,088 |
| 16 | 26 | 17 | 32,453 | 26,248 |

The former path decoded a JSON tree and encoded it again for every
receiving node. The relay now validates the original bytes and skips
packet construction if nobody is listening. The final eligible reader
takes ownership of the encoded packet on ordinary broadcasts. Matching
personalization rules can still request a decoded value. Concurrent
compilations made wall-clock comparisons unreliable on this machine.

## Per-peer topic routes

Use [encrypted links](#encrypted-links) and set `BLOOD_MESH_ROUTES`
on each process before starting it. For example, with three nodes, node
1 can share only the main room with node 2 and only editions with node 3.

```sh
export BLOOD_MESH_ROUTES='[{"node":2,"exact":["room:books"]},{"node":3,"prefixes":["room:books:"]}]'
```

Use the corresponding peer IDs on the other processes. Each local table
must include exactly one entry for every neighbor. A row with a node ID
alone shares no topics. Use `"all":true` without names or prefixes to
share all topics on a link. Removing the variable restores unrestricted
routing. The example limits this JSON string to 65,536 bytes and compiles
it to [typed rules](../../pkg/pubsub/#routing-between-authenticated-peers)
at startup. The library has no dependency on that format.

```sh
python3 tests/cluster/routes.py build/cluster_chat
python3 tests/cluster/routes_bench.py build/cluster_chat --samples 500 --rounds 2
```

These commands create disposable test credentials. The first starts
three nodes, verifies routing on WebSocket and long poll, then restarts
one node to exercise snapshot recovery. The second times delivery to one
remote observer while a third process watches a different topic. It
alternates unrestricted and restricted links. Both configurations use
the same TLS topology. Receiver counts include warmup, Presence and
a final marker that follows the last publication in wire order.

## Encrypted links

For the [optional TLS adapter](../../pkg/pubsub/meshtls/), generate
disposable one-day credentials using Python 3 and OpenSSL. Each node
uses its own private directory. The directory given to the generator
must be new or empty and private.

```sh
python3 tests/cluster/identities.py build/test-identities --nodes 2
```

In separate terminals run these commands with the same compiled binary.

```sh
BLOOD_NODE=1 BLOOD_PORT=4141 BLOOD_PEER_PORT=4241 BLOOD_PEERS=2=4242 BLOOD_MESH_TLS=build/test-identities/1 build/cluster_chat
BLOOD_NODE=2 BLOOD_PORT=4142 BLOOD_PEER_PORT=4242 BLOOD_PEERS=1=4241 BLOOD_MESH_TLS=build/test-identities/2 build/cluster_chat
```

`BLOOD_MESH_TLS` selects a directory containing `listener.pem`,
`listener.key`, `ca.pem` and `peer-N.pass` for each configured neighbor
N. The certificate names use `node-N.eagle.test`. A bad credential file
prevents startup. A mismatched pair, protocol or certificate closes the
connection. These commands keep the peer ports on loopback. The
browser-facing HTTP and socket ports remain cleartext on `127.0.0.1`.

The following tests create and remove their own temporary credentials.
The browser option requires the test-only dependencies above.

```sh
python3 tests/cluster/secure.py build/cluster_chat --browser
python3 tests/cluster/bench.py build/cluster_chat --samples 1000 --protected
```

The latency probe keeps one subscriber per node. It warms up each link
before measurement, so connection setup and certificate verification
are excluded. The scripts never need an external broker or a persistent
credential store.

## Sharing a long-poll endpoint

The default setup requires sticky routing for Phoenix long-poll sessions.
To let a different listener handle a resumed GET or POST, add
`BLOOD_POLL_PEERS=2` to the encrypted node 1 command above and
`BLOOD_POLL_PEERS=1` to node 2. Each value is a comma-separated list
of configured direct neighbors trusted with client credentials and
response bodies. Use only disposable test data. Protect the browser leg
separately if you expose it outside loopback.

Keep the same public Host, Origin, path and protocol version on all
requests. A new session starts at whichever listener gets the opening
GET. Its token identifies the owner for future requests, including after
a peer reconnect. An owner restart destroys the session and requires a
fresh join. See the [private exchange limits and failure behavior](../../pkg/channels/cluster/#long-polling-across-listeners).

The browser check starts two TLS-linked servers and a local test proxy.
Every resumed GET and POST goes to the other listener. It exercises the
stock Phoenix client with text and binary messages, Presence and leave.
The process tests also cover an ungranted third listener, overlapping
GET and POST, one-sided grants, per-peer overload, orderly shutdown,
process loss and reconnection. Add `--publisher build/publisher_chat` to
the first command to exercise owner-local HTTP worker commands through
the [publisher example](../publisher_chat/).

```sh
python3 tests/cluster/relay.py build/cluster_chat --browser
python3 tests/cluster/relay_bench.py build/cluster_chat --samples 500 --rounds 3
```

The second command compares a heartbeat POST plus response GET in the
default configuration, enabled on the owner and forwarded by its peer.
Each sample includes two fresh loopback HTTP connections, Python parsing
and both listener turns. It uses no browser or simulated proxy. On
Linux the output includes time on each listener thread from
`/proc/PID/schedstat`, excluding other threads. Pass `--baseline PATH`
to compare the earlier default using a previous release binary. Use
`--prior-routed PATH` to compare all three configurations with another
build that supports routing. Multiple rounds reverse the running order on
every other repetition. See the [measured owner and forwarding costs](../../bench/results/d3b2bba/#polling-a-second-listener).

## Visibility and topic selection

The [typed topic router](../../pkg/channels/topics/) accepts `room:books`
and the `room:books:*` prefix. The handler validates the captured edition
number from 0 through 65535 before authorizing that subscription.

An ordinary join publishes the demo name. Set the join option
`{observe: true}` to receive a current snapshot without listing this
device. Send `hide` or `reveal` to change visibility while still receiving
ordinary messages, or `sync` to request a fresh local snapshot of all
connected owners. A repeated hide is harmless. A duplicate reveal and
an `away` update on a hidden device return an application error.
Usernames are public demo choices. A real application should select
tracking keys from its authenticated session and authorize observers.

## Static peer addresses

`BLOOD_PEER_IP` sets the peer listener address. Add the address before
the port for each remote entry in `BLOOD_PEERS`. Both default to
`127.0.0.1` when omitted. Any other address requires `BLOOD_MESH_TLS`
and must be in the [allowed IPv4 ranges](../../pkg/pubsub/mesh/#static-peer-addresses).
A private interface may be reachable by other hosts. Keep access limited
to trusted development nodes and use disposable data. The TLS certificate
names and pair credentials stay tied to the node IDs.

On Linux these [test credentials](#encrypted-links) also work with two
loopback addresses sharing port 4242. Start each process separately.

```sh
BLOOD_NODE=1 BLOOD_PORT=4141 BLOOD_PEER_IP=127.0.0.2 BLOOD_PEER_PORT=4242 \
  BLOOD_PEERS=2=127.0.0.3:4242 BLOOD_MESH_TLS=build/test-identities/1 build/cluster_chat
BLOOD_NODE=2 BLOOD_PORT=4142 BLOOD_PEER_IP=127.0.0.3 BLOOD_PEER_PORT=4242 \
  BLOOD_PEERS=1=127.0.0.2:4242 BLOOD_MESH_TLS=build/test-identities/2 build/cluster_chat
```

Clients still connect to `127.0.0.1:4141` and `127.0.0.1:4142`.
The [route test](../../tests/cluster/routes.py) runs the normal and
address-qualified layouts on Linux. It starts three protected nodes,
isolates topics over WebSockets and long polls, restarts one process,
checks presence convergence and binds every released endpoint again.
It uses loopback only.

## Concurrent owners and slow readers

`python3 tests/cluster/convergence.py build/cluster_chat` opens twelve
connections across three processes, split between WebSocket and long-poll.
It checks simultaneous joins and metadata replacement, then compares the
stream observed by all clients for each source owner. Ordering across
different owners is intentionally unspecified.

An additional untracked long-poll observer stops fetching results. Once
its 128-packet budget is exhausted, it must reconnect. Ordinary HTTP and
the other twelve clients continue. The test then terminates one process
abruptly and verifies that its four records disappear and return under
new references on restart. Both `peers.py` and `secure.py` include this
scenario on their respective peer transports.

Set `BLOOD_PUBLIC_PROFILES=1` to add a display name and public library
label beside each group's device metadata. The demo uses the receiving
node's label, so a client on node 1 sees `branch-1` for both local and
remote readers. The [official client test](../../tests/chat/cluster_client.mjs)
enables this option on two nodes and checks their different projections.

## Measuring Presence reads and writes

The [local benchmarks](bench_presence.blood) operate on a single owner
at its default 4,096-device limit, without starting a listener. Compare
six-byte names with 255-byte names sharing a 250-byte prefix. The fill
includes all calls to `track` and their diffs. The remaining cases exclude
initial setup and rotate through the room, reading one key, updating one
device, or leaving and rejoining at capacity.

```sh
blood bench examples/cluster_chat -k subject_ --json > build/subjects.json
python3 tests/cluster/presence_allocations.py --subjects build/subjects.json
blood bench bench/layers -k presence_large_one_key --json > build/projected.json
python3 tests/cluster/presence_allocations.py --projection build/projected.json
```

The second pair checks reads from four connected owners with 1,024
devices each. The ordinary `tests/cluster/publisher.py` run also compares
one-key HTTP queries with complete state on two TLS peers. It loads 257
devices before the second peer connects, drops to 32 on the first owner
and checks recovery after a peer exits abruptly.

## Measuring quiet rooms

The [matched release comparison](../../bench/results/63ece18/) found
that median resident memory growth fell from 73.10 MiB to 8.16 MiB.
The departure from 33 devices to 32 took longer when the owner rebuilt
its tables. The report includes that delay, total allocations and CPU time.

Run `BLOOD_ROOM_PROFILE=1 build/cluster_chat` to print a JSON report
without opening a listener. One room at a time fills to 1,024 devices
then retains eight. The owner, its subscription index and one replica
keep all 128 rooms live through the final memory sample. The profile
checks every surviving reference and its position on both owners.

```sh
blood build cluster_chat.main --release -o build/cluster_chat
python3 tests/cluster/room_profile.py build/cluster_chat --rounds 3
```

Use `--baseline PATH` to alternate fresh processes with another binary
containing the same [fixture](room_profile.blood). When comparing to an
older checkout, copy this fixture and its entry in `main.blood` there
before building both releases. The Unix driver reports cumulative
allocation and resident memory separately. Resident memory includes
allocator behavior and can be unavailable on some hosts. Each round
times all 261,120 paired changes and 128 individual departures from 33
to 32 devices. Each departure includes local removal, diff generation
and applying that diff to the replica in memory. No network, peer
encryption or JSON transport costs are included. The separate CPU
measurement covers the whole process, including startup, final
validation and the report.

The [departure profile](room_window.blood) shows whether speeding up
the drop to 32 makes another departure slower. Build both versions with
that fixture and its entry in `main.blood`, then compare fresh processes.

```sh
python3 tests/cluster/room_window.py build/after --baseline build/before --rounds 5 > build/window.json
python3 tests/cluster/room_window.py build/after --baseline build/before --rounds 5 --wide > build/wide.json
```

Pass `--peak N` for 81 to 4,096 devices per room. The default is 1,024.
`--wide` uses two 20-digit fields in every Presence reference. By
default devices have no application fields. `--status` adds a `status`
field set to `reading` for each one. The program compares both owners
with the expected remaining devices, references, fields and order
after taking the memory sample.

The [reader](../../tests/cluster/room_window.py) reports the slowest
departure per room from peak to eight survivors and separately from
80 through 16. It shows nearest ranks across rooms, the number of
times each size had the longest pause, and a distribution at every
size in the narrower range. Raw samples in `samples` are grouped
by room and then by descending survivor count. Each group of four
integers gives local nanoseconds, replica nanoseconds, combined
allocation count and combined heap bytes. Local time includes the
PubSub index and generating a diff. Replica time covers applying it.
The midpoint clock read is part of the paired duration. Compare timing
within this profile because reading clocks and counters on every
departure adds work, and exporting the series increases process CPU.

The [42-pair comparison](../../bench/results/579e876/) measured rooms
peaking at 96 through 4,096 devices. With 1,024 devices and no
application fields, storing references inline reduced the median
of the longest pauses between 80 and 16 survivors from 43.66 to
7.47 µs. The p95 of each room's longest pause over the entire drain
rose from 358.14 to 399.17 µs.

## Peer retries

The demo retries failed peer connections after 100 ms. Set
`BLOOD_MESH_BACKOFF_MS=5000` to spread repeated failed dials over
increasing delays capped at five seconds. This can delay recovery and
the next Presence snapshot. See [the retry policy](../../pkg/pubsub/mesh/).
