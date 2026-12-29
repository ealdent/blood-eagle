# channels

Transport-independent Phoenix Socket v2 and legacy JSON codecs with a shared application callback service. No network or scheduler capability is required.

See [Phoenix realtime compatibility](COMPATIBILITY.md) for long-poll
routing, callback placement, failure handling and cross-owner delivery.

## Wire contract

`decode(bytes, binary, limit)` consumes one complete message. It checks the byte limit first. Text input is a five-element JSON array containing a nullable join reference, nullable reply reference, topic, event and object payload. Binary input follows the client push format and leaves the JSON payload null. Inspect `message.binary` before using `message.payload`.

V2 reads all four metadata fields first. Invalid names and references
stop decoding before allocating the application payload. Since the object
is the final field, Blood's JSON decoder can build it directly inside the
array without scanning it first for an endpoint. The array counts toward
the depth limit. The decoder still requires a closing bracket and EOF
after optional JSON whitespace. The separate [JSON value budget](#limiting-json-input)
can preflight a frame before any object is built.

A transport that validates multiple frames before dispatch can call `prepare(bytes, binary, limit)` for each. Keep the resulting opaque `Prepared` values only until the whole batch parses, then call `hub.receive_prepared(peer, move frame)` in order. The hub checks its own limit, peer and membership again when each frame runs. Preparation performs no channel callbacks. A custom decoder runs during preparation. A later application failure cannot roll back effects from earlier frames.

`encode_reply` correlates responses with both references. `encode_push` addresses one channel join. `encode_broadcast` produces a packet that can be shared by all members. An outbound `Payload` can be empty, a JSON-serializable object, or raw bytes. Each `Packet` supplies bytes and a flag indicating the binary opcode. Reject non-object JSON payloads, invalid names, trailing data and malformed binary lengths. Names and non-null references use 1 through 255 UTF-8 bytes, including for text. This keeps all metadata representable on both wire formats.

See Phoenix 1.8.19's [server serializer](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/serializers/v2_json_serializer.ex) and [client serializer](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/serializer.js) for the reference layouts. `blood test pkg/channels` checks both directions. `blood bench -k socket_codec --json` measures text decode and response encoding.

### Admitting owned packets

Use `hub.receive_packet(peer, move packet)` for one complete
transport-owned `channels.Packet`. The WebSocket adapter passes it the
output of [frame reassembly](socket/frames.blood). A transport borrowing
an immutable slice can continue calling `hub.receive(peer, bytes, binary)`.
Both paths check that the peer is still connected, its mailbox is
writable and the complete message fits before invoking a handler. A
custom transport using a revocable session must also check
`hub.active(peer)` before dispatch and before writing queued data.
For each resumed long poll, check `hub.resume(peer, request)` against
the current request. See the [guarded listener](socket/#revocable-application-sessions)
for the policy and wire behavior.

For a batch, `channels.prepare_binary(move bytes, limit, serializer)`
accepts an owned vector of decoded Phoenix bytes. The
[long-poll adapter](socket/poll_codec.blood) gives it the result of
base64 decoding. A malformed final line discards all prepared frames.
Binary packets require V2 and charge zero JSON values. The hub uses the
size including the Phoenix header when checking a prepared frame against
the receiving limits.

Both owned paths validate the header and move the body to the front of
the original vector. The move takes time proportional to the body length.
This saves a payload allocation while preserving the handler's
`message.binary` contract, including a present, empty vector for a
zero-length body. A transport controls the capacity of any vector it
passes. Byte limits on the wire count logical length.

### Limiting JSON input

Set `channels.Limits.json_values` when a byte budget alone permits too
many small numbers or nested objects. A finite budget counts each
container, scalar and object key in one complete Phoenix text message.
This includes the envelope, repeated keys and ignored fields. A V2
heartbeat with an empty object takes six values. A binary packet takes
zero. String punctuation and escaped quotes stay inside one value.

The wire byte limit applies first. The [decoder](codec.blood) can reject
a dense message with `.TooLarge` using Blood's standard JSON lexer before
constructing a tree. The hub reports the failure as `.JsonValues`. The
default `std.u64.MAX` skips the scan. Direct decoding also skips it when
the entire frame has no more bytes than the value budget. Use this
alongside byte and queue limits. The value count bounds JSON structure.
Heap usage varies with the values and the application.

For custom transports use `hub.prepare(peer, bytes, binary)` to apply
the current serializer and both limits. Standalone `decode` and `prepare`
accept the JSON value limit after the serializer. A finite limit makes
`prepared.json_value_bound()` exact. Otherwise the upper bound is the
frame length for text, avoiding a second scan. The receiver rejects
bounds above its own limit, including an unmeasured text frame prepared
by a more permissive adapter. Prepare with the receiver's value limit
when routing into a stricter hub. The [long-poll adapter](socket/#long-poll-adapters)
can also set a cumulative budget across every line of a POST.

## Application serializers

Set `channels.Limits.codec` to one [application codec](custom.blood) to
serve a third wire version alongside V2 and optional V1. See the
[chat codec](../../examples/chat/compact.blood) and
[client callbacks](../../tests/chat/custom.mjs). Existing clients still
use V2 by default. With a custom transport, match the configured version
or use the listener's [additional version rules](socket/#additional-serializer-versions).
For that application format set `channels.Connect.serializer` to `.Custom` and call
`hub.receive` or `hub.prepare`. The standalone built-in encoders,
`decode`, `prepare` and `prepare_binary` reject `.Custom` without a codec.
Treat a version as a protocol identifier. All owners using that version
must agree on its meaning. Opaque prepared frames carry the version.

The decoder receives bounded wire bytes, a binary flag and a
`CodecBudget`. Fill the supplied `Incoming` with only topic, event, references
and a payload packet. Return `.Ok(())` on success or `.Err(reason)` on failure.
Binary bodies are opaque. Text bodies must be
one UTF-8 JSON object. The hub checks metadata, frame bytes, normalized
header and body bytes, and JSON structure before it invokes a channel.
Normalized text consumes five values for the envelope plus all values
and keys in the object. Set `json_text: true` for a JSON wire format.
The hub preflights the original text before decoding, including fields
that an application might ignore. A finite batch budget charges the
greater of the two counts per frame. A binary codec with its own
structured input must enforce its own expansion and structure limits.

The encoder receives a `FrameKind`, public header, borrowed `Payload`
and the configured mailbox byte ceiling. For `.Reply(ok)` encode the
status with the supplied response body. A `.Push` can include both
references for a terminal message. A `.Broadcast` reaches every
unfiltered reader of that version with one encoding. Recipient-specific
interception still runs before encoding. Fill the supplied packet,
using nonempty bytes and valid UTF-8 for text. Check `body.is_binary()` before borrowing
`body.binary_body()` or `body.json_body()`. By default a failed encoder closes the
affected queues to further work so readers cannot miss a Presence change
and silently continue. Other versions continue independently.

Callbacks run on the transport owner without I/O. Limit CPU and temporary
allocations inside the callbacks. A size check on a returned packet
cannot recover the time or memory already spent making it. Use bounded
workers for expensive application logic. See
[WebSocket and long-poll negotiation](socket/#application-serializers).

### Recovering a failed broadcast

[Phoenix 1.8.19](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L94-L129)
stops the affected channels if the serializer fails on their shared
broadcast. To let a client rejoin just those channels on the original
connection, set a policy on your application codec before installing it.

```blood
codec.on_broadcast_failure = .Rejoin
options.channels.codec = .Some(move codec)
```

The owner applies the policy to `Action.broadcasts`, `Action.broadcast_from`
and [publisher commands](publisher/). An owner with a `SocketHandler`
can publish directly as well.

```blood
let receipt = hub.publish("room:books", .None, event)?
let local = hub.publish("room:books", .Some(sender), event, .Local)?
```

The default scope `.All` records the original event for connected peers
when replication is active. `.Local` omits that export. Both honor
sender exclusion and public feed selection. A failure counts as
`refused` for each affected reader. The owner finishes the original
delivery and export before ending any failed join. Muted and excluded
readers and private replacements do not depend on the common packet.

[Recovery](recovery.blood) keeps one peer ID per affected join until the
end of this publication. The owner removes all those subscriptions before
announcing leaves, calls the normal termination hooks with `.Error` and
queues [`phx_error`](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex#L962-L972)
with each prior join reference and `{"reason":"channel_crash"}`. Membership changes
still replicate, even when the original event was local. Rejoin runs
normal authorization, gets a new generation and can refresh Presence.
The failed event is not replayed. Resynchronize from application state
if losing one update matters.

[Phoenix logs the serializer error once](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L100-L155).
Blood Eagle writes no automatic error log. With [instrumentation](#inventory-and-events)
enabled, the owner counts a failure and a leave for each channel it ends.
The event batch can overflow while the cumulative counts remain available.

A full queue or failure to encode a terminal packet still requires a
socket disconnect. This policy covers a shared application event only.
Failures in replies, private pushes, Presence and control messages
keep the existing behavior. The [cluster listener](cluster/#channel-recovery)
and `hub.apply_channel_changes` apply the receiving owner's policy to
replicated broadcasts. Pure `hub.broadcast`, `hub.broadcast_local`,
`hub.broadcast_from_feed`, `hub.relay` and `hub.apply_changes` lack the handler
needed for channel termination. Those paths retain the disconnect policy.
See the [chat example](../../examples/chat/#optional-application-protocol)
for a browser run over both transports.

## Legacy JSON

Set `channels.Connect.serializer` to `.V1` to accept the Phoenix 1.2 JSON
object envelope. Every connection defaults to `.V2`. A single hub can host
both at once. The application can inspect the negotiated serializer during
`connect`. A transport can read it later with `hub.serializer(peer)` for
a connected peer. See [listener negotiation](socket/#legacy-json).

The fourth argument to `decode` and `prepare` and the final argument to
`encode_push`, `encode_reply` and `encode_broadcast` select the same serializer. Prepared frames stay
bound to the selected version. A V1 object needs `topic`, `event`, `payload`
and `ref`. Names are strings, payloads are objects and references are null
or nonempty strings. Duplicate protocol fields fail validation. An optional
`join_ref` is checked on receipt. An initial join can use its `ref` instead.
Outgoing objects omit `join_ref`. Legacy clients that send no join reference
on later events cannot distinguish stale client pushes after rejoining.
Deferred server work still requires the current owner-issued generation.

V1 accepts JSON only. By default a legacy reader skips a binary broadcast,
stays joined and receives subsequent text. V2 readers get the bytes.
To follow [Phoenix 1.8.19's binary broadcast behavior](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/channel_test.exs#L219-L254),
set the legacy policy independently of any application codec.

```blood
options.legacy_json = true
options.channels.legacy_binary_broadcasts = .Rejoin
```

The [handler and publisher paths](#recovering-a-failed-broadcast)
now count each affected V1 reader as refused and send `phx_error`.
Every new join runs authorization again. The missing event stays lost,
so use this policy when rejoining lets the client load current state.
Prefer a JSON replacement hook for rooms with frequent binary traffic.
Suppressed events, JSON replacements and excluded senders keep their joins.
The [cluster listener](cluster/#channel-recovery) applies the receiving
owner's policy. Pure broadcast calls, `hub.relay` and `hub.apply_changes`
still filter binary data.

Direct V1 encoders refuse binary data. An unsupported binary private push
returns `false`. A binary reply to a V1 caller becomes an explicit error
reply. Keep authentication independent of serialization.

Normal unmodified broadcasts use one encoded packet per version, and each
reader's queue charges the bytes sent to that reader. Peer links carry one
logical publication. The receiving hub selects its own local wire formats.
Compare `blood bench bench/layers -k socket_codec --json` and
`blood bench bench/layers -k drain_json --json`. The latter sends a 1 KiB
body to 16 readers with one or two active versions.

Blood 0.0.24 measured 4 allocations and 632 heap bytes for the sample
decode and correlated reply on each version. Fanout used one allocation
and 1,544 bytes for 16 V2 readers, and the same for 16 V1 readers.
Eight readers of each version used two allocations and 3,088 bytes.
The first V1 implementation always encoded V2 first. Checking for a
single-version listener removed that extra allocation in V1 rooms.

See the [Phoenix V1 serializer](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/serializers/v1_json_serializer.ex)
and the [legacy client](https://github.com/phoenixframework/phoenix/blob/v1.2.1/web/static/js/phoenix.js).

## Channel lifecycle

The hub validates application output before it commits membership or state
changes. An invalid event name or a non-object JSON reply fails with
`.Malformed`. An accepted join that asks for a binary reply on a legacy
connection gets a correlated error instead and creates no subscription.
A replacement join still ends the old generation first. Queue admission
remains independent for each recipient.

Provide a [SocketHandler](api.blood) layer. Construct one `Hub` per owner. The owner can be an event loop, a test or a different transport. The hub calls application code on its own thread. Return promptly from callbacks and move longer work out of this lifetime.

1. `connect` receives the application request, including its target, origin and headers. The request includes the transport kind and optional unverified `auth_token`. Returning `.None` refuses it. On acceptance the hub issues a fresh connection ID and keeps the application's identity private. Avoid logging the request or identity.
2. Pass inbound frames to `receive` and deliver queued `Packet` values from `pop` in order. A heartbeat addressed to `phoenix` is answered by the hub. An application event requires prior membership of its exact topic. A stale non-null join reference is ignored.
3. `join` authorizes the topic. An accepted join can provide a public presence key, metadata and private pushes. It receives its reply before its snapshot and private pushes. Existing subscribers receive the join diff. A second join for a topic closes and replaces its previous generation.
4. An optional `after_join` callback runs once the hub has queued all initial messages for an accepted membership. It receives the original join parameters and the server-issued generation. A rejected join or an already full mailbox skips the callback.
5. `handle` returns an `Action` for this topic. The hub validates any metadata change, sends a correlated reply if requested, distributes presence changes, pushes private events, broadcasts to the whole topic or [skips the sender](#choose-which-sender-to-skip), then optionally closes the channel. A rejected metadata update cancels the rest of the action and returns an error reply.
6. `leave` releases application resources. Call `disconnect` even on abrupt transport loss to remove all joins, notify other subscribers and discard queued packets. Call `disconnect_identity` to remove all matching peers and get their IDs for transport cleanup.

Use `after_join` to register a [private return address](publisher/) before the first application event. The new address can receive pushes and server events. The join acknowledgment is already queued, so the callback has no reply reference. It receives no private state snapshot. A later server event reads current state on the owner. Keep the callback brief and never wait synchronously for work on that same owner.

`Hub.push` and `Hub.broadcast` also accept server-initiated events. `Limits` caps active peers, identity and incoming message bytes, outbound queue bytes and packets per peer, presence metadata, topic counts and memberships. A full mailbox is terminal. Inspect `full(id)` after broadcasts as well as the result of `receive`. Close and disconnect lagging peers so they can reconnect with a fresh snapshot. The hub has no durable event history.

The join and leave behavior follows [Phoenix.Socket](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex). Blood uses explicit ownership and callbacks in place of per-channel processes.

A transport can read `changed()` after each turn to discover which peers
need service. Notifications coalesce until `acknowledge()`. Acknowledge
after scheduling all recipients and continue draining each queued
mailbox until empty. Ordinary transport loss clears the notification.
An owner-requested disconnect, including `disconnect_identity` and
`disconnect_socket`, leaves one final notification for each removed
peer. Wake its transport even if it was idle. A peer for which
`connected(id)` is false has no remaining mailbox to drain.

## Socket lifecycle

Two optional `SocketHandler` callbacks bracket each local peer ID, even a
socket that never joins a topic. Both see a `channels.Connection` with
the assigned ID, transport, serializer, private identity and validated
socket assignments. Treat the last two fields as sensitive. The value
contains no request, headers, query or channel state.

* `after_connect(socket)` runs once the owner validates setup and issues
  the peer ID. This happens before the transport can confirm the handshake
  to its client. A deferred lookup, rejection, capacity refusal or invalid
  setup creates no lifecycle. An accepted peer that immediately loses
  its transport still has a matching close.
* `disconnected(socket, reason)` runs once after pending joins are cancelled,
  committed channels run their termination and leave hooks, and the owner
  removes the mailbox. The reason distinguishes transport loss, an owner
  request, poll expiry, revocation, overload and shutdown. Leaving a
  channel or retrying a long poll keeps the same socket lifetime.

The socket reactor calls both hooks synchronously, including when
[workers](workers/) perform the initial lookup. Keep the work bounded.
Do not wait for I/O, another task or a contended lock. The [worker
example](../../examples/worker_chat/#socket-lifecycle-report) counts
admissions and removals on the owner and writes a report only after it
stops. Custom transports must call `hub.disconnect(id, reason)` on every
exit or `hub.retire(id)` during whole-owner shutdown. Dropping a hub
cannot invoke application callbacks. See the
[ordering and admission tests](connection_tests.blood).

## Browser sessions

The optional [socket session adapter](session/) checks an encrypted
or server-backed browser session and its CSRF proof on WebSocket and
long-poll admission. It also checks resumed requests against the
original binding. Applications authorize grants and topics separately.
The [private echo example](../../examples/session_chat/) uses a revocable
account directory and two ordinary HTTP workers on the socket listener.

## Per-connection channel limits

`Limits.membership.per_subscriber` is the shared upper bound on channels
per socket. Blood Eagle defaults to 32. [Phoenix 1.8.19 defaults to
100](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex#L743-L753).
Choose the owner's upper bound first. To give one client a smaller
allowance, call `limit_channels` during [connection setup](socket_assigns.blood).

```blood
// Inside a SocketHandler. Both transports use the same policy.
fn assign_socket(req: channels.Connect, _identity: str, mut setup: channels.SocketSetup) {
    if req.mount == "reader" { setup.limit_channels(2) }
}
```

The owner runs this callback once after accepting the identity. It can
also use a verified account or an approved lookup result. Client input
alone should never grant a larger allowance. Repeated calls retain the
smallest value. Zero permits heartbeats and refuses all channel joins.
A reconnect reruns setup. A resumed long poll keeps the original limit.

The owner counts admitted topics and pending joins together. It refuses
an excess join before queuing a lookup or calling the join handler.
The [Phoenix-compatible reply](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex#L810-L836)
has status `error` and reason `too many channels joined`. Other owner
limits retain `channel capacity reached`. The connection and its existing
channels can continue. A rejected or cancelled lookup, departure or
channel failure frees the slot. A replacement join retires its previous
generation first. External subscriptions and private groups have
independent budgets.

The Phoenix client [retries an errored join](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/channel.js#L40-L48).
Release an existing channel to make space or leave the refused channel
to stop retries. The [chat test](../../tests/chat/phoenix.mjs) checks
both transports, including messages and Presence before and after retry.

## Private socket assignments

Use `SocketHandler.assign_socket` to carry a small application record
from an authorized connection to its channels. This is the connection
scope of [Phoenix socket assigns](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex#L222-L236).
The [worker chat example](../../examples/worker_chat/events.blood)
selects a display preference from an approved worker lookup.

```blood
@derive(Copy, std.Json)
priv struct Preferences { large_print: bool }

// Inside a SocketHandler
fn assign_socket(request: channels.Connect, _identity: str, mut setup: channels.SocketSetup) {
    if request.lookup.get_view("large_print") is .Some(value) {
        setup.assign<Preferences>(Preferences { large_print: value.as_bool() ?? false })
    }
}

// Inside a join or event callback
let preferred = message.socket_assigns.read<Preferences>()
```

The owner runs the hook after successful `connect` validation and before
allocating a peer. The default hook does nothing. Supply one typed record.
The owner checks its JSON length before encoding. More than one assignment
or an encoding over `Limits.socket_assign_bytes` (2,048 by default) refuses
the connection with `Access.Capacity`. Zero disables private assignments
and still permits a channel limit.
This budget is separate from `Limits.assign_bytes`, which covers outgoing
broadcast interception. If a layer wraps an existing handler, forward the
hook or deliberately replace it.

`message.socket_assigns` is an immutable snapshot on joins, after-join
callbacks, incoming events, server calls and private server messages.
The final `Departure` also carries it. Each connection has its own copy,
even when identities match. A successful rejoin keeps the same snapshot.
Use `Join.state` and `Action.update_state` for changes on one membership.
The owner lends the same snapshot to synchronous setup, dispatch and
termination callbacks. A pending join retains no assignment. A resumed
join borrows it again after checking the current connection. Deferred
workers can hold a separate bounded copy while they run.

A missing or incompatible snapshot reads as `.None`. Decide how the
application handles missing data. Check current authorization separately
when rights can change.

No credential, header or lookup result is included automatically. Choose
only approved fields. The framework omits assignments from replies,
presence, reference-only targets, logs, inventory, telemetry and peer
traffic. An application can still explicitly reveal data in its own
outputs. The owner discards the snapshot at disconnect. Already-running
jobs may retain their bounded copy until the job exits.

Run `blood bench bench/layers -k socket_assigns --json` to compare event
handling with an empty setup, a two-field snapshot, a typed read on
every event and a snapshot with a 1 KiB string. Each serializer uses the
same request and reply across all four modes. The benchmark excludes
connection setup and network I/O.

## Authorize a connection asynchronously

Use `hub.begin_connect(move request)` on a transport that can wait for a
lookup. The default `SocketHandler.start_connect(request, ticket)` returns
`.Local`. The owner then calls `connect` immediately and returns
`.Ready(peer)`. Direct calls to `hub.connect(request)` always go straight
to that final policy. If a lookup is required, the final policy should
also deny a request missing the expected private values.

To use a bounded executor, return `.Busy` when full or accept a copy of
the request plus its owner-issued ticket and return `.Deferred`. The hub
returns `.Pending(ticket)` and reserves one slot under `Limits.peers`.
The original credentials, origin, target and serializer remain private on
the owner. The pending transport has no peer ID and cannot send or receive
channel events.

To select an application-specific refusal, return `.Refuse(code)` in
`start_connect` or as the deferred decision. Standard `begin_connect` and
`take_connect` report `Access.Denied`. A transport using `begin_handshake`
or `take_handshake` can catch `ConnectRefusal { code }` and choose a
[public response](socket/#public-websocket-connection-errors). Treat codes
as application-owned selectors. No private error data needs to cross
a worker or transport boundary.

Submit `hub.complete_connect(ticket, decision)` on the owner. A decision
can deny admission with `.Reject`, signal overload with `.Unavailable` or
propose private values with `.Continue(values)`. Values must fit
`Limits.state_bytes`. Wake the transports in `completed_connections()`
before `acknowledge()`, which clears both mailbox and connection notices.
Each waiting transport calls `take_connect(ticket)`. A pending decision
returns `.None`. A positive decision passes the original request and
`request.lookup` to `SocketHandler.connect` for the final identity check.
Only success returns `.Some(peer)`. No credentials or lookup results are
included in channel telemetry.

Call `abort_connect(ticket)` on cancellation or timeout. A repeated or
late completion cannot admit a peer, even if the transport is replaced.
Executors can compare `connect_aborts()` across owner turns and recheck
`connecting(ticket)` after a change to cancel unfinished work. See the
[listener](socket/#connection-admission) for the transport contract.

## Authorize a join asynchronously

The default `SocketHandler.start_join` returns `.Local` and the owner
immediately runs `join`. The [worker attachment](workers/) handles the
deferred path, including deadlines, for selected topics.

To use another bounded executor, implement `start_join(id, identity,
message, ticket)`. Return `.Busy` for a correlated overload error. Once
the executor accepts the work, save `message.reference()` with its
`generation` set to `ticket` and return `.Deferred`. Give each request
a deadline and complete timed-out requests with a denial. Use
`JoinDecision.fits` to bound data returned to the owner.

Call `hub.complete_join(id, reference, move decision)` on that same
owner thread. The hub checks the ticket, both Phoenix references and
the session guard. A `.Reject(payload)` decision sends a correlated error.
With `.Continue(values)`, the hub checks current room capacity and
`Limits.state_bytes`, then calls the original `join` policy with the
request parameters and the lookup values in `message.state`. Only the
owner can grant membership or set interception policy. The lookup data
expires at the end of the callback. Copy any required private values to
`Join.state` to keep them for later events.

This split also keeps function pointers such as interception callbacks
on the owner. Blood 0.0.24 rejects passing them across a worker task
boundary. Allocate membership resources in `after_join`, once the
request has passed both policies and the initial messages have queued.

The hub retains one decoded request per pending topic. Pending and
active topics share the per-socket membership bound. Pending requests
cannot publish presence or receive broadcasts. Application events for
them get an unmatched-topic error. Heartbeats and unrelated memberships
continue normally. A replacement, leave or disconnect cancels the pending
ticket via `cancel_join` and drops any late result. Use `joining(id, topic)`
for one request, `pending_joins()` for the total and `work_changes()`
to detect departures or pending cancellations from a nested listener
attachment.

A custom owner shutting down should stop reading joins, then call
`hub.cancel_pending_joins()` before applying completions. It returns the
number cancelled. This preserves established memberships and queued
messages for a staged drain. The built-in listener does this on its first
stop signal, even for peers in a later close batch. To invalidate only
one closing socket, use `hub.cancel_pending_joins(.Some(id))`. The
listener checks closing sockets and expired sessions before applying
worker completions from the same poll turn.

## Close or recover one channel

A regular `Reply.Error` rejects one request and leaves the channel open.
Use `Action { close: true }` to finish this channel and send `phx_close`.
Use `Action { channel_error: true }` for a recoverable channel failure.
Setting both flags rejects the action before it changes private state,
presence or any mailbox.

The owner applies other valid effects first, including any requested reply.
It removes the membership and emits the departure to the other subscribers.
The failed generation receives `phx_error` with its original join reference
and the standard public reason `channel_crash`. A stock Phoenix client
normally rejoins on the same socket. The server authorizes that join from
scratch and issues a fresh generation. Old worker results, private return
addresses and events carrying the earlier join reference cannot affect
it. Unrelated channels stay active. A full socket mailbox still requires
a connection-level disconnect.

This action deliberately sends a [Phoenix channel failure](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex#L963).
A Blood panic can still end the process. Applications should handle expected
errors explicitly and bound any external work. Rejoin timing and retries
belong to the client.

### Termination hook

An optional `SocketHandler.terminate(id, identity, topic, last)` runs once
for each committed generation, immediately before `leave`. The
[`Departure`](termination.blood) contains the generation, original join
reference, last private state and revision, and a typed reason.

| Reason | Trigger |
| --- | --- |
| `.Leave` | The client sent `phx_leave` |
| `.Rejoin` | A duplicate join replaced this generation |
| `.Close` | The application requested a graceful channel close |
| `.Error` | The application requested a recoverable channel failure |
| `.Disconnect(cause)` | The owner closed the socket or long-poll session |

The [socket listener](socket/) distinguishes transport closure, requested
group disconnection, idle poll expiry, revocation, overload and graceful
shutdown. A custom transport can pass a `Disconnection` as the optional
second argument to `hub.disconnect`. The default is `.Transport`.

When shutting down an entire owner, a custom transport can call
`Hub.retire(id)` as each peer closes. That runs the termination callbacks,
releases the same membership and queue state as `disconnect`, and sends
committed departures to the metadata observer and replication links.
It skips local Presence packets because every reader is leaving. Continue
to use `disconnect` when even one local subscriber should stay connected.

Keep termination callbacks short and private. The caller can inspect final
state before it is dropped. No additional frame carries that state or the
internal disconnect reason. A rejected join never calls `terminate`.
The existing `leave` hook can still unwind an accepted application result
that failed validation before the membership was committed.

## Replicating a hub

The local path needs no peer transport. To attach one, call `replicate(node, incarnation, limits)` before accepting clients. Before attaching a new node, flush earlier local publications to existing connections. Use `attach(node, incarnation)` and send each new peer the current owner-only `local_snapshot()`. The snapshot can contain several ordered join diffs per topic. Its default budget is the ordinary hub queue limit. Adapters with a separate one-time allowance can pass `local_snapshot(.Some(budget))`. Send later `publications()` batches to all connected peers. A missing batch marks a gap or exhausted snapshot budget. Reset the affected links and exchange fresh snapshots.

After checking sequence numbers in your transport, apply each received publication through `relay(node, incarnation, publication)`. A false result requires resetting that link. An empty event name with JSON carries a public presence change. Binary frames with an empty name are reserved for explicitly enabled group disconnects. Named events carry an object or opaque binary bytes. A recipient never re-exports a received event. Replies, pushes, authorization, identities and socket headers stay local. An application broadcast from a particular peer excludes it only on the originating process.

On disconnect call `detach(node, incarnation)`. Local clients receive the lost owner's departures. The same public key can still have other devices. A later channel join receives the merged local and remote presence state. A stale close bearing a different incarnation cannot remove the new owner's state.

The [cluster adapter](cluster/) drives these operations from a nonblocking
peer transport. The [multi-process example](../../examples/cluster_chat/)
shows two local nodes with HTTP, WebSocket and long-poll clients.

## Inventory and events

An uninstrumented hub keeps no observation history. Call `hub.instrument(limit)` once before accepting peers to opt in. A result of `false` means the hub has already started, is already instrumented or the batch limit is outside 1 through 4,096. No metrics package is required.

* `hub.inventory(limits)` copies bounded socket and membership rows. Totals cover every local socket and channel even when `truncated` is true. `remote_nodes` counts attached peers without exposing remote membership.
* `hub.has_observations()` checks for pending records. `hub.observations()` drains the oldest records up to the configured limit. Cumulative counters still include records dropped while a batch was full. The batch also reports drops since the previous drain. After using a batch, call `hub.recycle(move batch)` to reuse its event buffer on the next turn. A late return cannot replace newer events.
* Events cover accepts, disconnects, joins, leaves, application dispatches, failures and overload. Replacing a join emits a leave first. A rejected application callback counts as both a dispatch and a failure. A mailbox counts once when it becomes full.

Only the owning process can correlate these IDs. A channel ID lasts through its final local leave, then a new join gets a different ID. Zero means no peer or channel was assigned. Records contain fixed operation, transport and reason values, counts and numeric IDs. They omit names, topics, identities, query strings, headers, credentials, join references and payloads. Apply access controls to snapshots because activity and membership patterns can still be sensitive.

### Inspect one socket

A short inventory can omit an active peer. Enable individual lookups
with `hub.instrument(256, true)` before admitting connections. On the
owner, pass a numeric peer ID from an event or inventory row to
`hub.inspect_peer(id, limit)`. The owner reads the current peer directly
without scanning unrelated connections, draining events or calling
the application.

```blood
let report = hub.inspect_peer(id, 8)
if report.socket is .Some(row) {
    // A socket may be in the middle of joining additional channels.
    let occupied = row.memberships + report.pending_joins
    assert occupied >= report.joins.len()
}
```

* `Disabled` means individual lookups are off. `Absent` means
  this owner had no such connected peer at lookup time. Neither has
  a socket row.
* `Connected` includes a socket row even for a peer with no channels.
  It carries the transport, queue depths and full flag. Pending joins
  are counted separately and expose no ticket or provisional metadata.
* Each entry in `joins` carries `channel` and `membership` numbers.
  A rejoin changes the membership number even when the same channel
  stays open for other readers. Row order can change on departure.
* The default is 64 rows. Larger requests stop at 256. Pass zero for counts
  alone. `truncated` is true exactly when committed rows were omitted.

To find the socket for one of these joins, pass the public membership
number to `hub.inspect_membership(number)`. The result includes the
socket and only that join. A second argument of zero suppresses the join
row. Check the socket's total count and `truncated` before interpreting
the result. A leave or rejoin retires the old number immediately,
including when the socket stays open.

Detailed observation numbers committed joins in order, independently
of the private generations used for worker replies. It keeps two
indexes, one from generation to number and one from number to the
public socket and channel IDs. Both grow with active memberships and
can retain capacity from an earlier peak. The default observer populates
neither. No individual lookup scans the socket inventory.

These are local observations. An ID can refer to another peer after a
restart. Never use it for authorization. For a worker or a protected HTTP
route, use [individual diagnostics requests](diagnostics/#inspect-one-socket)
to ask the owner for a bounded sample.

## Deferred effects

A callback can schedule work elsewhere and return an empty `Action`.
`Message.generation` is the owning hub's internal lifetime for the accepted
membership. It appears on authorized events and in `after_join`. A new
join receives a fresh value even when the client omits or reuses its
Phoenix reference. It never appears on the wire.

Keep the original peer ID together with `message.reference()`, which
retains the correlation fields and drops the request payload. Deliver the
completion once on the original hub's thread with
`hub.complete(peer, reference, move action)`. This checks the current
membership and the supplied `Guard` before applying replies, pushes,
broadcasts, presence changes and closures. Use the [worker adapter](workers/)
for bounded task admission, ordered replies, cancellation and deadlines.

Generations belong to a single hub instance. Do not transfer a reference
across owners or restarts. An application that manages its own task queue
must also fence duplicate completions and check its own external effects.

## Watch public application broadcasts

Register one bounded `pubsub.Selection` with `hub.watch_broadcasts`
before the first client or peer connects. The selected exact topics
capture public application events independently of local membership
and per-recipient filtering. The observer receives the common event,
including its remote origin when present. Reserved control events,
presence and private pushes are excluded.

For a synchronous owner, `hub.has_broadcasts()` checks for any event or
loss. `hub.find_broadcast(topic, event)` checks an exact event and reports
a match, absence, an unwatched topic or outstanding loss on that topic.
`hub.next_broadcast()` reads one
[delivery or gap](../pubsub/#reading-directly-on-the-owner).
For a selective test, `hub.take_broadcast_where<T>(topic, event, choose)`
applies a [selection callback](../pubsub/#reading-directly-on-the-owner)
and releases only the first publication it accepts. It does not drain
gap reports or affect any client mailbox.
For independent server tasks, use `hub.collect_broadcasts(broker)`
to drain the same feed into the broker. Choose one consumer.

Use `hub.publish_from_feed(topic, event)` under the channel handler to
send on a watched topic without echoing to the originating feed. All
local broker subscribers of this feed skip the echo. Eligible sockets
still apply their own outgoing rules, including normal closure and
recovery. A remote owner receives the common event. Pass `.Local`
as the third argument to keep the application event on this owner.
A resulting Presence leave still travels to peers. An unwatched topic
or a control event is rejected before delivery.

For a pure owner, `hub.broadcast_from_feed(topic, event)` skips the same
feed and exports the event. It cannot run termination hooks. To exclude
just one task inbox on a broker, use that broker's own sender exclusion.
See the [test owner example](../channeltest/#observe-public-broadcasts).

## Per-member broadcast delivery

[Phoenix channel interception](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex)
lets an application decide what an individual subscriber receives. A
Blood join can opt into the same behavior for an explicit list of events.

```blood
priv fn delivery(viewer: channels.Recipient, message: channels.Message) -> channels.Outgoing {
    let .Some(mode) = viewer.assigns.get_view("mode") else { return .Suppress }
    if mode.as_str() == .Some("muted") { return .Suppress }
    if mode.as_str() == .Some("digest") {
        return .Replace(channels.Push { event: "summary", payload: channels.Payload.json(message.payload) })
    }
    .Forward
}
```

In `SocketHandler.join`, accept the reader and return
`channels.Join { accept: true, intercept: .Some(channels.Intercept { events: ["notice"], handle: delivery, assigns }) }`.
The example assumes `notice` contains a JSON object. A binary broadcast
has `message.binary` set and a null JSON payload. See the
[cluster example](../../examples/cluster_chat/delivery.blood) for both.

* The callback is a capture-free function. It receives a local peer ID,
  the explicitly assigned private fields, and the broadcast's topic, event
  and decoded payload. It has no socket credentials or join reference.
  Broadcast messages have generation zero. Keep this callback inexpensive
  because the owner invokes it synchronously.
* `.Forward` queues the ordinary broadcast. `.Suppress` deliberately
  omits this packet. `.Replace(push)` sends a private push with the
  receiver's current join reference. The replacement does not enter
  another interception pass. An invalid replacement is refused for that
  recipient and records an application failure.
* `Action.update_assigns` replaces this membership's private map before
  delivery of the action's own broadcasts. An invalid or stale update
  rejects the entire action. The assignment ends on departure or
  replacement. It stays out of presence, inventory and peer traffic.
  Only put values in replacement payloads that the target reader may see.
* Each rule has from one through `Limits.intercept_events` distinct
  event names (default 16). `Limits.assign_bytes` bounds its complete JSON
  assignment map (default 2,048 bytes). The names `phx_*`,
  `presence_state` and `presence_diff` are reserved. Direct replies,
  private pushes and presence synchronization bypass these hooks.
* Local and remote publication use the same delivery rules. The mesh
  carries the original event once per neighbor. Receiving owners apply
  local policies independently. An excluded sender receives no callback.
  The local receipt counts `delivered`, `filtered` and `refused` separately.

Only matching topic and event pairs require decoded broadcasts.
Direct readers and channels [following the source](#following-another-topic-from-one-joined-channel)
borrow the same decoded message on this owner. A policy can change its
own packet or assignments. The next reader still sees the original
public event. The owner releases the decoded body after the delivery
pass. See the [mixed rules tests](shared_input_tests.blood) and the
[allocation check](../../tests/cluster/policy_allocations.py).

Events without matching policies keep the ordinary single-encoding
path. `blood bench bench/layers -k outgoing_ --json`
compares 64 readers with zero, eight or all replies personalized, plus an
unselected event on a topic with 64 filters.

The [allocation comparison](../../bench/results/ef838fb/) measures
direct readers and followers on one socket, then forwarding across
64 connections with shared or distinct join references.

Wrapping the decoded message in an owned record can copy its entire
JSON tree for each reader. For large messages, the
[cluster example](../../examples/cluster_chat/delivery.blood) uses a
write-only record with `view std.json.Value` and `view str` fields.
`Payload.json` finishes encoding synchronously, so only the resulting
packet needs to outlive the callback.

A sole recipient takes the encoded buffer directly. Eligible readers of
a larger broadcast share one immutable buffer per wire version. A private
replacement has its own packet, and a suppressed reader retains nothing.
An empty local audience still checks the event before forwarding it to
other nodes.

Mixed and intercepted rooms now encode the original only when a reader
needs that version. A V1-only room on a mixed listener can filter a 16 KiB
binary broadcast without allocating its V2 frame. In the 64-reader
`outgoing_all` case on Blood 0.0.25, skipping an unused original packet
reduced allocations from 131 (17,464 bytes) to 130 (17,264 bytes). The
cases with zero or eight replacements were unchanged, including the
unselected event. The measurements include popping each queued packet.

The built-in callback selects at most one packet per subscriber. It cannot
perform I/O, modify other memberships or queue a second action. Keep an
application-owned queue for workflows that need those effects.

### Remember a decision for the next broadcast

[Phoenix passes the updated socket back from `handle_out`](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L424-L432).
In Blood a rule can return `Outgoing.Update` to replace **its own**
private assignments while choosing what this reader receives.
For example, send the first matching notice on each join.

```blood
priv fn once(reader: channels.Recipient, _m: channels.Message) -> channels.Outgoing {
    if reader.assigns.contains("sent") { return .Suppress }
    let fields: Map<str, std.json.Value> = Map.new()
    fields.insert("sent", .Bool { value: true })
    .Update { assigns: move fields, delivery: .Forward }
}
```

Attach this function as an `Intercept.handle` for a specific event or
a `Subscriptions.handle` for other topics. The two rules on one
membership keep independent maps. Sibling channels and other devices
also have their own copies. All topics followed by the same
`Subscriptions` rule share that rule's map. To count them separately,
choose bounded keys based on the authorized source topic. Only explicitly
selected assignment data is available to the callback.

* `delivery: .Forward` queues the original broadcast, or a push to the
  subscribing channel when following a different topic. `.Replace(push)`
  chooses one private output. Both commit the new map only after queue
  acceptance. Client acknowledgement is separate.
* `delivery: .Suppress` records the new map and intentionally emits
  nothing. Its receipt counts as filtered. A transport filter, such as
  a V1 reader skipping an unsupported binary, leaves the map unchanged.
* The owner validates the entire JSON map against `Limits.assign_bytes`
  and checks membership, mailbox and revision before queuing anything.
  An oversized map, invalid replacement or queue refusal keeps the prior
  map and counts as refused. One recipient's failure leaves the others
  eligible. Excluded senders skip the callback.
* Every successful update advances that membership's private revision
  once. A [late worker](workers/rule_update_tests.blood) cannot overwrite
  it using stale state. Previously queued work still waiting to start
  sees the new revision. Rejoining resets both rules. The mesh, public
  feed and Presence receive no private map or replacement.
* Existing handlers can keep returning `.Forward`, `.Suppress`,
  `.Replace`, `.Close` or `.Rejoin`. Application code that exhaustively
  matches `Outgoing` needs an extra `.Update { assigns, delivery }`
  branch. Its `delivery` has type `channels.Delivery` and only the first
  three choices. A terminal decision already discards the membership.

See [independent room and panel counts](../../examples/cluster_chat/#count-messages-per-reader)
for a WebSocket and polling example.

### End one channel from a broadcast

[Phoenix permits an outgoing callback to stop a channel](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L424-L432).
A callback can now [close normally or request a fresh join](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L487-L501)
for just its own membership. Choose this on the receiving owner. The
[chapter example](../../examples/cluster_chat/#subscriber-preferences)
lets each reader opt in independently.

```blood
priv fn chapter(reader: channels.Recipient, event: channels.Message) -> channels.Outgoing {
    if event.event != "chapter_end" { return .Forward }
    let .Some(mode) = reader.assigns.get_view("mode") else { return .Forward }
    if mode.as_str() == .Some("once") { return .Close }
    if mode.as_str() == .Some("refresh") { return .Rejoin }
    .Forward
}
```

* `.Close` runs termination with `.Close` and sends `phx_close`.
  The stock client stays out of the room.
* `.Rejoin` runs termination with `.Error` and sends `phx_error`.
  A stock client normally retries on the same connection. The new
  request goes through join authorization again. A duplicate join
  arriving from the client still has termination reason `.Rejoin`.
* Both suppress the triggering event for this destination. The
  publication receipt counts it as `filtered`. Other readers and the
  public replication stream still receive their normal deliveries.
  A terminal frame can still fail to fit or encode. That makes the
  whole socket unusable, as with a client-initiated leave.

A subscription to another topic ends the **destination** channel.
One connection can subscribe through multiple channels, each with its
own decision. Already queued packets stay ahead of the terminal frame.
The owner detaches the chosen memberships from all their sources before
the next broadcast. It runs the [termination hooks](#termination-hook)
and announces Presence leaves after the current publication, or at the
end of a [peer turn](cluster/#channel-recovery). A later close in the
same action cannot terminate a channel twice. An old worker completion
cannot target a replacement generation.

Use `hub.publish`, `hub.publish_from_feed`, a handler action, a
[publisher](publisher/) or the [cluster listener](cluster/#channel-recovery).
Each has the handler needed to end a membership cleanly. A pure owner
using `hub.broadcast`, `broadcast_local`, `broadcast_from_feed`, `relay`
or `apply_changes` cannot run those callbacks. If a rule requests a stop
there, the owner marks the socket full and refuses this delivery and
further writes. The transport must disconnect it. Use `.Suppress` to skip
just one packet.

Keep authorization independent of broadcasts. A disconnected reader can
miss events. Never accept a private permission change from an untrusted
public payload. See [tests](outgoing_tests.blood) for source isolation,
mixed decisions, queue limits and rejoin.

## Following another topic from one joined channel

A client joins one channel. The application decides whether that
membership can receive public broadcasts from other exact topics.
For example, an alerts channel can display new book notices without
joining the books room or adding a presence there.

```blood
priv fn headline(_recipient: channels.Recipient, m: channels.Message) -> channels.Outgoing {
    if m.topic != "room:books" || m.event != "new" || m.binary.is_some() {
        return .Suppress
    }
    .Replace(channels.Push { event: "headline", payload: channels.Payload.json(m.payload) })
}

// Return after authorizing the alerts join.
let policy = channels.Subscriptions { topics: ["room:books"], handle: headline }
channels.Join { accept: true, subscriptions: .Some(move policy) }
```

The owner selects a handler at join. The callback sees the original
broadcast and the destination's peer ID and explicit subscription
assignments. It receives neither private connection fields nor the
source channel's per-reader transformations. Choose `.Forward` to push
the original event and payload, `.Replace(push)` to customize them or
`.Suppress` to skip the event. The outgoing topic and join reference
belong to the destination membership. A forwarded event ends there.
It cannot trigger another subscription or circulate between peers.
Binary output follows the destination serializer rules. Presence,
protocol events, private replies and single-client pushes stay out.
Keep this synchronous selector inexpensive.

For one public post, the owner can share the encoded bytes of
`.Forward` with other subscriptions that forward the same event.
Every callback still runs on its own membership. Reuse requires the
exact destination topic, join reference and built-in serializer.
At most one such combination is recorded per post. Other destinations,
application serializers and all `.Replace` decisions produce their
own packets. A successful delivery charges the full wire length
against that recipient's limits, even if the payload is shared. See
[the forwarding checks](forwarded_tests.blood) for mixed recipients,
binary messages, full queues and departure before the final read.

Subscription authorization belongs to the application. A client that
knows a source topic cannot join it, receive presence or send events
to it through this mechanism. Reject unauthorized sources before
constructing a rule or an update. Subscribe only to public events the
handler can safely expose. A destination's usual interception rules
apply to broadcasts on its own topic. Its subscription handler owns
the delivery decision for external broadcasts.

A rule may start with an empty list. Return an action with
`update_subscriptions: .Some(["room:books"])` to replace all sources,
or `.Some([])` to clear them. Only memberships that opted in at join
can update their sources. The owner validates the entire action before
changing the indexes, modifying state or sending output. A stale worker
result cannot restore a source removed by a newer action or a rejoin.
Ending a membership removes every registration attached to its generation.

`Limits.subscriptions` supplies a separate `pubsub.Limits` budget.
The default allows sixteen sources per destination, 4,096 destinations,
4,096 readers per source and 1,024 distinct sources. An opted-in rule
with no active subscriptions still occupies one destination. Source
names must be distinct from each other and from the destination topic
and fit the configured byte limit and the 255-byte protocol limit.
The rule's assignments have their own `assign_bytes` cap. Subscription
updates returned from workers count names and bytes against the
worker result limits.

A local publication reaches only local destinations. Cluster and
directed publications route the original event to authorized owners,
which apply their own rules. A peer never receives the source list,
assignments or transformed pushes. The receipt counts destination
deliveries in addition to direct subscribers. Multiple channels on the
same socket can follow the same source. Excluding a peer skips every
one of its channels on that owner.

See [the publisher example](../../examples/publisher_chat/) for a
working WebSocket and long-poll flow. Compare ordinary broadcasts with
inactive, forwarding and suppressing subscriptions by running
`blood bench bench/layers -k source_ --json`. With sixteen readers on
Blood 0.0.24 x86-64 Linux, a direct broadcast and the same broadcast
with sixteen unrelated subscriptions both used 16 allocations and
1,280 heap bytes. Forwarding an external post to those readers used
18 allocations and 3,568 bytes. Suppressing it used two allocations
and 368 bytes. These counts include draining each resulting packet
with `pop`. Network transports can borrow common broadcast buffers
during output. Subscription pushes include each destination's join
reference and use individually encoded packets.

### Change a subscription filter without leaving

An alerts panel can keep its approved rooms and decide whether typing
notices are useful. At join, give its `Subscriptions` rule the filter
function and any initial fields. On a later authorized preference change,
return the complete new field map for that rule.

```blood
let fields: Map<str, std.json.Value> = Map.new()
if !enabled { fields.insert("recommend_only", .Bool { value: true }) }
channels.Action {
    reply: .Ok(channels.Payload.empty()),
    update_assigns: .Some(move fields), assign_to: .Subscriptions,
}
```

The next subscribed event goes through the existing callback with the
new `Recipient.assigns`. An empty map clears those fields. A channel
can also have a direct `Intercept` on its own room. Its fields are
independent. The default `assign_to: .Intercept` still selects that
direct rule. The target has no effect without `update_assigns`.

Only application code picks the target and fields. The selected rule
must already exist on the live join. The same `assign_bytes` limit
and worker result budget apply to either target. An action can also
replace its source list and private state. One revision covers the
whole update. An invalid list, oversized map or stale policy change
leaves the old rules in place and sends no requested pushes. A rejoin
uses fresh authorization and fields. Only a callback's public output
can leave the owner, so never include private filter values in a push.

See [the two-policy tests](subscription_assigns_tests.blood) and
[the alerts panel](../../examples/cluster_chat/#skip-one-channel-or-the-whole-socket).
In [Phoenix 1.8.19](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L398-L432),
handlers can return a socket with updated assignments. Here the owner
installs the selected fields and the delivery callback stays pure.

### Choose which sender to skip

A connection can join both a books room and a panel that follows that
room. The default `Action.broadcast_from` skips the whole sending socket.
A typing indicator sent this way cannot echo into that reader's panel.
To let the panel receive a recommendation from the same connection, skip
only the membership that sent it.

```blood
channels.Action {
    reply: .Ok(channels.Payload.empty()),
    broadcast_from: [channels.Push { event: "recommend", payload: channels.Payload.json(message.payload) }],
    broadcast_sender: .Channel,
}
```

This follows [Phoenix.Channel.broadcast_from](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L609-L631).
Phoenix [skips the originating process](https://github.com/phoenixframework/phoenix_pubsub/blob/v2.4.1/lib/phoenix/pubsub.ex#L539-L546).
Blood Eagle has one live membership for a socket on a given topic.
The owner skips that direct membership and runs the ordinary subscription
callback on every eligible panel. A panel's own join reference addresses
its delivery. The client receives the requested reply before its sibling
notification. Each delivery spends space in the same socket mailbox.

Only `broadcast_from` uses `broadcast_sender`. The default is `.Socket`.
Ordinary `broadcasts` still include the author. An explicit peer exclusion
in `hub.publish` or `hub.broadcast` still skips every channel on that
socket. Neither setting filters the owner feed or a remote peer with the
same numeric ID. A delayed action needs the original membership's live
generation. Delivery uses current subscription rules, so a panel that has
left cannot receive another notice.

A server producer can name the exact originating membership too.
Use `hub.publish_from(peer, reference, topic, event, scope)` on this
owner or [`Publisher.broadcast_from`](publisher/#broadcast-on-behalf-of-a-channel)
from another task. The hub checks the original server generation and
current session before delivery. If a news panel publishes to its own
topic, it skips just that direct join. If a panel follows news and
publishes to news, it skips just that panel's subscription before
calling its policy. Both cases still reach the other panels, local public
feed and any selected peers. The producer must authorize the topic itself.

Set `Action.broadcast_scope` to `.Local` to keep **both** lists on this
owner. They still reach local subscribers and the local public feed.
The default `.All` also exports the original application events to
configured peers. This is independent of which sender is skipped.
Real membership and Presence changes retain their own replication
rules, even if a local event ends a channel.

See the [two-panel example](../../examples/cluster_chat/#skip-one-channel-or-the-whole-socket),
[owner tests](broadcast_sender_tests.blood) and
[Phoenix local broadcasts](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint.ex#L463-L469).

## Private membership state and server messages

A join may return `Join.state`, a private map of JSON values.
`SocketHandler.handle` receives the membership's current snapshot in
`Message.state`. Returning `Action.update_state = .Some(values)` replaces
that map after size and revision checks. `.None` preserves it. No entry is
allocated for a stateless join. State is discarded on leave, disconnect or
replacement and never enters a presence snapshot, broadcast or diagnostic
record automatically. Interception assigns are a separate, explicit view.

The default `Limits.state_bytes` budget is 2048 serialized bytes per
membership. An empty map always fits. The owner tracks one revision
for private state, interception assignments, external broadcast sources
and private inbox groups. An action replacing one or more of these advances
the revision once, including a clear. A deferred action attempting to
write any of them with an older revision fails before its other effects
run. An action with none of those writes requires only the ordinary
lifetime and authorization checks. Use an owner-side inbox callback for
changes that should read the most recent state.

To start from a trusted owner instead of a channel callback, use
`hub.member_reference(peer, topic)` when scheduling a local event. This
returns a reference only for an active, accepted join with a healthy
mailbox. It carries the owner's generation and revision, topic and join
reference. It retains no client request, credentials or private state.
Use it only on its original hub. Hold it through any delay so a leave
and rejoin cannot redirect work to the new membership. The
[probe helpers](../channeltest/#exercise-local-server-messages) exercise
the same operations without manufacturing a join generation.

`hub.info(peer, reference, event)` rechecks membership and the current guard
and by default invokes `channels.Inbox.handle_info` on the owner. Use
`hub.cast(peer, reference, event)` for a one-way server request handled
by the optional `Inbox.handle_cast`. An incoming client event with the
same name reaches only `SocketHandler.handle`. Both server callbacks see
the live connection assignments and channel state. They can push, change
state, broadcast or end the channel. A reply to a client reference is
invalid. The owner checks the guard again before applying a returned
action. A missing handler result or a stale reference yields `.Ignored`.

For a slow server callback, the [worker adapter](workers/#defer-server-messages)
can admit direct messages, casts or private group notices into the same
per-membership queue as client work. Select these independently by source,
topic and event. The ordinary inbox stays synchronous.

A custom executor can implement `Inbox.start` beside its ordinary handlers.
Return `.Inline` to continue synchronously, `.Busy` to refuse this admission
or `.Deferred` once the executor owns the event. The owner restores its
private maps when the callback returns. Preserve the original message
reference and source, and apply the result with
`hub.complete_inbox(peer, reference, kind, move action)` on the same hub.
Before refreshing the state of a waiting `.Notify` message, check
`hub.current_notification(peer, message)` on the original revision.
Check the current session and membership before starting any waiting work.
An adapter wrapping another `Inbox` should forward `start` for events it
does not handle itself.

For JSON group notifications an adapter can return a numeric token from
`Inbox.prepare_notification` to request a borrowed encoding before
deciding admission. The owner calls `Inbox.start_compact` instead of
`Inbox.start` on this same turn with the recipient, the adapter's token
and the text. Only an accepted job should make an owned copy. Return
true for deferred work and false for a refusal. The encoding covers only
`message.payload`. It adds no socket or channel assignments.

The default returns `.None` and keeps the ordinary `start` path. Binary
events and single-address messages also use `start`. A delegating wrapper
can forward both optional methods to preserve the optimization.

When an action replaces an existing private selection, the owner calls
`SocketHandler.cancel_notifications(id, generation)`
after committing the list. Use this optional callback to release waiting
notices for the old selection. Keep the channel and its other messages
alive. Forward the callback when wrapping another handler.

The optional `Inbox.assigned_group(identity, values)` chooses an extra
public disconnection group from a connection's private assignments.
This keeps the ordinary `Inbox.socket_id(identity)` group active. An app
can therefore end just one type of session or revoke the whole account.
Use separate public names for these groups. Never return credentials.

The [publisher adapter](publisher/) supplies a bounded, task-safe entry
point for private server messages, scheduled replies, local and cluster
broadcasts and disconnection by public group. Its [example](../../examples/publisher_chat/)
shows an HTTP request changing just one subscription's state.

## Private inbox groups

Select group names in the authorized join result when several live views
should react independently to a server-side change. Each subscription
belongs to one accepted membership. Two channels on the same socket can
both subscribe. This example refreshes each view separately.

```blood
// Inside SocketHandler.join, after authorization.
channels.Join { accept: true, info_groups: ["survey:region"] }

// On the owner, with an Inbox layer.
let receipt = hub.notify("survey:region", channels.Push { event: "refresh" })?
```

A task or HTTP worker uses [Publisher.notify](publisher/#private-inbox-groups).
The owner snapshots current member IDs and decodes the event once.
By default it calls `Inbox.handle_info` on each active membership. Its message carries the
actual channel topic, join reference, generation, socket assignments
and latest private state. Only the application's explicit actions can
push, broadcast, update state or end that channel. The subscription
name and event do not enter public broadcast routing, Presence, the
peer link, inventory, observations or automatic client output.
Public and private names can coincide without sharing subscribers.

An authorized handler can replace its own subscriptions at any time.
Return `Action { update_info_groups: .Some(["survey:city"]) }` to
subscribe only to that group, or `.Some([])` to stop receiving updates.
Leaving the field unset keeps the existing subscriptions. The membership
stays joined with its original reference and state. A handler can move
itself to another group while processing a notification. This affects
subsequent notifications. Other current members still get their turn.

Select permitted names in trusted application code. Never accept arbitrary
groups from client payloads. The [panel example](../../examples/publisher_chat/#one-refresh-for-several-independent-panels)
maps pause and resume events to fixed lists. A duplicate, invalid or full
group rejects the whole action before state, subscriptions, presence or
output change. The error carries no private group names. A replacement
can reuse its own capacity. Worker results count both public and private
subscription names against their event and byte budgets.

`Limits.info_groups` uses [pubsub.Limits](../pubsub/). Defaults allow
1,024 private groups, 4,096 subscribed memberships, 16 groups per
membership and 64 members per group. Names must be unique within
each list and occupy 1 through 255 bytes. A narrower `topic_bytes` also
applies. A bad name or exceeded limit rejects the entire join before
registering any public or private membership. Pending and refused
joins have no address. Leaving, failing, replacing or disconnecting a
channel removes its registrations before running termination callbacks.

The event uses the ordinary application name and payload rules and
must fit `message_bytes` including its event name. An invalid event
fails before delivery. An empty group returns an empty receipt.
Accepted actions or worker admissions count as delivered. Absent handlers
and inactive sessions count as filtered. A full mailbox, worker refusal
or bad action counts as refused. One refusal leaves other recipients
eligible. A worker refusal leaves the client's outbound queue usable.
Direct handlers run synchronously on the owner. Keep them short, avoid
blocking and choose a fanout cap that fits the application's per-event
work. For deferred callbacks, inspect the worker pool's separate
completion and cancellation counts.

Use `hub.notify_owned(group, move event)` when transferring a binary event.
The owner lends that buffer to each direct handler. The ordinary `notify` keeps
the caller's input intact by copying binary data once per nonempty group.
Both decode JSON once on the owner. The owner prepares compact JSON only
when requested, once for a delivery pass or once per page when splitting
work over multiple turns. The parked cursor keeps only its decoded body.
Deferred handlers need an owned input per accepted recipient. One reusable
vector per hub snapshots the bounded member IDs. The allocation tracks
peak group delivery and contains no payload or retained channel references. See the
[owner allocation check](../../examples/publisher_chat/#private-group-allocations).

### Share admission opportunities within a private group

If a callback queues work in a shared pool, the first few members may
take its available slots on every update. For refreshes where each panel
can query current state, select a rotating order.

```blood
let limits = channels.Limits { notification_order: .Rotating }
let options = socket.Options { channels: limits }
```

The default, `.Membership`, visits members in their current stored order.
Departures can change that order. `.Rotating` moves the first visit by one
position on every nonempty multi-member selection, wrapping at the end.
Each private group gets a separate position. `notify`, `notify_owned` and
`begin_notification` use the same sequence. A multi-turn delivery consumes
one position when selected. Cancelling a cursor does not rewind it.

With eight stable members and capacity for the first recipient on each
update, all eight get a turn over eight consecutive updates. This policy
affects the order of callback offers only. Delivery can still fail under
changing load, revoked authorization or membership churn. It adds no retry
or replay. Public broadcasts and each worker's ordered channel queue keep
their existing behavior.

Each active rotating group with two or more members can retain its name and
one numeric position. Dropping to one member retires the position. A
departure or replacement checks only the groups of that membership.
See the [owner tests](rotation_tests.blood) and
[mixed transport check](../../tests/cluster/inbox_rotation.py).

### Deliver a private event over several turns

A custom owner can call `hub.begin_notification(group, move event)?`
once, then `hub.advance_notification(mut cursor, 8)` once per turn while
`cursor.remaining() != 0`. Each receipt describes only that turn. A zero
limit makes no progress. Keep the cursor on the creating hub, advance
it in order and drop it to cancel unvisited recipients. The
[publisher](publisher/#limiting-private-callbacks-per-turn) can manage
this automatically.

Selection and payload validation happen up front. The cursor retains
one decoded message, or one transferred binary buffer, and one member
ID per selected channel. No recipient's addressing, socket assignments
or channel state stay in the cursor between turns. A completed cursor
releases the message and returns the ID buffer for reuse. Keep a bound
on concurrent cursors if writing a custom owner.

Each visit uses current channel state, mailbox and authorization.
A later join, a rejoin with an identical client reference, or a
replacement of the private list through `update_info_groups` cannot
inherit an earlier selection. Replacing even an overlapping list starts
a new registration. Leave the field unset to keep a pending delivery
eligible. Each private membership stores one extra 64-bit registration
counter shared across all its group names. If the hub exhausts its
64-bit selection counter it rejects new nonempty cursors with
`.Metadata`. Immediate notifications remain available.

## Dynamic presence

An application may accept an unlisted observer with
`Join { accept: true, presence_snapshot: true }`. Its initial state includes
all visible local and remote devices. The observer contributes no entry.
Tracking controls visibility only. Authorize room access separately.

| Action field | Result after the ordinary reply |
| --- | --- |
| `tracking: .Track(Tracking { key, meta })` | Start a public device entry. The caller gets the merged snapshot and other subscribers get a join diff |
| `tracking: .Untrack` | Remove this device and emit a leave diff without dropping the channel. Repetition is harmless |
| `update_presence: .Some(meta)` | Replace an existing record and publish the old and new references together |
| `tracking: .Patch(patch)` | Apply selected changes to this device on the owner and emit one replacement diff |
| `presence_snapshot: true` | Send a fresh state only to the caller, including any changes from this action |

[PresencePatch](patch.blood) takes a map of `put` fields and a list of
`remove` names. It replaces whole top-level values, including JSON null.
A missing removal key is harmless. Supply between 1 and 128 distinct
names, each 1–255 UTF-8 bytes, excluding `phx_ref` and `phx_ref_prev`.
A name cannot appear in both lists. If `expected_ref` is present it must
equal the current device reference. Without the check, disjoint edits
accumulate and the last committed write to a field wins. Even a successful
edit which preserves all values publishes a fresh reference. The worker
result budget includes both JSON collections and the optional reference.
The tracker checks the merged record before replacing it.

Tracking an already listed device, updating a hidden device or combining
a metadata update with a tracking change rejects the action. Private
state and other effects are unchanged on those errors. The observer can
still receive ordinary events after hiding. A later reveal creates a
fresh public reference. The application chooses the public key locally.

`hub.presence_by_key(topic, key)` merges only the requested public group's
metadata from attached owners. It scans the bounded records on that
topic and avoids cloning unrelated device metadata. An unknown key has
an empty `metas` list. For a full room use `hub.presence_state(topic)`.

The socket owner bounds a client snapshot by the remaining mailbox bytes
before building it. An oversized snapshot marks only the recipient's
mailbox full, with no partial `presence_state`. The usual packet limit
also accounts for the final Phoenix envelope. Applications that need
encoded data can call `hub.presence_json(topic, max_bytes)` to enforce
their own budget. This uses the [presence state writer](../presence/).

The [topic router](topics/) matches literal and trailing-wildcard names
to application-defined handlers or policies. It is independent of presence.

## Server calls

An application can request a bounded response from one membership with
`hub.call(peer, reference, event, max_response_bytes)` on the owner or
`p.call(target, event, timeout_ms)` from an independent task through the
[publisher](publisher/). Supply a `channels.Calls` layer. Its
`handle_call` receives the current private state and returns an optional
`channels.Answer` with a JSON value and channel action. Only the producer
receives that value. The handler cannot acknowledge an unrelated client
message. Invalid and oversized results do not apply any channel effects.
An owner-side callback must finish promptly. For private reads behind
earlier work, [select the same worker queue](workers/#order-private-server-calls)
for both the update and the call. Direct `hub.call` stays synchronous.

### Adapting a private request

[The request API](call_sender.blood) separates admission from the private
result. `hub.request_call` first checks the target and borrows the
membership's assignments and state. It offers the request and a linear
`CallSender` to `Calls.start_call`. An adapter can return the handle in
`.Inline` to invoke `handle_call` on the owner, or in `.Busy` to reject
admission. Inline is the default. Forward `start_call` and `handle_call`
together when delegating to another adapter.

An adapter returning `.Deferred` owns the one reply handle and a
generation-bound job. Bound this storage, recheck membership and
authorization before promoting waiting work, and use the original
revision when applying a completed action. On the owner, pass the
submitted reference, optional answer and handle to `hub.complete_call`.
It rechecks the lifetime, response budget and authorization before
applying an action and returning the value to the waiting task. The
client can observe the action's effects, such as a push or a close.
The answer itself remains private.

If you supply the producer, use a fresh one-slot
`std.sync.Channel<channels.CallResponse>` per request. Give
`CallSender.new` its sink, a shared `std.sync.WaitFlag` and a byte
limit. The sender attempts delivery once without blocking. Releasing
the last sink closes its channel. Signal the flag if the caller stops
waiting. A running callback can check cancellation before external
effects, but abandoning a wait cannot roll back an action.

For work that cannot complete, consume the handle with `reject`,
`timeout` or `close`. Use `release` when the sender was never admitted
or the caller abandoned its wait. Admission and completion methods
never wait on the listener. The [publisher](publisher/#request-a-channel-result)
provides the waiting side and the cancellation signal.

## Measurement

The [layer probes](../../bench/layers/) separate membership state,
presence and topic lookup from the listener. Use `blood bench bench/layers
-k membership_ --json` for a repeated frame and reply with an empty,
read-only or replaced map. Filter on `presence_` to compare full-list
and single-key access or grouped and bounded JSON encoding. Filter on
`topic_` for a literal, an early or late wildcard and a missing topic.

Allocation checks with Blood 0.0.23 on Linux x86-64 used three samples
of the probes above. They count heap allocations per operation inside
the measured loop. The fixture uses four owners with one device each
under sixteen shared public keys.

| Operation | Allocations | Heap bytes |
| --- | ---: | ---: |
| Return all keys, then select one | 346 | 25,976 |
| Return one key directly | 21 | 1,448 |
| Group every key and encode the map | 347 | 27,668 |
| Encode a bounded client snapshot | 43 | 8,448 |

In the membership fixture one client repeatedly sends a short event and
receives an empty reply. The read case loads two short fields. Its six
allocations include a private copy for the callback. Replacing the fields
used to clone them again on storage and encode them just to check size.
Moving the validated map and counting bytes with Blood’s JSON encoder
reduces the write case from 17 allocations and 1,208 bytes to 11 and
808 bytes. A membership with no state still uses one allocation and
136 bytes. These counts cover the fixture, excluding joins, network
buffers and application I/O.

## Writing to a custom transport

The hub owner calls `Hub.write_next` to transfer one packet into a
transport buffer. This example uses Blood HTTP's frame encoder.

```blood
priv fn frame(mut tx: std.bytes.Bytes, p: channels.Packet) {
    let code = if p.binary { http.WS_OPCODE_BINARY } else { http.WS_OPCODE_TEXT }
    http.ws_encode_frame_into(mut tx, true, code, p.bytes, .None)
}

let wrote = channels.Hub.write_next<std.bytes.Bytes>(mut hub, peer, mut tx, frame, remaining)
```

Check the session and `hub.full(peer)` before draining a queue. Schedule
a write when `hub.changed()` reports a peer and call `hub.acknowledge()`
after scheduling. The owner must keep a peer scheduled while it has output.
The optional byte budget applies to the Phoenix packet. Allow separately
for framing or escaping in the destination. A missing peer, empty mailbox
or next packet above the budget returns false without invoking the writer.
To avoid starving a large packet, accept any legal size on a fresh buffer.
Keep the callback synchronous and use a separate step for network writes.

For an exact transport budget, call `hub.measure_next(peer, measure)`.
The callback borrows the next packet and returns the byte count for its
destination encoding. Measurement neither consumes a packet nor releases
any shared readers. An empty or absent mailbox returns `None`. Remeasure
after any intervening mailbox mutation. The [long-poll codec](socket/poll_page.blood)
uses this before writing escaped text and base64 into a bounded reply.

An adapter that can reuse an identical encoding may inspect
`hub.shared_packet_key(peer)` immediately before `write_next`. Only an
already shared front packet has a key. The number belongs to a single
hub for its lifetime. Distinct broadcasts and serialized versions get
different keys, even when the message text matches. Direct sends and
private replacements have none. Recheck after any mailbox change.
Authorize and consume each delivery in the usual way. A matching key
says nothing about a recipient's permissions, negotiated settings or
compression history. The [WebSocket adapter](socket/extension_frames.blood)
uses the key with identical settings and reset histories for one poll turn.
The [long-poll listener](socket/#reusing-long-poll-broadcast-output) can
reuse just the escaped text or wrapped base64 for a shared packet in
the same output pass. Set `poll_shared_bytes` to opt in.

The callback borrows the packet until it returns. Both bundled transports
use this path. An adapter which needs ownership can still call `hub.pop`.
That API copies a shared packet while other readers remain. Each queue
counts the full packet against its own byte limit in either mode. Dropping
a connection releases its references, including any undelivered items.

For synchronous [channel tests](../channeltest/#consume-a-matching-reply-or-event)
a trusted owner can inspect a zero-based position with
`hub.inspect_queued(peer, position, inspect)` and immediately claim it
with `hub.discard_queued(peer, position)`. A missing position, absent peer
or overflowed mailbox makes the discard return false. The operation
preserves the order of other deliveries and can move the entire prefix
of the queue. A position expires at the next mailbox change. Keep network
delivery in FIFO order with `pop` or `write_next`.

`hub.mailbox_usage()` reports packet counts and current logical and
retained bytes across the owner's queues. A shared packet counts once
per recipient in logical bytes and once in retained bytes. The latter
excludes capacity, queue metadata and messages already transferred to a
transport. Sampling scans all peers and outstanding shared packets.
No names or payloads are returned.

### Broadcast allocations

Run `blood bench bench/layers -k drain_fanout_ --json`. The fixture
broadcasts one binary message, then drains every recipient into a reused
output buffer. It excludes joining, payload creation and network I/O.
On Blood 0.0.23 for Linux x86-64, the allocation counters in three
samples gave the following results.

| Readers | Body | Separate packets, allocations / bytes | Shared writer, allocations / bytes |
| ---: | ---: | ---: | ---: |
| 1 | 1 KiB | 2 / 1,648 | 2 / 1,648 |
| 16 | 32 B | 17 / 1,136 | 2 / 176 |
| 16 | 1 KiB | 17 / 24,808 | 2 / 1,648 |
| 16 | 16 KiB | 17 / 262,633 | 2 / 16,528 |

Each column counts allocated heap bytes per operation. Capacity growth
means this can exceed the number of encoded bytes. For a single reader,
moving the original costs less bookkeeping. For multiple recipients the
owner shares packets at least 128 bytes long, plus shorter packets for
groups of eight or more. The thresholds are tuning choices. Recheck them
with representative message sizes before depending on their cost.

### Binary ingress allocations

The [binary fixtures](../../bench/layers/binary_ingress.blood) receive
a 32 KiB V2 upload, validate it, invoke a joined handler and drain its
small JSON reply. The WebSocket case includes unmasking. The long-poll
case includes base64 decoding and batch creation. Neither includes
network or HTTP parsing.

Blood 0.0.25 on Linux x86-64 reported the following allocations and
heap bytes per operation. The earlier adapter copied the body out of
a decoded transport frame. The owner now moves that body inside the
same allocation.

| Adapter | Earlier count / bytes | Owned count / bytes |
| --- | ---: | ---: |
| WebSocket | 3 / 65,705 | 2 / 32,929 |
| Long poll | 4 / 67,249 | 3 / 34,473 |

```sh
mkdir -p build
blood bench bench/layers -k binary_ingress_ --samples 3 --json > build/ingress.json
python3 tests/chat/allocations.py --binary build/ingress.json
```

The check allows 8 KiB beyond the payload and caps the number of
allocations shown in the owned column. Fragment assembly, decompression,
an application that retains a copy, and deferred worker handoff have
separate costs.

### Checking channel allocation budgets

```sh
mkdir -p build
for name in socket_assigns membership_ drain_json_
do
    blood bench bench/layers -k "$name" --samples 3 --json > "build/$name.json" || exit 1
done
python3 tests/chat/allocations.py build/socket_assigns.json build/membership_.json build/drain_json_.json
```

We measured extra copying when the owner cloned the connection record
and channel state on every event. The synchronous callback now borrows
both values. The owner restores them before applying the result, so a
close or failed update still sees the last committed values. Independent
workers and retained application values still need their own copies.

On Blood 0.0.24 for Linux x86-64 the two-field membership read dropped
from six allocations (472 bytes) to one (136 bytes), the same as an empty
membership. Replacing the map still needs six allocations. A 40-byte
connection snapshot dropped from two allocations (200 bytes) to one.
Carrying a 1 KiB string also used one allocation. Decoding a larger
record or returning fields in a reply can cost more.

The `membership_info`, `membership_cast` and `membership_call` cases
apply an empty JSON event directly on the owner. Each handler checks
the current 1 KiB assignment and two-field membership state. The call
returns a Boolean. Borrowing those fields brought all three cases from
six allocations (1,880 bytes) to zero, matching the empty connection.
These cases exclude publisher queues, scheduling and network I/O.
Retaining a copy or changing state still costs extra.

The same ownership rule now covers join and termination. With Blood
0.0.25 on Linux x86-64, a 1,500-byte private string added one allocation
(1,544 bytes) per joined topic and one per terminated topic. Across 16
topics, borrowing the setup saved 24,704 bytes during admission and
another 24,704 during shutdown. These are cumulative allocations after
setup and exclude network I/O. The [lifetime tests](assignment_lifetime_tests.blood)
compare small and large setups through refusal, deferred completion,
replacement and shutdown.

The JSON broadcast cases send the same 1 KiB body to 16 recipients.
Taking ownership of each packet with `pop` required 16 allocations
(24,704 bytes). Borrowing packets with `write_next` required one
allocation (1,544 bytes) for either V1 or V2. A room with eight clients
on each serializer required two allocations (3,088 bytes), including when
each client had a different private record. The [regression check](../../tests/chat/allocations.py)
allows up to 2 KiB per serializer and compares each private-data case
against its empty baseline. These are allocation limits for the fixtures,
independent of network latency or scheduling.

## Using a peer backend

A local hub has no transport dependencies. To replicate it through
a custom publisher, implement [`pubsub.Backend`](../pubsub/#adapting-a-different-backend).
The [built-in mesh](cluster/bridge.blood) uses the same public owner
operations as the [in-memory example](backend_tests.blood).

1. Before accepting local clients, call
   `channels.Hub.use_backend<B>(mut hub, backend, config)` with the
   concrete backend type in place of `B`. A false result rejects startup.
   The smaller publication limit wins. Cluster disconnects require an
   authenticated profile.
2. Before polling the transport, call
   `channels.Hub.flush_backend<B>(mut hub, mut backend)` if
   `hub.has_publications()`. An invalid outgoing batch resets all
   connected links and returns false. Still process their departures.
3. Poll the backend and collect ordered changes. Call
   `channels.Hub.apply_changes<B, pubsub.Change>(mut hub, mut backend, move changes)`.
   Use `apply_channel_changes` with the same arguments under the local
   `SocketHandler` for [opt-in broadcast recovery](cluster/#channel-recovery).
   It can generate local Presence departures during the turn. Flush
   them in step 2 before polling again.
   Use the backend's own report type instead of `pubsub.Change` when
   available. No local callbacks may introduce new public messages
   between flushing and applying the changes.
4. Schedule clients in `hub.changed()`, clear the notifications after
   scheduling, then continue the owner loop. Pending publications or
   transport work must wake the poller.

A failed initial snapshot, bad incoming publication or peer beyond the
node limit rejects only that peer. Unrestricted links can share a single
immutable snapshot in one turn. Incoming publications never
enter the outgoing queue. A stale departure cannot remove an owner
using a new incarnation.

Keep the same profile for the owner's lifetime. Passing changes with a
foreign profile or before flushing pending publications returns false
without applying the batch. Treat this as a driver error and restart
with a fresh synchronization. The lower-level attach, relay and
publication operations remain available for independent integrations.

### Restricting a peer backend

For [per-link topic rules](../pubsub/#routing-between-authenticated-peers)
use `Hub.use_routed_backend<B>` followed by `Hub.flush_direct_backend<B>`.
The plain installers refuse a routed profile. The hub binds to the
authenticated source and a copy of its table. Connection changes must
continue to identify the same backend and routed mode.

The owner filters topics before serializing a reconnect snapshot, so
each link spends its budget only on permitted devices. Use
`hub.local_snapshot_for(node, budget)` for a named destination.
`hub.local_snapshot()` returns `.None` when a destination is required.
The raw publications queue can contain data for different destinations.
Always pass it through the routed transport. The hub skips the queue
entirely for a topic excluded from all currently attached peers.
An application can still broadcast that topic locally.

`hub.destinations(topic)` returns connected peers permitted for one
topic. Without a topic, it returns all connected peers on a directed
backend. `hub.destinations_at_most(limit, topic)` refuses a list that
would exceed the limit. The hub checks the route again when addressing
a publication. A blocked destination yields `.Unavailable`.

## Public presence profiles

Set `channels.Limits.fetch` to `.Some(presence.Fetch { load: profiles })`
to [enrich each public group](../presence/#adding-public-group-fields)
for local clients. This applies to snapshots, ordinary changes, replicated
updates and owner loss. A display name can appear once per public user
regardless of device count. Keep session data and private identities out of
public profile fields. Every local subscriber gets the same projection.

Each receiving node supplies its own data. A peer receives the original
device metadata and public keys only. The application-facing
`hub.presence_state` and `hub.presence_by_key` also retain the raw groups.
`hub.presence_json(topic, max_bytes)` returns the configured client
representation. Add `.Some(key)` as the third argument to group only
that public key. A [publisher](publisher/#read-a-public-presence-snapshot)
can request the same snapshot from a separate server task.
`hub.presence_details(topic, key)` returns one group and its optional
validated profile. An absent key does not trigger a profile lookup.

An owner can replace its preloaded data with `hub.set_fetch(.Some(source))`
or restore ordinary grouping with `hub.set_fetch(.None)`. Subsequent
snapshots and diffs use the replacement. Updating the table queues no
traffic. `Action.presence_snapshot` sends the full updated object, but the
[Phoenix client](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/presence.js#L68-L102)
ignores profile-only edits in a snapshot when device references match.
For an idle client, use [background profiles](PROFILES.md) to send the
changed groups as a diff. Compare ordinary and preloaded snapshots with
`blood bench bench/layers -k presence_ --json`.

With Blood 0.0.23, four owners and 16 users with four devices each, the
bounded snapshot used 43 allocations and 8,448 heap bytes per iteration.
Adding a generated display field for each user raised that to 134 and
41,600 bytes, including the application's profile maps. An earlier design
copied each key and serialized each profile separately, using 166 and
44,160 bytes. Borrowing grouped keys for one lookup and writing additional
fields directly into the final buffer kept the ordinary path unchanged.

Blood 0.0.24 reproduced the 43 and 134 allocation counts. Selecting one
user's four devices before serialization needed 8 allocations and
1,408 heap bytes in the same fixture. The lookup still scans the topic on each owner.

## Observe public metadata on the server

An optional `PresenceHandler` receives the same kinds of changes as
[Phoenix.Presence.handle_metas](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/presence.ex#L368).
The owner records a local change or a committed replica change, then runs
your callback during its next drain. The event contains an exact topic,
one public `presence.Diff` and an origin of `.Local`, `.Peer` or
`.OwnerLoss`. The second argument borrows all public keys on that topic,
with the devices remaining immediately after **this** change. Application
state lives in your handler. No local socket needs to subscribe.

Opt in to a fixed set of topics before opening any connections. The
[listener attachment](socket/#observe-presence) manages setup, draining and
graceful shutdown. A custom hub owner can call `hub.watch_presence(config)`
once, check `hub.has_presence_events()` and call `hub.flush_presence()`
with a `PresenceHandler` provided. Drain after disconnects as well.
Custom owners control the optional `init` and `stop` callbacks.

| Setting | Default | Meaning |
| --- | --- | --- |
| `topics` | Required | 1–32 distinct exact names within the membership limit, at most 255 bytes each |
| `messages` | 64 | Pending changes across all watched topics, 1–1,024 |
| `bytes` | 262,144 | Sum of topic and encoded diff bytes, 1–4,194,304 |
| `state_bytes` | 65,536 | Encoded public group map per topic, 2–1,048,576 |

These are serialized sizes. Retaining typed fields and map entries takes
additional heap space. An ordinary update copies only changed metadata
into the current map. Both callback arguments expose public device data
before any local profile enrichment. Keep secrets out of public metadata.
Avoid blocking on I/O or waiting for a publisher reply from this owner.
Use a [bounded Presence inbox](PRESENCE_INBOX.md) to process the same
changes on a background task. A slow reader receives a replacement
snapshot for each affected topic.

If an event cannot fit, the owner discards that topic's queued changes.
Other topics retain their order. At the end of the batch it calls
`resync(topic, .Some(groups))` with a fresh complete map. Replace any
application cache for this topic. If the complete map exceeds its budget,
`resync(topic, .None)` invalidates the cache. The next change on that topic
triggers another snapshot attempt. No retries run while the topic is idle.
The journal is in memory and carries no durable history. Treat resyncs as
replacement state and count deltas only between them.

Run `blood bench bench/layers -k presence_watch --json` to measure a local
metadata change with and without the callback. The companion cases add
64 replicated users while keeping local delivery and peer count fixed.

In Blood 0.0.24 the two unobserved cases allocated 38 times and 7,048
heap bytes per change. The observed cases both allocated 44 times and
about 7,620 heap bytes. An earlier journal rebuilt its vector on every
drain, allocating 45 times and over 9,000 bytes per change. Retaining a
bounded deque keeps its capacity for the next batch. This measurement
covers a single changed public key, one local client and one peer.
A resync or application work inside a callback has a separate cost.

## Delivering to one peer

The [cluster attachment](cluster/bridge.blood) automatically enables
addressed application sends for authenticated mesh links. A custom backend
can opt in by implementing [`pubsub.Directed`](../pubsub/directed.blood)
alongside `pubsub.Backend` and using `Hub.use_direct_backend` and
`Hub.flush_direct_backend`. Ordinary `Hub.use_backend` installations
remain broadcast-only.

`hub.destinations()` returns current public peer numbers and incarnations.
Pass an entry to `hub.broadcast_to(peer, topic, event)`. A queued message
joins the ordinary outgoing batch in order, with one destination. The
source has no local fan-out, socket interception or subscriber delivery.
The selected peer processes a regular public event and never forwards it
again. An event is public to the whole selected topic on that peer,
including trusted [server subscribers](publisher/#subscribing-without-a-socket).

An invalid topic, reserved event, oversized payload, stale target or
exhausted outbox returns a specific refusal before admission. Use
`Hub.flush_direct_backend` even for mixed batches. `Hub.flush_backend`
refuses a directed batch and leaves it in place. An untyped
`hub.publications()` discards a directed batch as a gap to prevent sending
a restricted event to all peers. The optional [publisher](publisher/)
exposes the same capability to HTTP workers and native tasks.

## Presence for independent tasks

Socket members release their public metadata when they leave. Application
tasks can share that tracker through [bounded leases](leases.blood).
The [publisher attachment](publisher/#tracking-an-application-task)
manages the owner lifecycle and scheduling for ordinary callers.

For a replacement owner, call `enable_leases` before the first connection
with a fresh private `LeaseIssuer` per listener lifetime. The publisher
uses its own 128-bit random owner value. Pass monotonic milliseconds to
`hub.lease(move request, now_ms)` and `hub.expire_leases(now_ms)`.
Include `hub.until_expiry(now_ms)` in the poll timeout in nanoseconds,
including a zero timeout for overdue work. Release task metadata with
`hub.close_leases()` before the final presence observer drain.

A task gets a tracker ID distinct from every socket. It never joins the
socket delivery bus or appears in connection inventory. Its updates go
through the same public presence diff, observer and peer replication
paths as socket devices. A peer reconnect includes still-live tasks in
the owner's snapshot. The originating owner alone renews and expires its
devices. Losing that owner removes its entire replica.

Treat the returned `Lease` as the capability. Its `storage_slot()` is
a reusable index below the configured capacity. Its `ticket()` is a
per-owner sequence number. Neither number grants access independently.
Application APIs that correlate external requests must also check caller
authorization and listener lifetime.
