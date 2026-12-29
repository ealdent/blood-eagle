# Deferred channel handlers

By default, [channels](../) invokes application code on the socket owner's thread. That keeps fast events inexpensive. A delayed callback can also delay unrelated heartbeats, HTTP admission and broadcasts. This package can move connection and join lookups, client events and selected [server messages](#defer-server-messages) into one bounded pool of Blood tasks.

## Use it

Implement the shareable [Handler](api.blood) service. Each `perform` call gets a task context, the private identity accepted on connection and the authorized Phoenix message. Return an ordinary `channels.Action`. Keep final connection authorization, final join checks, leaves and unselected events in the original `channels.SocketHandler` layer.

```blood
let pool = channelwork.Pool.new(channelwork.Config {
    events: ["lookup", "announce"],
    workers: 2, max_in_flight: 8, per_channel: 2, timeout_ms: 1500,
})?
defer pool.release()
provide { Pages, Rooms, SessionGuard(store), Lookup } {
    pool.serve_on(listener, signals, socket.Options {}, http.WorkerConfig { workers: 2 })?
}
```

Open the signal watcher before forking any background tasks. Supply a [session guard](../socket/README.md#revocable-application-sessions) for revocable identities. Public sessions can explicitly use `channels.Guard.Allow`. If an application supplies a custom wire or attachment, use `pool.serve_using_on` with `socket.Wire` and `socket.Attachment` layers. The inner attachment still gets its turn after results are harvested. See the [worker chat example](../../../examples/worker_chat/) for a complete application.

## Compose a custom listener

Wrap an application-owned listener in `pool.with_workers` after opening
its signal watcher. Install the final socket policy, guard, inner
attachment and shareable `Handler` first. Blood service layers are
lexical. Provide both worker layers inside the callback so that the
listener captures them when it creates its own protocol handlers.

```blood
pool.with_workers(|| -> () {
    provide { channelwork.Dispatch(pool), channelwork.Attached(pool) } {
        http2.serve_channels_using_on(listener, signals, h2, sockets, limits)?
    }
})?
```

`Dispatch` selects jobs and forwards owner callbacks. `Attached` wires
worker completion and cancellation into the poll loop. Use the same pool
for both, with one listener per pool. Returning or failing from the
callback closes admission and joins all workers. The caller still owns
the pool and must release it. The [negotiated chat example](../../../examples/worker_chat/negotiated/)
shows TLS, WebSocket, HTTP/2 long polling and ordinary HTTP together.

When using [outgoing close or rejoin decisions](../#end-one-channel-from-a-broadcast)
on peer broadcasts, install `cluster.AttachedChannels(links)` between
`channelwork.Dispatch(pool)` and `channelwork.Attached(pool)` in the
example above, with the appropriate [peer protection](../cluster/) in
scope. That lets channel termination cancel jobs belonging to that
membership. The adapter frees waiting jobs immediately. A running job
retains its place until it reports completion. Its result cannot close,
reply to or publish from a newly joined channel, even if the client
reuses the old join reference.

A worker action may itself trigger a close. In this case the owner
keeps the action's reply ahead of the terminal packet and cancels only
the remaining work. The [cancellation tests](stop_tests.blood) cover both
cases and an unaffected sibling on the same connection.

## Behavior

1. The socket owner checks session and channel membership before invoking application code. The event name selects direct handling or worker submission. By default an empty `events` list selects every application event from a client. Phoenix heartbeats and leaves stay local. Joins are local by default.
2. Each live membership has one executing or submitted event, plus a bounded FIFO of waiting events. Events selected for workers on that same membership run and reply in order. Different channels and sessions may run in parallel. Synchronous events can overtake waiting work. Excess client submissions receive a correlated Phoenix error with reason `busy` immediately.
3. A worker calls `Handler.perform` outside all registry locks. The worker hands back one action and wakes the owner using the same poll wake channel as the HTTP pool. Each pool has its own completion queue and admission budget.
4. The owner verifies the original peer, server-issued membership generation and current session authorization again. A successful result follows normal channel behavior for replies, pushes, broadcasts, presence updates and closure. A stale result has no effects, even if the client reused or omitted its join reference.
5. A leave, replacement join or disconnect drops queued work and cancels the old generation. A client deadline returns a correlated `timeout` error even if its callback is still running. A submitted task keeps its admission slot through actual completion. Closing the listener stops admission, cancels outstanding work and joins every worker before the pool is released.

When a [large POST](../socket/#sharing-a-listener-during-a-large-post)
runs in slices, the owner dispatches each event using the current socket
and membership state. An enabled observer records `.Dispatch` on submission
to the handler, including a busy reply. Worker completion adds no second
dispatch. The POST acknowledges after the final frame has run through the
owner. A worker can still be running then. Read the correlated channel
reply for its result. [The ordering test](observer_tests.blood) checks
a state update between slices, leave, rejoin and a late completion.

## Defer server messages

A server task might ask a channel to look up a new price. If this callback
runs on the listener, another client's heartbeat waits for the lookup.
Install [DispatchInbox](inbox.blood) to move selected server messages to
the same bounded workers that process client requests. Existing inboxes
continue to run on the owner by default.

The owner calls a pure selector with a source, destination topic and event
name. The source comes from the server operation. A client sending a frame
called `change` cannot invoke a server callback.

```blood
priv fn prices(kind: channels.InboxKind, topic: str, event: str) -> bool {
    if kind == .Notify { return topic == "panel:books" && event == "refresh" }
    topic == "room:books" && event == "change"
}
```

| Source | Operation |
| --- | --- |
| `.Info` | Direct server message or delivered reminder |
| `.Cast` | One-way server request |
| `.Notify` | Private group notification for this destination membership |

Implement `Handler.inbox(ctx, identity, message, kind)`. It returns one
`channels.Action`. The default implementation does nothing. Return pushes,
state changes, broadcasts or a channel stop as appropriate. A client reply
is invalid and discards the entire action. `Handler.perform` handles only
client messages. It remains required even for a server-only pool. In that
case, a stub returning a denial makes accidental client admission fail
closed.

Install the application's ordinary `channels.Inbox`, guards and underlying
transport first. From the `pool.with_workers` callback, call a helper that
takes the pool as a borrowed parameter. In that helper, place the dispatch
layers around the publisher's listener so the owner captures them when
it wires the [publisher](../publisher/) attachment.

```blood
let rules = channelwork.InboxRules { choose: prices }
provide { channelwork.Dispatch(pool), channelwork.DispatchInbox(pool, rules), channelwork.Attached(pool) } {
    p.serve_using_on(listener, signals, options, workers)?
}
```

Use all three layers with the same pool. `Dispatch` also observes departures
and cancels outstanding work. Set `client_events: false` with an empty
`events` list to leave every client event with the original socket handler.
Unselected server events still use the owner's `handle_info` or
`handle_cast`. The adapter forwards socket ID and disconnection group
selection. The [complete wiring](../../../examples/publisher_chat/inbox_work.blood)
includes a delayed private change and a client state read.

### Ordering and backpressure

* One membership's selected messages share its FIFO, input allowance and
  deadline rules, regardless of source. Queued callbacks receive the state
  and socket fields current when their turn starts. Synchronous hooks can
  overtake them. Use [ordered server calls](#order-private-server-calls)
  to wait for a private result behind an earlier update.
* A `Publisher` ticket acknowledges placement in its own mailbox. Later,
  `Hub.info` and `Hub.cast` return `.Accepted` for worker admission or
  `.Full` for refusal. Private group receipts count admission and refusal
  per recipient. A full recipient does not stop other members.
* A callback timeout or oversized output increments the pool's ordinary
  counters. No automatic reply, retry or client error follows a server
  message. An invalid reply or stale completion counts as cancelled.
  Collect worker statistics to distinguish admission from completion.
* Replacing active private groups invalidates older notices for that
  selection, even after immediately restoring the same names. The
  [dispatch layer](dispatch.blood) returns waiting notices' credits
  immediately and preserves other messages in order. This can scan the
  affected channel's bounded queue once. Running work gets cooperative
  cancellation and holds its credit until the worker returns. With a
  one-slot limit this can still delay admission. Check `ctx.cancelled()`
  and authorization before external writes. Rejecting a result cannot
  undo a side effect.
* A separately assembled attachment can bypass the dispatch layer. The
  owner still checks the original selection before forwarding a waiting
  notice and before accepting its result. Old work can retain capacity
  longer in that case. Forward `SocketHandler.cancel_notifications` in
  custom delegating layers to get prompt cleanup.
* Group fanout creates an input for each accepted recipient. Set
  `max_input_bytes` for compact queueing and consider the
  [per-turn notification budget](../publisher/#limiting-private-callbacks-per-turn)
  when a single notification can visit many members.

### Shared input encoding

With a compact input budget, the adapter requests one JSON encoding
for selected private group recipients on the current turn. It passes
the original worker admission time through `Inbox.prepare_notification`
so the deadline includes this preparation. The selector is pure and can run
again to route the prepared data through nested adapters. An accepted
recipient gets an owned copy and pays its usual input credits, including
identity and reference fields. Rejected recipients pay no body copy.
A parked notification discards the compact text before yielding. Each
page can therefore require another encoding.

Direct client events, single-address server messages, binary notices and
pools with no byte budget keep their usual input representation. The
[allocation test](compact_tests.blood) checks rejected offers for 64
readers and ordered inputs crossing page and event boundaries.

## Order private server calls

[Phoenix 1.8.19](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L434-L460)
lets a server process ask a channel for a private result through
[`handle_call`](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L306-L325).
Blood Eagle orders the selected callbacks for one membership in a bounded
queue. Answers carry JSON and an optional channel action. The default
adapter provides no process identifier or indefinitely deferred reply.

When a producer needs a private answer from a membership, issue a
[publisher call](../publisher/#request-a-channel-result) from an
independent task. By default the owner invokes `channels.Calls.handle_call`
as soon as it takes the command. This can inspect state before an earlier
worker has finished. To order a particular request behind selected client
events, casts or notifications, use `DispatchCalls` with their pool.

```blood
priv fn read_prices(topic: str, event: str) -> bool {
    topic == "room:books" && event == "inspect"
}

// In a helper with a borrowed pool, inside pool.with_workers.
let calls = channelwork.CallRules { choose: read_prices }
provide { channelwork.Dispatch(pool), channelwork.DispatchCalls(pool, calls), channelwork.Attached(pool) } {
    p.serve_using_on(listener, signals, options, workers)?
}
```

Implement `Handler.call(ctx, identity, message)` on that pool's
`channelwork.Handler`. The callback returns `.Some(channels.Answer { value,
action })` or `.None` for an unhandled request. The action defaults to
empty. The default worker callback declines. To order this with server
messages, include `DispatchInbox` in the same block as the example's
[listener](../../../examples/publisher_chat/inbox_work.blood) does.
The pure call selector sees only the real topic and the server event
name. A client cannot reach it. Unselected calls, including direct
`hub.call`, still use the owner's ordinary handler.

### Capacity, lifetime and replies

* Worker admission, queue time, promotion, cancellation and event
  [timing](timings.blood) follow the selected membership's other jobs.
  A private call holds one extra single-use reply handle while waiting.
  The pool stores at most `max_in_flight` such handles, allocated as needed.
  Each selected worker answer uses one heap box. Ordinary event results
  keep their existing slot size. Jobs and heads add an eight-byte ticket.
  A caller waiting on that same worker pool could starve its own job.
  Use an independent producer pool, and never wait on the socket owner.
* The worker bounds the JSON answer and the action together with
  `result_bytes` and applies `result_events` to the action. The owner
  separately checks the publisher's private response budget. Returning
  a Phoenix reply is invalid. Failed validation discards the action.
  Only the waiting task receives the private result.
* Expiry can come from the worker deadline or the producer's wait.
  Check `ctx.cancelled()` before external writes. The pool skips waiting
  calls whose caller stopped waiting before promotion. A submission
  facing a full budget first reclaims abandoned waiting calls from
  that same membership. It never scans other memberships. A running
  job keeps its reservation until its worker returns. The owner drops
  effects if it sees abandonment before applying the result. A timeout
  racing an action already being committed cannot undo it.
* Leaving, rejoining and revocation block stale effects and return stale
  failures. Closing the pool wakes outstanding waiters. A publisher
  closing independently can still have admitted work in the pool.

See the [queue and lifetime tests](call_tests.blood) and
[wire checks](../../../tests/cluster/inbox_work.py).

## Slow connection authorization

Set `max_connects` to a positive number, normally below the worker count.
This delegates each new WebSocket and long-poll session to
`Handler.connect(ctx, request) -> channels.ConnectDecision`. Existing
poll requests continue through their normal guard checks. The default
worker callback denies admission when enabled. A request can contain
unverified credentials, so keep it out of logs and public state.

Use `.Reject` to deny access or `.Unavailable` for overload. For explicit
[public WebSocket errors](../socket/#public-websocket-connection-errors)
return `.Refuse(code)`. Long polls still receive a logical 403. A successful
lookup returns `.Continue(values)`. The original owner-side
`SocketHandler.connect(request)` then receives the private values in
`request.lookup`. This callback still makes the final decision. Require
the expected values, validate the original request and check for any
revocation in the meantime. Only the owner issues a peer ID. During a
lookup `ctx.peer` is zero. See [admission](../socket/#connection-admission)
for wire responses and the separate transport deadline.

The worker adapter forwards the optional
[socket lifecycle hooks](../#socket-lifecycle) to the original policy on
the reactor. A worker result alone cannot open a lifecycle. Even an
approved lookup requires final acceptance on a live connection. Once
accepted, a socket that disconnects while a join is still pending gets
one final callback after cancellation.

A connection uses the same global capacity and task timeout as other
work. The owner tracks pending and admitted clients under one peer cap.
A stream reset, transport cancellation or timeout invalidates the ticket.
The worker slot stays occupied until the operation exits. Completion on
its own never opens a socket. The waiting transport must still be live
to collect it. The join and connection limits are independent ceilings
on one shared pool. Keep their sum below the worker count if application
events must retain execution capacity during simultaneous lookups.

## Slow join authorization

Set `join_topics: ["room:slow", "project:*"]` for exact topics or
prefixes ending in a single wildcard. An empty list leaves joins on the
owner. A lone `"*"` selects all joins. Patterns use 1 through 255 bytes,
up to 256 per pool. Set `max_joins` below the worker count to leave
execution capacity for application events.

Implement `Handler.join(ctx, identity, message) -> channels.JoinDecision`.
This receives an untrusted join request with no admitted generation.
Return `.Reject(payload)` to deny the join or `.Continue(values)` to
pass a private JSON map to the owner's regular `SocketHandler.join`.
The default rejects selected joins. The owner must still authorize the
request. Keep that final check inexpensive. See [the owner
contract](../#authorize-a-join-asynchronously) for data lifetime, stale
results and replacement behavior.

While waiting, the socket can send heartbeats and use other memberships.
The pending topic receives no broadcasts or presence diffs. Unrelated
worker jobs share the global queue. A replacement cancels the previous
lookup, which can retain its slot until the callback exits. When either
budget is exhausted, a new request receives `busy` immediately. Timeouts
and oversize results are explicit denials. No pending join can promote
application work into a worker queue.

## Limits

| Field | Default | Meaning |
| --- | ---: | --- |
| `client_events` | true | Dispatch client events selected by `events`. False requires an empty list |
| `workers` | 4 | Concurrent handler tasks, 1 through 64 |
| `max_connects` | 0 | Initial connection lookups, 0 through `workers`. Zero leaves admission on the owner |
| `max_joins` | 1 | Outstanding join lookups across the pool, 1 through `workers` when enabled |
| `max_in_flight` | 64 | All waiting, executing and uncollected results, up to 4,096 |
| `max_input_bytes` | 0 | Sum of outstanding input bytes. Zero keeps decoded payloads and disables byte accounting |
| `per_channel` | 4 | Per-membership admission including the current head |
| `per_peer` | 0 | Jobs across all channels and pending joins for one session. Zero disables this extra cap |
| `per_topic` | 0 | Jobs for one exact topic across sessions. Zero disables topic accounting |
| `timeout_ms` | 5,000 | Submission through owner acceptance, 1 through 600,000 ms |
| `result_bytes` | 262,144 | Maximum combined payload and event-name bytes, up to 16 MiB |
| `result_events` | 32 | Maximum pushes and broadcasts combined, up to 1,024 |
| `timings` | false | Collect worker delay and callback duration by operation |

Set `per_peer` below the worker count to prevent a single client from
occupying every worker by joining many topics. The accounting key is
the server-issued peer ID. Two sockets with the same public identity
have separate budgets. A long-poll session keeps its budget across
HTTP connections. A pending initial connection has no peer ID and uses
`max_connects` instead. A queued event returns its slot on expiry or
cancellation. A running callback retains its slot until it exits. New
joins and selected events receive `busy` when the limit is reached.
This cap provides isolation from one noisy session. Several busy
sessions can still reach the global limit together.

Set `per_topic` below the worker count when one popular room can
occupy the pool across many sockets. For example, two workers with
`per_topic: 1` accept one deferred lookup for `room:books`. A second
reader gets `busy` for that room while a reader in `room:music` can still
submit a lookup. Several busy rooms can still fill the pool. The cap
preserves service for other topics by refusing excess work. It offers
no guaranteed execution order across rooms or clients.

A matching join lookup and a selected event share the same cap,
including events waiting behind their membership's active callback.
The key is the exact topic string within a pool, even across different
socket paths. A wildcard in `join_topics` selects jobs without grouping
different rooms together. Initial connection checks and callbacks that
stay on the owner use no topic slots. Cancellation frees queued slots
immediately. An already submitted job counts until its worker returns
and the owner collects the result, including after a timeout or rejoin.
With this cap enabled, the registry keeps one counter per outstanding
topic and forgets the key when its last job retires. Zero skips those
lookups and retains no topic names.

Worker count and the membership, peer and topic caps must fit the global budget. The result budget is checked after the handler returns, before queuing its decision or action. Continued connections and joins also respect the hub's private state byte budget. The event count applies to actions. Excess connection results signal overload. Other excess results produce a `result too large` error. Ordinary mailbox limits still apply independently to each recipient.

Call `pool.stats()` to sample aggregate counters and current admission. `pending` includes completed work awaiting delivery. `active` counts running callbacks. `connecting` and `joining` count occupied connection and join slots, including cancelled jobs until the worker returns. A completed lookup may still be denied by the owner. `peer_rejected` and `topic_rejected` count the subsets of `rejected` caused by those caps. The pool checks global and join capacity first, then peer, topic, input bytes and membership, so each refusal counts against at most one specific limit. These metrics omit names, identities, payloads or topic labels.

## Measure callback time and worker delay

Set `Config.timings` to true when creating a pool. The pool wraps the
existing [Handler](api.blood) once at startup. Applications keep their
callbacks and can take a detached sample from any task.

```blood
let pool = channelwork.Pool.new(channelwork.Config { timings: true })?
defer pool.release()
// In a reporting task, after checking operator access
if pool.timings() is .Some(sample) {
    let handled = sample.event.callbacks
    assert handled >= sample.event.worker_samples
}
```

The three fixed groups follow the worker entry points. `connect` counts
initial lookups, `join` counts selected channel authorizations and
`event` counts calls to `perform` and `inbox`. Each row has six cumulative
measurements for this pool.

| Field | Meaning |
| --- | --- |
| `callbacks` | Worker callbacks that exited |
| `callback_ns`, `max_callback_ns` | Sum and maximum of elapsed nanoseconds inside those callbacks |
| `worker_samples` | Callback entries with a recoverable submission time, including measured zero delay |
| `worker_delay_ms`, `max_worker_delay_ms` | Sum and maximum of milliseconds from the initial offer to callback entry |

Delay includes input preparation, worker scheduling, waiting for an
earlier event on the same membership and any compact JSON decoding.
Promotion preserves the initial deadline. The worker subtracts the
configured timeout from that deadline to recover the submission time.
Both readings use the same monotonic clock, each rounded down to whole
milliseconds. If you compose a listener, supply the same `std.sys.Clock`
to `pool.with_workers` and `Dispatch`. An interval shorter than a
millisecond can report zero or one. A saturated deadline, an impossible
subtraction or a start earlier than submission omits the delay sample.
A backward reading across a callback omits the entire measurement.
All counters and sums saturate.

Duration includes waiting inside the callback. Result size checks,
delivery to the owner, final authorization, fanout and socket writes
happen afterward. A refusal from a callback and a late result both
contribute. Admission refusals, jobs cancelled or expired before invocation,
inline events and heartbeats have no callback to measure. Compare with
`pool.stats()` for outcomes. The two snapshots can be taken at different
instants, and a measured result may still be queued for the owner.

With timing off, `pool.timings()` returns `.None`. No new timestamp travels
with a job. The fixed totals use 18 unsigned counters per pool and the
ordinary path has no additional clock reads or locks per job. Enabling
timing adds two clock reads and one brief registry update per invocation.
That bookkeeping shares the job deadline. The registry lock is released
before calling application code and before encoding a snapshot.

Measurements exclude names, topics, peer identifiers and payloads.
Restrict access even to aggregates. See the [protected example](../../../examples/worker_chat/#inspect-worker-timing)
and [controlled-clock tests](timings_tests.blood).

## Bound queued inputs

See the [queue measurements](../../../bench/results/8af8344/) for memory retained by waiting inputs and the latency trade-off across two payload sizes.

Use a positive `max_input_bytes` to keep queued JSON as compact text and
reject jobs whose input would put the pool over its budget. The owner
serializes a validated value before submission. The worker decodes only
when its callback runs. This reduces retention for large arrays and
objects at the cost of an extra encoding and decoding step. It preserves
duplicate object keys, member order and number spelling. Binary payloads
remain bytes.

For an event or join the charge is the payload size plus the UTF-8 lengths
of the identity, topic, event and references and the encoded size of
[private socket assignments](../#private-socket-assignments). For a connection it is the
target, origin, token, header names and values, selected subprotocol,
mount name, path parameter names and values and any initial lookup data. Each submitted job retains its charge until completion, even when
a timeout or cancellation occurred first. Waiting items release their
charge as soon as they are discarded. Excess events and joins return
`busy`. Excess connection requests receive the normal overload response.

This is a logical byte limit. It excludes runtime structures, framing,
already parsed requests, the owner's original authorization request,
mutable channel state snapshots, decoded values in executing workers and results.
Keep the transport, state, result and count limits in place as well.
`input_bytes` and `peak_input_bytes` report current and peak charges.
`input_rejected` counts the subset of refusals due to the byte limit.
All three are zero when accounting is disabled.

## Lifetime and limits of cancellation

Handlers run in structured scopes. A per-running-task cancellation check observes departure or shutdown within a nominal 20 ms interval. Cooperative waits such as `std.tasks.sleep` can end early. The listener can discard a result from an uncooperative callback, but the callback retains its slot and can delay shutdown until it returns. Bound external operations and check `ctx.cancelled()` between steps. Recheck authorization at the point of committing external effects. A rejected late reply cannot undo an earlier database write.

The queue is local to one listener and stops with it. Use separate durable work infrastructure for tasks that must survive restart. All result handling is on the socket owner, so keep result and fanout limits small enough for the application's latency budget.

## State during deferred work

The connection's immutable `message.socket_assigns` is available to
worker joins and events. A waiting job reserves the full logical charge
and reloads those fields from the live owner before dispatch. Reference-only
addresses contain no private assignments. A handler also receives a private
`message.state` snapshot for its membership.
Waiting jobs keep their input but drop the earlier state copy. When the
previous result has been applied, the owner rechecks authorization even
if the previous worker timed out. `hub.refresh_state` reloads the newest
state and revision before the next callback begins. Jobs for other
memberships do not wait for this handoff.

While a handler is running, a quick owner callback or a
[server message](../publisher/) can change the same state or delivery
policy. A worker attempting to write `update_state`, `update_assigns`,
`update_subscriptions` or `update_info_groups` with an older revision loses
all of its effects. A client request gets an application error. For server
messages the pool records a cancellation without sending a client reply.
Jobs returning no such update retain normal completion semantics. Do not refresh an already
computed action. Each source and group name in a result costs one event
plus its bytes in the worker result budget.

An inner listener attachment may close channels through its own handler.
The owner compares `hub.work_changes()` around that attachment and reconciles
pending work by generation after a departure or cancelled join. An
old job cannot consume the new generation's reservation when a client
rejoins using its previous reference.
