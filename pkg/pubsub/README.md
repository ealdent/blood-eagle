# pubsub

One owner keeps a bounded, in-process index from topic names to subscriber IDs and back. No scheduler, socket, JSON format or global registry is required.

```blood
let bus = pubsub.Bus.new(pubsub.Limits {})
let result = bus.subscribe("books:42", 7)
let recipients: Vec<u64> = []
let receipt = bus.broadcast<str, Vec<u64>>("books:42", .None, "changed", mut recipients,
    { mut out, id, _ => out.push(id); true })
```

Give each subscriber a stable ID. Subscribing twice returns `.AlreadyJoined` and creates one delivery. Use separate IDs for independent subscriptions. `check` predicts the result without mutation. Limit errors leave both indexes unchanged. Name limits count UTF-8 bytes. Zero disables the affected resource.

Use `check_topics(id, names)` to validate an exact set of subscriptions,
then `replace_topics(id, names)` to install a complete replacement.
Replacement checks again at commit time. It counts slots released when
the old set loses its last subscriber and validates every new name and
capacity before changing either index. Duplicates are rejected. Use an
empty list to remove all subscriptions for the receiver.

`broadcast` visits each current member synchronously. Pass `.Some(sender)` to exclude a subscriber. The callback borrows the message and decides whether it can accept delivery. A refusal increments `receipt.refused` and delivery continues. Avoid blocking there. For example, put the message in a bounded mailbox and disconnect lagging consumers after the callback returns. The bus does no queuing, retry, replay or inter-process replication. Delivery order between subscribers is unspecified.

`members` and `topics` borrow the indexes. `unsubscribe` removes one membership and `disconnect` removes all memberships for an ID. The last departure frees a topic slot. Calls on absent IDs are harmless.

`blood test pkg/pubsub` covers limit and delivery behavior. `blood bench -k broadcast --json` measures fan-out to 64 in-memory recipients, excluding the sender. This excludes serialization and network I/O.

## Memory for a single membership

Each topic stores its first subscriber ID directly. Each subscriber
does the same with its first topic. A second registration on either
side promotes that entry to a set. The entry uses that representation
until its last membership leaves. A second subscriber can therefore
join one shared topic without allocating a separate set for every ID.
A warmed bus can switch a single subscriber between short topic names
without a heap allocation. Longer names still need owned storage.

A promoted entry uses one extra allocation to hold its set. Keeping an
empty set inside every entry avoided that allocation but made a full
4,096-device room allocate 854,296 more bytes during setup on Blood
0.0.25. The compact representation favors rooms where many devices
follow one topic. Admission reuses both index positions after checking
every limit. Duplicate registrations still succeed as `.AlreadyJoined`,
even when either side is full.

When a topic with a table of at least 512 hash slots falls to 32
subscribers, the owner moves those IDs into a set reserved for 64. This
costs one bounded rebuild on that departure. A quiet room can keep a few
members without retaining a table sized for thousands, while ordinary
leave and rejoin cycles around 32 reuse the smaller set. This applies to
subscriber IDs within a topic. The per-subscriber topic list and the
two top-level indexes retain their usual capacity.

The [Presence fixtures](../../examples/cluster_chat/bench_presence.blood)
measure the effect across the whole tracker, including creation of device
references and diffs. Each device joins the same `books` topic. The key
width applies to the public Presence identity. These are cumulative
allocation counters, including setup only for the two fill cases.

| Operation | Allocations before | After | Bytes before | After |
| --- | ---: | ---: | ---: | ---: |
| Fill 4,096 devices with six-byte keys | 86,123 | 65,644 | 17,457,608 | 14,505,488 |
| Fill 4,096 devices with 255-byte keys | 94,315 | 73,836 | 19,620,296 | 16,668,176 |
| Leave then rejoin with a six-byte key | 27 | 22 | 5,048 | 4,488 |
| Leave then rejoin with a 255-byte key | 29 | 24 | 5,576 | 5,016 |

```sh
blood bench examples/cluster_chat -k subject_ --json > build/subjects.json
python3 tests/cluster/presence_allocations.py --subjects build/subjects.json
```

## Typed subscription metadata

Use [Senders](senders.blood) when each receiver can register more than
once on the same topic or delivery needs application metadata. The API
follows the [Phoenix sender model](https://hexdocs.pm/phoenix_pubsub/Phoenix.PubSub.Sender.html).
Each table represents one typed sender on one owner. A table can consume
messages from an independent broker, a feed consumer or a local application.

```blood
priv fn tag_bytes(tag: str) -> u64 { tag.len() }

let s = pubsub.Senders.new<str>(tag_bytes)
assert s.subscribe("orders", 7, "index") == .Added
assert s.subscribe("orders", 7, "audit") == .Added
let saved: Vec<str> = []
let result = s.broadcast<str, str, Vec<str>>("orders", .None, "paid", [],
    { mut batch, id, tag, event =>
        batch.push("$id/$tag/$event")
        .Delivered
    },
    { mut batch => saved = std.mem.replace<Vec<str>>(mut batch, []) })
assert result.delivered == 2
assert s.unsubscribe_sender("orders", 7, { tag => tag == "audit" }) == 1
assert s.unsubscribe("orders", 7) == 1
```

Each accepted registration receives one call, in subscription order
within a topic and receiver. Order across receivers is unspecified.
Excluding an ID skips all of its registrations. Return `.Delivered`,
`.Refused` or `.Filtered` for the receipt. A refusal leaves other
registrations eligible. The broadcast consumes fresh state shared by all
its calls. Cache serialized variants by every relevant metadata field.
The final callback runs once if any delivery was attempted, including an
entirely refused batch. Use an empty callback to discard the accumulator.

`SenderLimits.membership` applies ordinary bus limits to distinct topics
and receivers. The default table admits at most eight registrations per
receiver and topic, 65,536 registrations total and 1 MiB of logical
metadata. Set the size function according to the retained application
data. The table records that charge once and refunds it on removal.
Container overhead is additional. `count(topic, id)` reports one pair and
`stats()` reports both totals. Any refused registration leaves membership
and counters intact. `disconnect(id)` releases every registration for the
receiver on all topics.

[This concurrent example](../channels/publisher/senders_tests.blood)
takes one message at a time from a bounded broker inbox. It runs two
registrations and publishes one acknowledgement back to the same broker
after both finish. All callbacks run synchronously on the table owner,
outside the broker mutex. Handle any broker gap separately. Duplicate
registrations stay local to this table and never multiply network traffic
or upstream inbox admissions by themselves.

Run `blood bench -k broadcast --json` to compare the basic bus and
typed sender on 64 recipients receiving the same integer. The sender
benchmark reads a per-registration tag and finalizes a shared sum. Neither
benchmark includes inbox polling or message serialization.

## Sending a batch across a process boundary

Use `Publication` to carry a topic, event name, text or binary payload to a transport. `Outbox.new(BufferLimits {})` holds up to 256 publications or 1 MiB of logical payload and name bytes. If `offer` refuses an item, the entire batch becomes invalid. Use `invalidate()` to report a publication that could not be prepared, such as an event over the downstream transport's frame limit. In either case the box releases its queued messages immediately. The next `drain` returns `.None` and resets the box. Reset the affected links and resynchronize any replicated state before continuing. An empty healthy queue drains to `.Some([])`.

These types are optional. An in-process `Bus` does not create an outbox, serialize its messages or acquire network capabilities.

The [optional mesh package](mesh/) implements a bounded, ordered
transport for publications. It stays on loopback by default.
[Static private IPv4 addresses](mesh/#static-peer-addresses) require
authenticated links.

## Adapting a different backend

An optional [`Backend` trait](backend.blood) supplies the queue operations
used by [channel replication](../channels/backend.blood). It requires no
network, clock or scheduler capability. The backend owns connection setup,
identity verification, I/O, ordering, peer limits, wakeups and teardown.
The hub owns channel authorization, application messages and presence.

* `profile` identifies this sender by a stable node number and a fresh
  nonzero incarnation for every restart. Declare an upper bound for a
  single publication, a separate snapshot budget, and whether every
  connected peer has been authenticated. Public IDs alone establish
  no trust.
* `initialize` receives a new peer and a borrowed snapshot. Either queue
  every publication before subsequent live traffic and return true, or
  reject that peer. Never retain a borrow after returning.
* `publish` receives one owned publication. Queue it for each permitted
  current link. If an individual link cannot retain it, stop using that link and
  report `Down` before allowing it to rejoin. Keep unrelated links live.
* `reject` stops one specific origin, including its incarnation. `reset`
  stops all current links after a gap in the owner's output. Deliver a
  `Down` change for each lost owner. A reconnect begins with a new
  `Up` and a fresh snapshot.

Send the [owner loop](../channels/#using-a-peer-backend) a bounded
`Vec<pubsub.Change>` for each poll turn. The changes are `.Up(origin)`,
`.Message { origin, publication }` and `.Down(origin)` in arrival order.
If a backend already has its own native event type, implement
`pubsub.Report.change` on it. The [mesh implementation](mesh/backend.blood)
transfers the body without a second event batch. A backend must never
deliver an old generation under a replacement connection.

`pubsub.Sequence.new()` is an optional helper for transports with
numbered frames. Check the source identity separately, then pass every
frame number to `accept` in order. Process `.Next`, skip `.Duplicate`
and reset on `.Gap`. The first frame is numbered one. A new connection
has a new sequence cursor.

Queue admission says nothing about eventual delivery. Peer departures
and reconnects restore current presence. Application messages are
transient. A durable backend must decide how to handle its own replay
and deduplication before handing messages to a hub.

## Routing between authenticated peers

The [mesh](mesh/#restrict-a-link-to-selected-topics) shares every exported
topic by default. To share a subset, compile an immutable table at startup.

```blood
let routes = pubsub.PeerRoutes.only([
    pubsub.PeerRoute { node: 2, topics: [.Exact("news"), .Prefix("team:")] },
    pubsub.PeerRoute { node: 3, topics: [.All], disconnects: true },
    pubsub.PeerRoute { node: 4 },
])?
assert routes.allows(2, "team:research")
assert !routes.allows(2, "teams")
```

Each node uses its own table in both directions. The first row permits
`news` and topics starting with `team:`. The second permits all topics
and separately opts into group disconnects. The third permits neither.
A literal `"*"` is just a name. Use `.All` alone to match everything.
Topic rules apply equally to Presence, binary data and named events.

`only` requires 1 through 32 distinct nonzero nodes. Each node may list
up to 256 rules, including at most 16 prefixes. Names use 1 through 255
UTF-8 bytes. Empty names, duplicate patterns and `.All` alongside other
patterns are invalid. Exact matches are indexed. Prefixes use a bounded
scan. An unlisted node is always excluded.

A custom backend can implement [`Routed`](routes.blood) alongside
`Backend` and `Directed`. Set `Profile.routed` and `Profile.authenticated`
and return the table from `routes`. Keep that policy immutable for this
incarnation. Enforce it on every link, including initial snapshots,
direct sends and incoming publications. The hub uses the table to limit
its own work before the backend sees any bytes.

## Receiving broadcasts in server tasks

`Broker` gives an application up to 64 fixed, numbered inboxes with dynamic
subscriptions. It uses the same in-process indexes as `Bus`. The plain bus
still works without synchronization, timers or mailboxes.

```blood
let topics = pubsub.Selection { topics: ["room:books", "room:music"] }
let b = pubsub.Broker.new(topics, 2, pubsub.BufferLimits { messages: 8, bytes: 4096 })?
defer b.release()
let _ = b.subscribe(0, "room:books")
let _ = b.subscribe(1, "room:books")
let packet = pubsub.Publication {
    topic: "room:books", event: "added", body: std.bytes.of_str("{}"),
}
let receipt = b.publish(packet, .Some(0))
assert receipt.delivered == 1
assert b.receive(1) is .Message(item) && item.publication.event == "added"
```

The broker starts with no subscriptions. Receiver IDs range from zero to
`receivers - 1`. A repeated subscription is idempotent. `unsubscribe(id, topic)`
and `disconnect(id)` stop future deliveries. Earlier inbox contents remain
available. Dedicate each ID to one trusted consumer until an explicit
[handoff](#replacing-a-task-consumer). A task with a broker handle has
access to all inboxes. Applications own authorization and identity.

* `publish` sends an opaque text or binary message only to this broker,
  optionally excluding one receiver. The receipt counts admitted and refused
  recipients. A closed broker or an absent topic has no recipients.
* `receive(id)` polls once. `receive(id, timeout_ms)` can wait up to 30
  seconds on a worker or another independent task. Never wait on the owner
  that produces these messages. `.Empty` includes timeout. `.Busy` means a
  reader is already waiting for this ID. Invalid IDs and timeouts return
  `.Invalid`. Senders never wait for inbox space.
* Each inbox defaults to 32 messages and 64 KiB of logical topic, event and
  body bytes. On overflow, earlier admissions remain ordered. One reserved
  slot wakes a reader even when an oversized first publication cannot fit.
  `.Gap(n)` reports all skipped deliveries to that receiver through the
  time it consumes the marker. New delivery resumes once that receiver
  takes the marker. Other receivers drain independently. Use `stats(id)`
  to inspect pending, accepted and dropped counts. There is no replay.
* `close` rejects new subscriptions and deliveries, wakes readers and
  allows each inbox to drain before `.Closed`. Call `release` once after
  all concurrent users finish. It also discards unread data.
* Each selection has 1–64 distinct topic names of 1–255 bytes. The owner
  queue and each inbox allow 1–1024 messages and 1 byte to 4 MiB of logical data
  with a 16 MiB combined inbox byte ceiling. Container overhead and channel
  slots are additional. The broker serializes routing changes under a mutex
  and releases it before waiting, reading application data or copying an
  owned delivery for a reader.

Use `broker.replace_topics(id, names)` to change the entire subscription
set under the routing lock. Every name must belong to the configured
capture list. Each publication observes the entire old or new set.
A failure leaves the old set in place. Earlier queued messages and gap
notifications keep their original order across a successful switch.

### Sharing the owner with other work

An owner can capture application posts on a `Feed` and hand them to
`broker.collect(mut feed)` later. By default one call distributes all
pending posts to currently subscribed inboxes. A full feed with 1,024
posts and 64 readers can require 65,536 inbox offers before the owner can
check unrelated requests.

Use `Selection.batch` to cap the number of posts per collection. It
defaults to zero, meaning the whole captured prefix. Values from 1
through 1,024 limit a call independently of both queue capacities. A
single post still reaches all eligible readers in that call. Inbox
membership is sampled separately at dispatch for each post. A subscription
change between calls can affect the undistributed suffix.

```blood
let selection = pubsub.Selection { topics: ["books"], batch: 8 }
let broker = pubsub.Broker.new(selection, 2)?
defer broker.release()
let feed = pubsub.Feed.empty()
assert feed.configure(broker.selection())
assert broker.subscribe(0, "books") == .Added
// Capture with feed.binary or feed.text as work arrives.
broker.collect(mut feed)
// Use this timeout on the next poll so other ready connections run.
let poll_ms = if feed.pending() { 0u64 } else { 1000u64 }
// When the owner is about to exit, finish the entire prefix.
feed.clear_batch_limit()
broker.collect(mut feed)
```

Only the feed's selection sets this budget. Direct `broker.publish`,
`publish_owned` and individual reads on either queue are unchanged.
Keep scheduling turns while `feed.pending()` is true. Collection returns
the released bytes and message slots to capture immediately. An admitted
refill follows any older queued posts. An independent
`broker.publish` may run between any two posts to the broker. There is
no combined producer order.

If capture overflows, fresh posts count as further losses until the
entire admitted prefix reaches the broker. The collector reports those
combined losses to the current subscribers of the affected topics in the
same call that drains the prefix. This final pass can visit every selected
topic, in addition to the post budget. Each inbox keeps its own ordered
gap. A smaller batch lets other work run sooner and can increase queue
pressure and losses under sustained load.

### Stopping one task

[Phoenix.PubSub subscribes the calling process](https://github.com/phoenixframework/phoenix_pubsub/blob/v2.4.1/lib/phoenix/pubsub.ex#L173-L185).
A Blood application explicitly controls the lifetime of each task inbox.
`broker.disconnect(id)` removes current subscriptions. A task already
waiting in `receive` can still wait up to 30 seconds. To stop that
consumer before reusing its inbox, call `broker.retire(id)` instead.

* The first successful call returns true. Invalid, previously retired
  and globally closed slots return false. Stopping the reader removes its
  subscriptions, prevents new ones and sets `stats(id).retired`.
* Already accepted messages and any loss count can drain in order.
  Afterwards, `receive` and `with_delivery` see `.Closed`. A waiting
  reader on an empty inbox wakes without a synthetic public event.
  Timeouts and already running reads can still finish. Retirement never
  interrupts a borrowed callback.
* Once the old task has stopped issuing requests and finished the active
  read, `handoff` can discard the remaining backlog and open a new
  lifetime. No other receiver needs to stop. A full broker shutdown
  still prevents all future handoffs.

Stopping an empty inbox uses the reserved loss slot for its terminal
signal. No later publication can target that inbox until handoff. A
signal that arrives just as the old read times out is discarded on
handoff. No extra message slots or waiting task are required. The
[concurrency tests](retire_tests.blood) include this race, readers in
callbacks, a full gap and an independent writer.

### Replacing a task consumer

When a background consumer exits, a new task may need a clean inbox.
A normal subscription change preserves previously admitted messages.
For a new lifetime, first stop the former task from issuing more reads,
then use `broker.handoff(id, names)`. Wait for success before starting
the replacement.

```blood
let broker = pubsub.Broker.new(pubsub.Selection { topics: ["room:books"] })?
defer broker.release()
let _ = broker.subscribe(0, "room:books")
let _ = broker.publish(pubsub.Publication {
    topic: "room:books", event: "changed", body: std.bytes.of_str("{}"),
})
let .Ready(old) = broker.handoff(0, ["room:books"])? else { return }
assert old.pending == 1 && old.gap == 0
assert broker.receive(0) is .Empty
```

* `.Ready(previous)` returns the old counters, including discarded message
  count `pending`, logical `bytes` and an unconsumed loss count `gap`.
  The inbox now has the entire requested subscription set, zero counters
  and no old backlog. Pass `[]` to reopen an empty, unsubscribed slot.
  The same topic checks as `replace_topics` apply. Only `handoff` can
  reopen a retired inbox.
* `.Busy` means a receive is waiting, taking ownership or running a
  borrowed callback. Wait for it to finish. A busy result or an
  `InboxChange` error leaves routes, data and counters intact. A closed
  broker still permits draining earlier deliveries.
* The routing lock covers the switch and moving up to 1,024 message
  descriptors plus one gap marker. Payloads and shared references are
  released after unlocking. Other readers keep their own deliveries.
  Each publication falls on one side of the switch. A `Feed` waiting
  for collection still selects recipients at dispatch time.

The broker cannot revoke a task's copy of a message or prevent an old
task with a shared handle from making a new request. A handoff manages
one trusted inbox. Applications still enforce access and coordinate task
lifetimes. See [the HTTP example](../../examples/publisher_chat/#local-server-subscriptions)
for a blocked reader and a replacement after peer restart.

### Reading directly on the owner

A single owner can call `feed.receive()` to take one event without
creating a broker or task inboxes. `.Message(item)` returns the next
broadcast and frees its byte budget. `.Empty` means the feed has no
events or pending loss. Once the accepted messages are exhausted,
`.Gap(n)` reports the total number missed across the selected topics.
A pending gap keeps later publications from crossing the loss.
Use `broker.collect(mut feed)` for per-subscriber loss instead.
Both APIs drain the same queue. Choose one consumer for a feed.

Use `feed.find(topic, event)` to check queued publications without
copying or consuming them. The scan allocates no heap memory and is
bounded by the configured message count. It returns `.Present` for any
queued match and `.Unwatched` for an unselected topic. When no event
matches, `.Gap(n)` reports loss on that topic only. `.Absent` means the
topic was watched and has no pending loss. The next `receive()` still
reports any queued deliveries before a combined gap.

For a synchronous selective read, call
`feed.take_where<T>(topic, event, choose)`. The callback borrows each
matching `Broadcast`. Return `.Some(value)` to consume one event and get
`.Ok(value)`, or `.None` to keep scanning. A callback failure leaves the
queue untouched. A miss returns `.Err(.Unwatched)`, `.Err(.Absent)` or
`.Err(.Gap(n))` with the same topic-specific loss rules as `find`.
A successful read frees one event's byte budget. Skipped broadcasts
retain their order and pending losses stay unacknowledged. This may
move every earlier entry in the bounded queue. Use `receive` for FIFO.
See the [byte and origin checks](select_tests.blood).

### Inspecting a delivery in place

Use `with_delivery` to read a message without retaining the entire body.
The callback sees every outcome of `receive`, including empty, closed or
invalid mailboxes and gap counts. Return an owned result to the caller.

```blood
let size = b.with_delivery<u64>(0, { result =>
    if result is .Message(message) { message.publication.body.len() }
    else { 0u64 }
})
```

An optional final timeout uses milliseconds and the same 30-second
ceiling as `receive`. The callback runs on the consumer's task without
the routing lock. It can publish or read another inbox. Its own inbox
returns `.Busy` to a second reader until the callback returns. A message
counts against that inbox's byte and message limits during inspection.
Allow room for follow-up work if publishing from a callback. A gap
is retired before inspection, so subsequent losses start a new count.

With two or more eligible receivers and at least 256 logical bytes,
`Broker.publish` copies a borrowed publication once into an immutable
shared handle. `Broker.publish_owned` consumes a publication and can
move its existing body into that handle. A reader using `receive`
takes ownership if it holds the final reference.
Other calls to `receive` create an independent mutable copy on that
consumer's task. Smaller messages and single eligible readers keep
independent storage. Each receiver pays the full logical byte charge in
all cases. Unread handles are released at broker teardown.

The `broker_` layer benchmarks compare one and many readers with 16-byte,
1 KiB and 16 KiB bodies. Each iteration publishes one message and reads
it on every receiver. Run `blood bench bench/layers -k broker_ --json`
to compare owned and borrowed reads, including all copies and accounting.
Use `python3 tests/cluster/broker_allocations.py report.json` to check
the allocation counters. The following measurements use Blood 0.0.24
on x86-64 Linux. Each cell shows allocations and heap bytes per iteration.

| Recipients × body | Owned before sharing | Owned with sharing | Borrowed with sharing |
| --- | ---: | ---: | ---: |
| 1 × 16 KiB | 1 / 16,392 | 1 / 16,392 | 1 / 16,392 |
| 16 × 16 B | 16 / 512 | 16 / 512 | 16 / 512 |
| 16 × 1 KiB | 16 / 16,512 | 17 / 16,632 | 2 / 1,152 |
| 16 × 16 KiB | 16 / 262,272 | 17 / 262,392 | 2 / 16,512 |
| 64 × 16 KiB | 64 / 1,049,088 | 65 / 1,049,208 | 2 / 16,512 |

Sharing costs one 120-byte handle when every receiver needs to retain an
independent copy. It moves those copies off the publisher's routing lock.
Use borrowed reads for parsing or aggregation, especially on large bodies.
Rejecting an oversized publication at all sixteen inboxes allocates
nothing in both versions. Opening and releasing 64 mailboxes used
80 allocations and 57,304 bytes in both versions, counted separately
from steady-state sends. The 256-byte threshold keeps small posts on
the direct path and bounds the handle cost relative to a saved copy.
These fixtures count allocations. They do not measure task scheduling
or network latency.

### Receiving channel traffic

An optional [channel attachment](../channels/publisher/) captures selected
public application broadcasts, even on a node with no local socket members.
An independent owner can instead configure a `Feed`, stage `text` or
`binary` events and call `broker.collect(mut feed)`. A feed records each
selected event once. Once it overflows, all later selected events in that
batch count as skipped by topic until collection. The broker samples
membership when dispatching each event and reporting losses. Deliveries
retain sender order within the batch, including an optional remote node
and incarnation. Feed gaps report local admission losses only. They cannot
count broadcasts missed while a peer was offline.

### Transferring an existing message

When a task has finished constructing a message and will not reuse it,
call `broker.publish_owned(move post)`. An optional second argument
`.Some(id)` skips that task receiver just like ordinary `publish`.
The broker samples eligibility under the routing lock. For a single
subscriber it can transfer the entire publication directly. For a
larger message the same rule applies when only one reader has space.
If at least two are eligible, they share one handle instead. Small
messages sent to several subscribers keep independent copies. If a
producer supplies a body with spare vector capacity, the broker uses
the ordinary borrowed path to avoid retaining a large scratch buffer.

`broker.collect(mut feed)` uses this path automatically. The feed
still copies the bytes during capture, since the producing handler can
reuse them. The broker can then move that staged body without allocating
a second payload under the routing lock. The logical byte limits for
each recipient, exclusions and loss markers are unchanged. A reader
that needs mutable ownership may still pay for an independent copy.

See the [ownership tests](transfer_tests.blood) and the
[owner benchmark](../../examples/publisher_chat/bench_inbox.blood).
Run the allocation check with

```sh
blood bench examples/publisher_chat -k task_feed_ --frozen --json >build/inboxes.json
python3 tests/cluster/feed_allocations.py build/inboxes.json
```

## Addressed peer delivery

A backend can separately implement [`Directed`](directed.blood) to route
an application event to one authenticated peer. The existing `Backend`
interface stays unchanged. Check both fields of `Origin` against the
currently open link immediately before enqueueing. Refuse a missing,
stale or overloaded target. Never retry on another link or publish
generally. The [mesh adapter](mesh/backend.blood) checks its configured
protection and calls `Mesh.send_to` on that incarnation.

`Outbox.offer_to(remote, move packet)` records one destination at the
current position in the same queue as ordinary traffic. Admission charges
the usual message and byte budgets. An early refusal leaves the existing
queue intact. A later ordinary overflow still invalidates the entire batch,
including any directed entries.

Use `Outbox.flush_directed` for a mixed batch. It requires an authenticated
adapter, preserves order and calls `reject` only for a refused destination.
An invalidated batch resets every peer. A legacy `drain` on a directed
batch deliberately yields a gap to prevent accidental disclosure. See the
[channel integration](../channels/directed.blood) for an owner that tests
`directed()` before choosing a drain path.
