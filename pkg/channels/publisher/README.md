# publisher

HTTP workers and other application tasks can submit commands to a socket
owner without borrowing its live [channel hub](../). The owner wakes up,
applies a bounded batch in admission order, handles peer traffic, then serves
its waiting transports. It holds no queue lock across application callbacks.

## Wire up an owner

Create one mailbox per listener. Provide the application layers for
`channels.SocketHandler`, `channels.Guard`, `channels.Inbox`, `channels.Calls` and
`socket.Requests`. Let a shareable HTTP layer borrow the publisher. See
[the complete local and clustered example](../../../examples/publisher_chat/).

```blood
let p = publisher.Publisher.new(publisher.Config { messages: 128, batch: 8 })?
defer p.release()
let signals = std.sys.Signals.open([.Int, .Term])?
defer signals.close() ?? ()
let listener = http.listen(4160)?
defer std.sys.Net.close_quiet(move listener)
provide { Pages(p), Rooms, channels.Inbox.Ignore, channels.Calls.Ignore, channels.Guard.Allow } {
    p.serve_on(listener, signals)?
}
```

Here `Pages` and `Rooms` are application layers. The public-session guard
accepts every client and the ignore layer handles no private messages or
socket IDs. Choose a real guard and inbox for authenticated applications.
Install the signal watcher before starting any worker tasks.

For TLS, peer links or an existing attachment, provide `socket.Wire` and
`socket.Attachment`, then call `p.serve_using_on`. A service that also
uses [channel workers](../workers/) can provide `publisher.Attached(p)`
around its existing attachment and call `pool.serve_using_on`. Use a
guarded listener so pending output is checked before transmission.

## Producers

Admit commands and timers after releasing any caller-held tracked mutex.
For example, [the sample reply handler](../../../examples/publisher_chat/rooms.blood)
claims one address under a mutex, releases the lock, then calls
`p.reply`. If admission fails it restores the claim only if no newer
request has taken its place.

The first queued request, the first unverified timer and an update that
moves the earliest timer forward can wake the owner. The publisher
retains the poll wake handle under the mailbox lock. It signals and
releases the retained handle after unlocking. A concurrent
shutdown can close the poller safely. Blood 0.0.24's strict lock checker
traps both `std.sys.Waker.wake` and `release` under any tracked mutex.

| Call | Effect |
| --- | --- |
| `p.broadcast(.Local, topic, move event)` | Deliver to local subscribers, including their optional interception rules |
| `p.broadcast(.Cluster, topic, move event)` | Also send the original public event to connected peers |
| `p.broadcast_from(scope, to, topic, move event)` | Skip only the saved local membership, preserving sibling channels |
| `p.broadcast_wait(scope, topic, move event)` | Wait for [local delivery counts](#waiting-for-one-local-dispatch) |
| `p.broadcast_from_wait(scope, to, topic, move event)` | Wait for local counts or a stale-sender failure |
| `p.push(to, move event)` | Send a private push to one current local membership |
| `p.reply(to, true, move payload)` | Complete a request with its original correlation fields. Pass false for an error reply |
| `p.call(to, move event, timeout_ms)` | Request a private answer on a waiting application task |
| `p.notify(group, move event)` | Invoke each current local membership's private `handle_info` callback in this server-selected group |
| `p.info(to, move event)` | Invoke the owner's private `handle_info` callback with current membership state |
| `p.info_after(to, move event, delay_ms)` | Reserve one delayed private inbox notification |
| `p.replace_timer(timer, to, move event, delay_ms)` | Update the pending event and deadline for the same membership |
| `p.cast(to, move event)` | Queue a local one-way request for `handle_cast` |
| `p.disconnect(.Local, group)` | Close all local sockets in an application-selected public group |
| `p.disconnect(.Cluster, group)` | Also request group closure on connected, authenticated peers |

Both scopes honor the codec's [broadcast failure policy](../#recovering-a-failed-broadcast).
With `.Rejoin`, a failed common encoding increments `refused` for each
affected join. The owner retires those memberships before the next queued
command. Any pending target for the old generation becomes stale.
`.Local` still permits normal replication of the resulting Presence leaves.

An optional final argument `.Some(peer)` on a broadcast excludes that
local peer. Event names must be nonempty, at most 255 bytes and outside
the reserved protocol and presence names. Payloads are JSON objects or
binary. A received `disconnect` event is ordinary application data.

Create `to` with `p.target(peer, message)` inside `SocketHandler.after_join`
or an authorized `handle` callback. The `join` callback chooses whether to
accept a client and has no committed target. The optional `after_join`
callback sees the same parameters once the initial response is queued.
Its target allows private pushes, calls and inbox events. It has no reply
reference, so `p.reply` returns `.Invalid`.

The target captures the local peer, topic, event, membership
generation and correlation fields. Credentials, payload and private state
stay out of the target. Registration obtains a fresh 128-bit owner ID
from the system random service. The queue rejects a target from another
publisher even if its peer and generation numbers happen to match.
Capture each target on the owning listener. The application controls whether to allow multiple replies to the
same request. A delayed completion rechecks authorization and the server's
join generation, including when a client reuses its old join reference.

The inbox handles private server events through `handle_info`. Its optional
`handle_cast` handles one-way requests on the same ordered queue. The
owner rechecks authorization and the membership generation on delivery.
Both callbacks can push, broadcast, replace state or end a channel.
An unsolicited reply is rejected. Returning `.None` ignores a message.
Successful deliveries to either callback increment `Stats.notified`.
Use `call` when the producer needs an application response.

`socket_id` converts an identity to an optional **public group ID**.
If it does not match and the connection has private assignments, the
owner also checks `assigned_group(identity, values)`. This optional
callback returns an additional public ID for a subset of connections.
The broader group remains active for account-wide revocation. The
requested ID crosses the authenticated peer link and each receiver
checks it locally. Never use session tokens, passwords, headers or
private identities as group IDs. Keep these callbacks short. A local
disconnect scans the bounded peer table once. A remote batch coalesces
duplicate IDs before scanning.

## Broadcast on behalf of a channel

[Phoenix.Endpoint.broadcast_from](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint.ex#L385-L405)
lets application code name the channel process to skip. Here a server
task keeps a `Target` from the owning publisher. For instance, a job
that saved a post from `room:books` could finish with

```blood
let status = p.broadcast_from(.Cluster, to, "room:books", move event)
```

A sibling channel on the same socket may still receive the post through
its subscription. If the saved channel follows the public topic through
a subscription, the owner skips that one subscription before running
its outgoing policy. Skipped senders do not count as filtered.
The public feed and remote listeners receive the original event
once under normal delivery rules. No peer ID, generation or exclusion
travels with it. Use `.Local` to omit export. An ordinary `p.broadcast`
with `.Some(peer)` still excludes the entire local socket.

Only trusted server code should select the origin, event and public
destination. A target identifies a channel, without granting permission
to write to a topic. A private state revision does not change this
identity. The queue rejects targets from another publisher.
It charges the source topic and optional join reference in addition to
the destination topic and event. The owner checks the generation and
session when it takes the command. A revoked, replaced or departed
sender counts as stale. A full sender mailbox fails the command.
Neither case delivers to clients, the feed or replica peers. Admission
still returns a queue ticket before these checks.

## Waiting for one local dispatch

A normal `broadcast` or `broadcast_from` returns a ticket when the
publisher accepts it. The owner can still decline that command. A
server task that needs this particular post's local outcome can wait
for a [dispatch receipt](receipts.blood).

```blood
let regular = p.broadcast_wait(.Local, "room:books", move post)
let attributed = p.broadcast_from_wait(.Cluster, to, "room:books", move update)
```

Use these methods from a separate task or HTTP worker. Waiting on the
socket owner would stall the same loop responsible for the reply.
Both methods have an optional final timeout from 1 to 30,000 ms,
defaulting to one second. This bounds the reply wait after queue admission.
For `broadcast_wait`, the optional peer
exclusion comes before the timeout.

* `.Applied(receipt)` reports local socket mailbox counts. `delivered`
  counts insertions, `refused` counts failures such as a full recipient
  queue and `filtered` counts deliberate policy decisions. A post with no
  recipients can succeed with zero counts. A single socket can receive
  multiple copies through independent channel subscriptions. An excluded
  sender contributes to none of the counts.
* `.Rejected(reason)` reports admission failure. `.Failed(.Stale)`
  means the captured sender had left or lost its authorization. A full
  sender mailbox blocks the post with `.Failed(.Busy)`. The
  reply needs 24 bytes of `response_bytes` for three counters. A smaller
  limit yields `.Failed(.TooLarge)` before any delivery. Other dispatch
  errors yield `.Failed(.Invalid)`. `.Closed` reports a dropped request
  during shutdown.
* `.Timeout` asks the owner to skip a still queued post. A dispatch
  already in progress can finish after the producer stops waiting.
  Retrying after a timeout can deliver the post twice.

[Phoenix.Endpoint.broadcast](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint.ex#L368-L388)
also returns a status to the caller. Here a receipt covers only local
socket dispatch. It says nothing about client processing, network
writes, server task inboxes or peer acceptance. Cluster scope still
exports the public post under the same transient delivery rules.
Receipts share the bounded reply channel with private calls and queries.
An ordinary publication allocates no reply channel. The `answered`
statistic counts private calls and queries. Receipt-bearing posts update
the same publication counters as ordinary posts. A timeout can coincide
with an applied post.

## Private inbox groups

Authorize recipients with [Join.info_groups](../#private-inbox-groups).
For example, one HTTP worker can schedule a refresh across distinct
authorized channels without holding a return address for each view.

```blood
let result = p.notify("survey:region", channels.Push { event: "refresh" })
```

This uses one FIFO entry and charges the group name, event name and
payload once against the publisher's byte limit. The group is local to
the listener. A queued command addresses the members present **when
the owner processes it**. A channel accepted after enqueueing but before
that turn can receive it. A channel that removed the group through
`Action.update_info_groups` before that turn skips it. For a request
tied to one original membership use `p.info(to, move event)`. The owner
passes the queued binary buffer to every handler by reference through
`Hub.notify_owned`. At dispatch the owner checks size and
every generation, mailbox and session. Keep group size and handler work
small because one entry can invoke multiple synchronous callbacks.

A valid group request counts as one applied command even if the group
is empty. Each successful private action increments `Stats.notified`.
An ignored action or inactive session adds to `Stats.filtered`.
A full mailbox or invalid action adds to `Stats.refused`. No event
is sent automatically to a socket, public subscriber or peer.

### Limiting private callbacks per turn

The default `Config.notify_batch = 0` completes each group in one pass.
With 16 queued commands and 64 recipients per group, the default
limits permit 1,024 callbacks before the listener returns to socket
traffic. Choose a smaller visit budget if this delays unrelated clients.

```blood
let p = publisher.Publisher.new(publisher.Config { batch: 16, notify_batch: 8 })?
```

This visits at most eight selected memberships across all `p.notify`
commands per owner turn. A full, departed or revoked recipient costs
one visit. An empty group costs one command and no visits. The accepted
range is 1–4,096, plus zero to disable the visit limit. Once the budget
runs out the owner yields to timers, peer traffic and sockets, then
polls without delay. Selection still snapshots a whole bounded group
and prepares one shared payload. Each callback must still be quick.
This limit covers only private group notifications.

A partial command keeps its FIFO position, pending slot and original
byte charge. A producer can encounter `.Full` for longer, and later
publisher commands, including calls, wait behind that group. A callback
runs without holding the publisher lock. Only the owner handles the
[delivery cursor](../#deliver-a-private-event-over-several-turns).
On each visit it rechecks the original registration, session and
mailbox and uses the channel's current state. Joining or replacing an
info group list after selection skips that older event.

Per-recipient counters advance each turn. `Stats.applied` advances once
when the command finishes. Closing the publisher discards a pending
command once, including a partial one. An executing slice can finish.
Delivered effects remain visible and the owner drops unvisited work.

### Moving server messages off the owner

A publisher ticket admits a command to the owner. With
[deferred inbox workers](../workers/#defer-server-messages), a second
admission happens when the owner reaches a selected info, cast, timer or
private group notification. One worker queue holds selected client and
server messages for each membership. The publisher accounts for that
admission. The worker pool separately tracks expiry, cancellation, large
results and completion. A returned ticket does not guarantee delivery.

Each private group member has its own admission result. To let different
members try first under a tight shared budget, configure
[rotating group order](../#share-admission-opportunities-within-a-private-group)
on the hub. Limit group visits
per turn to spread the work of selecting members and copying inputs.
A synchronous call to inspect a channel can see the previous state while
a worker is running. For an ordered read, use a selected client event
or [private call](../workers/#order-private-server-calls) in the same
membership queue after the earlier message reaches the pool.
The [publisher example](../../../examples/publisher_chat/#server-messages-on-workers)
shows the service order and independent queue budgets.

## Capacity and outcomes

The defaults allow 256 queued commands, 1 MiB of queued data and 16
commands per owner turn. The respective maxima are 4096, 16 MiB and 64.
Data accounting includes topic, event, retained reference strings and
payload bytes, or the group ID for a disconnect. Count limits bound the
remaining per-entry overhead. One command may also be executing. A slow
recipient is subject to its own packet and byte limits.

* `.Queued(ticket)` confirms admission only. The local ticket starts at 1.
  Concurrent callers may observe acknowledgments in a different order.
* `.Full` means the aggregate limits would be exceeded. `.TooLarge` means
  the command exceeds the entire data budget. `.Invalid` rejects a bad
  event, group, payload or missing reply reference.
* `.Unavailable` rejects cluster scope on a local owner and remote
  disconnects without an authorized control transport. A configured
  cluster can temporarily have no connected neighbors.
* `.Closed` applies before attachment and after permanent closure.
  `p.close()` rejects further admission and discards still queued entries.
  Work already taken by the owner can finish. The listener closes the
  mailbox when deregistering. Release it after all producers have ended.

`p.pending()` reads queue depth. `p.stats()` snapshots depth, data bytes,
peak depth and cumulative counts. Accepted work ends up applied, stale,
failed or discarded. During a turn, totals may lag admission. Delivered,
filtered and refused count local broadcast recipients and direct output.
Private notifications also contribute to filtered and refused counts.
Notified counts accepted inbox actions. Disconnected counts local sockets
closed by local or remote controls. No counter confirms network delivery.

Cross-node fanout and group closure are transient. Set
`channels.Replication { allow_disconnect: true }` on every participating
[authenticated peer](../cluster/) and run this attachment on every owner.
A disconnected, overloaded or restarted peer can miss a command. Persist
revocations in the application's authority and check the guard on future
connections. Disconnecting alone does not ban a reconnecting client.

## Request a channel result

`p.call(to, move event, timeout_ms)` admits a local request into the same
FIFO as notifications, private pushes and broadcasts. Call it from an
independent task or worker. The owner must deliver the result. Calling
it on the socket owner would stall that owner until the timeout.

The queue uses a dedicated single-use reply channel per admitted request.
The caller receives `.Answer(value)` with the handler's JSON value.
The client receives only the handler's explicit channel effects. See
[the example's inbox and calls](../../../examples/publisher_chat/rooms.blood).

* `.Rejected(admission)` reports refusal before waiting. The deadline is
  1 through 30,000 milliseconds and defaults to 1000.
* `.Timeout` means the caller stopped waiting. An abandoned queued call is
  skipped. Work already running may finish. A timeout cannot undo external
  side effects.
* `.Closed` wakes queued callers during shutdown.
* `.Failed(error)` reports a stale or revoked target, an overloaded
  recipient, an unhandled event, an invalid action or an oversized reply.

Provide `channels.Calls.Ignore` to ignore every server request or implement
`channels.Calls` in the application.
By default `handle_call` runs on the owner with the current membership
state and correlation-free server event. Return `.None` to decline or
`.Some(channels.Answer { value, action })` to answer the producer.
The action defaults to no effects. A client reply in this action is
invalid. The response is limited to 65,536 serialized bytes by default.
`publisher.Config.response_bytes` may range from 1 through 1,048,576.
The owner checks the response limit and session before applying effects.

To order a server call after a deferred state update, install
[DispatchCalls](../workers/#order-private-server-calls) for that event
with the same pool. The producer API is unchanged. The original handler
still answers unselected calls. A second admission can fail with
`.Failed(.Busy)` at the worker queue. Both the producer's wait and
the worker's own deadline can return `.Timeout`. Keep waiting
producers separate from the worker pool they need for answers.

The same count and data budgets govern call admission. A second internal
FIFO stores only ownership handles, one per waiting call, and is bounded
by the message count. `answered` counts direct answers and reads.
`deferred_calls` counts private requests accepted by the worker adapter
and contributes to `applied` at handoff. Check the worker counters and
the caller's result for completion. `timeouts` counts waits that expired,
including worker deadline failures, and can overlap direct answers if
an already running callback finishes late. A cancelled queued command is
counted as stale. Neither a socket nor another caller can consume the
abandoned result.

## Read a public presence snapshot

A trusted worker can request the current public groups on a topic. Use
`p.presence("room:books")` for the room or
`p.presence("room:books", .Some("sam"), 3000)` for one public key with a
three-second deadline. Both forms share the command FIFO, count and byte
limits, single-use response handles and cancellation rules of `p.call`.
Do not wait on the owner. Authenticate and authorize the caller before
exposing any results through HTTP.

The owner reads local devices and attached replicas at the time it handles
the query. This takes no peer round trip. Changes on another node become
visible when replication catches up. The request creates no client,
membership or publication.

* `.State(text)` contains a complete JSON object in the same format as a
  client snapshot, including any configured public profile fields. The
  keyed form keeps the same outer object. A missing topic or key yields
  `{}`. Neither form exposes private channel state, headers or credentials.
* `.Failed(.TooLarge)` means the complete response would exceed
  `Config.response_bytes`. The owner returns no partial result and leaves
  connected clients alone. The keyed form skips other devices before
  grouping and size checks.
* `.Rejected(admission)`, `.Timeout` and `.Closed` follow the call contract.
  Topic and optional key must each be 1 through 255 UTF-8 bytes.

The [HTTP example](../../../examples/publisher_chat/pages.blood) passes
these JSON bytes directly into a private, uncached response.

## Resolve public Presence fields in a worker

Enable [background profiles](../PROFILES.md) for a fixed set of watched
topics. After an inbox notification, an independent worker can request
`p.profile_ticket(topic, timeout_ms)`. A `.Ready(work)` reply contains
a topic and the complete public keys under `Config.response_bytes`.
`.Rejected`, `.Timeout` and `.Closed` work like other publisher calls.
`.Failed` reports `.Unhandled` outside the watch, `.Busy` for an
unflushed topic or `.TooLarge` for a missing or oversized snapshot.

Build a `Map<str, presence.Profile>` and call
`p.apply_profiles(move work, move rows)` on that same publisher. The
second operation confirms admission only. A newer lookup always
invalidates older results. By default a change to any device does too.
A lookup can follow
[local edits](../PROFILES.md#keep-a-lookup-through-local-status-edits)
or [device changes that preserve every public name](../PROFILES.md#keep-a-lookup-while-names-stay-the-same).
The owner sends changed groups to its own clients, keeps the raw observer
and other owners independent and records the result in ordinary counters.
See the
[dedicated worker](../../../examples/publisher_chat/profiles.blood).

## Delayed private messages

Enable `publisher.Config { timers: 128 }` for one listener. A producer
with a `std.sys.Clock` can then schedule the same private inbox event
as `info` after a delay. Create the target in an authorized callback.
The [example](../../../examples/publisher_chat/) uses a target saved
when the channel joined.

```blood
let change = channels.Push { event: "recheck" }
let outcome = p.info_after(to, move change, 250)
if outcome is .Armed(timer) {
    // Save the handle if this task might cancel the reminder.
    let stopped = p.cancel_timer(timer)
    assert !stopped || !p.cancel_timer(timer)
}
```

A successful `.Armed(timer)` reserves capacity until cancellation,
departure, shutdown or delivery. `timer.ticket()` supplies a local
sequence number. Keep the actual `Timer` handle for cancellation.
`p.cancel_timer(timer)` returns true once if the timer is still queued.
It returns false after the owner claims the timer, after cancellation or
when another publisher owns the handle. Reusing a slot never revives a
previous handle. There is no automatic repetition or durable history.

| Setting | Default | Limit |
| --- | --- | --- |
| `timers` | 0, disabled | 4,096 pending timers |
| `timer_bytes` | 262,144 | 1 through 16,777,216 total target and event bytes |
| `timer_batch` | 8 | 1 through 64 callbacks in one owner turn |
| `delay_ms` argument | Required | 1 through 86,400,000 milliseconds |

`.Disabled` means the active owner has no timer capacity configured.
`.Invalid` covers an out-of-range delay, unsupported event, invalid
payload or mismatched owner. `.Closed`, `.TooLarge` and `.Full` have
the same meanings as for immediate commands, using separate limits.

The owner handles one immediate command batch, then due timers, then
the inner attachment. Future timers never hold an ordinary queue slot.
One indexed [Blood timer heap](https://github.com/anomalyco/blood/blob/v0.0.25/std/sys/timer_heap.blood)
feeds the listener's next poll deadline. Each timer uses a reusable slot.
Earlier deadlines run first. Equal deadlines follow slot order. A busy
owner can run a callback late. No timer owns a sleeping task.

The owner checks each new target and revisits active timers after a
membership departs. An old address cannot reach a new join even if both
clients use the same reference. At delivery `Hub.info` checks session
authorization again and reads current private state. No publisher lock
spans an application callback. Timer notifications stay local. A resulting
channel action can still broadcast according to normal policy.

`p.timer_stats()` reports timer depth, logical data bytes, peak depth,
admissions, refusals, cancellations and outcomes. `stale` includes
departed targets, revoked sessions and ignored events. `failed` includes
malformed actions or full recipients. The listener discards pending
timers on close. In-flight callbacks can finish. The ordinary command
counters and `pending()` exclude timers.

### Replace a pending notification

An editor can ask for one check after a burst of changes. On the first
change, save the handle from `info_after`. On the next change, replace
that pending event in one operation. Cancelling first and requesting a
new timer separately would let another producer claim the free slot.

```blood
@derive(std.Json)
struct Revision { version: u64 }

let body = channels.Payload.json(Revision { version: 42 })
let latest = channels.Push { event: "check", payload: body }
let result = p.replace_timer(previous, to, move latest, 250)
if result is .Armed(next) {
    assert next.ticket() > previous.ticket()
    // Retain next for another change or cancellation.
}
```

The prior handle and an authorized `Target` for the same live join are
both required. A subsequent request on that membership can carry a new
reply reference. The original target stays with the timer. Delivery is
still a private inbox call and cannot acknowledge either request.
A successful replacement installs a fresh ticket. Concurrent changes
with the old handle have at most one winner. An earlier deadline wakes
a sleeping listener. Moving a deadline later can cause one early poll.

The slot stays reserved, even at the timer count limit. The byte check
uses the original target and the new event in place of the old one.
A rejected change leaves a still-pending notification in place. The
usual event, delay and publisher limits apply. `.Invalid` also covers
a stale handle, another publisher or a different membership. An owner
can claim a timer at its deadline before a replacement arrives. Once
claimed, that event cannot be withdrawn. If a membership ends before
the producer observes it, the owner still discards the stale target.

`timer_stats().armed` includes each successful replacement.
`replaced` counts the superseded notifications separately from explicit
cancellations. No automatic timeout is installed on every channel.
Applications choose when to update a reminder, for example on the same
activity that would refresh a [Phoenix channel timeout](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L417-L431).

See the [concurrency tests](replacement_tests.blood) and
[HTTP example](../../../examples/publisher_chat/#replace-one-reminder).

## Subscribing without a socket

Use a [PubSub broker](../../pubsub/) when application tasks should consume
broadcasts without opening WebSockets or polling a hidden client. Attach
one broker per listener, outside its peer attachment. For example, given an
existing `socket.Wire`, `socket.Attachment` and application callbacks, create
the broker before the listener and pass it to a helper.

```blood
let selection = pubsub.Selection { topics: ["room:books"] }
let broker = pubsub.Broker.new(selection, 2)?
defer broker.release()
let _ = broker.subscribe(0, "room:books")
let _ = broker.subscribe(1, "room:books")
listen(p, broker, listener, signals)?
```

Inside the helper, borrow `p: publisher.Publisher` and
`broker: pubsub.Broker` as function parameters so the owner and worker
can safely share them. Here `Pages` is an application HTTP layer.

```blood
provide { Pages(p, broker), publisher.Subscribed(broker) } {
    p.serve_using_on(listener, signals)?
}
```

The owner collects selected events from the [hub](../server_messages.blood)
at the end of each turn, including the final shutdown flush. Deregistering
the attachment closes the broker and wakes readers. An owner can attach a
broker only once. A task calls `broker.receive(id, timeout_ms)` to receive
`.Message(item)`, `.Gap(count)` or a status. Use a positive timeout only
on an independent task. No consumer callback runs on the socket owner.

For read-only consumption, call
`broker.with_delivery<ResultType>(id, callback, timeout_ms)` on the
consumer task. The callback sees the same outcomes while holding its
own mailbox slot. Other inboxes and publishers continue independently.
Large messages share one immutable payload across eligible inboxes.
See the [mailbox contract](../../pubsub/#inspecting-a-delivery-in-place)
for per-reader accounting and the
[HTTP consumer](../../../examples/publisher_chat/subscriptions.blood)
for a JSON response built directly from borrowed bytes.

* Both local and cluster application broadcasts carry the original
  public event, before any receiver-specific filtering or rewriting.
  Consumers must be trusted with that topic. Socket exclusions do not
  exclude broker receiver IDs. The two ID spaces are independent.
* A relayed broadcast includes `item.remote`, the sending node and
  incarnation. A locally produced broadcast has no remote origin.
  Receiving a peer message never forwards it again.
* The feed ignores private pushes, replies, heartbeat responses, control
  frames, presence changes and reserved event names. Public metadata
  changes have a separate [presence observer](../socket/presence.blood).
* Local broker delivery is independent of client queue admission and
  peer availability. Existing publisher receipts count socket recipients
  only. Inspect the receiver's own statistics for subscriber losses.
  A standalone `broker.publish` sends only to server tasks.

Set [`pubsub.Selection.batch`](../../pubsub/#sharing-the-owner-with-other-work)
to limit how many captured posts `Subscribed` distributes on a listener
turn. For example, 8 posts can produce up to 512 inbox offers across
64 tasks. The listener checks other ready connections and immediately
polls again while capture has work. The final turn at orderly shutdown
lifts the limit before closing the broker so accepted posts can drain.
This bounded final collection runs even after a socket close deadline.
A small batch can increase the wait for the last reader. It does not
budget application callbacks, client fan-out or a cluster's transport.
The default of zero distributes all pending posts each turn. The separate
`publisher.Config.batch` controls how many producer commands the owner
applies. One command can capture several posts.

When wrapping `Subscribed` in a custom attachment, delegate `pending`
and `turn` even if the current poll returned no events. Apply any local
publications before delegating so the collector can see them on the
last turn.

The [publisher example](../../../examples/publisher_chat/subscriptions.blood)
has two independent HTTP consumers. Use your own worker or task interface
instead if your application has no administrative HTTP endpoints.

## Sending to one authenticated peer

A worker can query `p.destinations(timeout_ms)`. The reply contains current
public node numbers and incarnations, bounded by `response_bytes` at 16
logical bytes per entry. An empty list means the adapter supports directed
messages and currently has no peers. An unsupported adapter, including a
plain loopback mesh, returns `.Rejected(.Unavailable)`. A server subscriber
can also use the `remote` origin from an incoming public message.

With [per-link routes](../cluster/#per-peer-topics), call
`p.destinations_for(topic, timeout_ms)` to restrict discovery to peers
permitted to receive this topic. The unfiltered query still lists all
connections, including control-only peers. The publisher copies the
listener's fixed table at startup. A directed send to an excluded peer
returns `.Unavailable` before occupying a queue slot. The hub and
transport check the route again independently.

Pass one origin to `p.broadcast_to(remote, topic, move event)`. The command
charges 16 additional logical bytes for the address. Its ticket confirms
local queue admission. The hub checks membership and incarnation when it
drains the command. A stale target increments `stale`, a refused output
increments `failed` and a successful enqueue increments `applied`. No
local socket receives it, so local `delivered` stays unchanged.

The transport checks the incarnation again at enqueue. The destination
can still disconnect after admission. There is no remote acknowledgement,
retry, replay or delivery to a replacement lifetime. Use a regular local
broadcast to target this owner.

## Tracking an application task

An application worker can publish one device under a public key without
opening a socket. Enable a bounded lease table when creating the publisher.

```blood
let limits = channels.LeaseLimits { entries: 128, bytes: 131_072, batch: 8 }
let p = publisher.Publisher.new(publisher.Config {}, limits)?
defer p.release()
```

Inside a worker with a borrowed `p` and a live owner, keep the issued
handle private. This example creates a 30-second lease and explicitly
releases it. Replace the assertions with your application's failure policy.

```blood
let task = channels.Tracking { key: "exporter" }
let .Done(.Tracked(handle)) = p.track("room:books", move task, 30_000) else { return }
let fields: Map<str, std.json.Value> = Map.new()
fields.insert("status", .Str { value: "running" })
assert p.update_presence(handle, move fields, 30_000) is .Done(.Updated)
let edit = channels.PresencePatch {}
edit.put.insert("step", .Str { value: "upload" })
assert p.patch_presence(handle, move edit, 30_000) is .Done(.Updated)
assert p.renew(handle, 30_000) is .Done(.Renewed)
assert p.untrack(handle) is .Done(.Untracked)
```

`patch_presence` merges [selected fields](../patch.blood) on the owner.
The queue charges the edit while the lease and tracker budgets use the
resulting record. Set `expected_ref` to compare against a specific public
device reference. A mismatch returns `.Failed(.Conflict)` and keeps the
lease active. A successful patch renews its deadline and counts as one
update. A rejected edit leaves the existing live deadline untouched.
Other callers can edit unrelated fields concurrently. To replace entire
metadata, continue using `update_presence`.

These calls wait for an owner reply. Use an independent task, release
caller-held locks first and pass a final timeout in milliseconds if the
default 1 second is unsuitable. Timeouts must be 1–30,000 ms. Queue
admission failures return `.Rejected`. Tracking failures return
`.Failed`. `.Timeout` cancels a queued operation, though a callback may
have already started. The owner immediately drops a new registration if
its reply port is already closed. An unclaimed registration still has a
finite deadline. Shutdown releases waiting callers with `.Closed`.

A renewal preserves metadata and its current `phx_ref`. Replacing metadata
also starts a new deadline and emits an ordinary update with
`phx_ref_prev`. Untracking or expiration emits a leave. Sockets and tasks
can share a public key. Each handle affects only one local device and
fails after expiry, slot reuse or listener replacement. The caller owns
the task lifecycle. Use explicit release on completion and a heartbeat
interval shorter than the lease for long work. The deadline covers a
caller that exits without releasing. There is no process monitor.

The deadline starts on the owner turn that applies a request and accepts
1 ms through 24 hours. Deadlines use the listener's monotonic poll clock.
The owner handles a bounded batch of expirations per turn before draining
new commands. Extra batches request an immediate next turn. There is no
one-task-per-lease timer. Event delivery still depends on scheduling and
client or peer queue capacity.

`entries` defaults to zero, disabling the feature. Enable 1–4096 entries
with 1 byte to 16 MiB of combined topic, key and encoded metadata bytes
(default 256 KiB). `batch` accepts 1–64 and defaults to 16. Tracker limits,
including per-device metadata and total subscriber counts, also apply.
Protocol references and container storage are additional. Query
`p.lease(.Status)` for active entries and byte, issuance, update, renewal,
release, expiration and shutdown counts. The [example](../../../examples/publisher_chat/leases.blood)
stores at most one private capability per reusable slot.
