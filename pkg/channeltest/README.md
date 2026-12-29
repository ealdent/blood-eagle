# Testing channels

Provide a [SocketHandler](../channels/api.blood) implementation, create one shared hub and connect a probe per client. Messages travel through the selected Phoenix serializers and channel callbacks without opening a socket.

```blood
provide { Rooms } {
    let hub = channels.Hub.new(channels.Limits {})
    let reader = channeltest.Probe.connect(mut hub, channels.Connect { target: "reader" })?
    let tag = reader.join<Map<str, str>>(mut hub, "books", Map.new())?
    let _ = reader.reply(mut hub, "books", tag)?
    assert reader.close(mut hub)
}
```

`join`, `push` and `leave` hand back the generated reply reference. A return value indicates the hub accepted the frame. Inspect the application result with `reply` using the exact topic, reference and expected status. A rejected join also has a reply, with status `"error"`. The probe remembers the client reference of each accepted or pending join.

For [deferred joins](../channels/#authorize-a-join-asynchronously) use
`join` and save its tag. While `hub.joining(probe.id, topic)` is true,
`leave` can cancel that request. Application pushes return `.NotJoined`.
After the executor completes the request, `reply_as` checks the response
with the original tag. A successful join then accepts ordinary typed
requests. See [a deterministic two-version test](deferred_tests.blood).

`next`, `event` and `reply` consume exactly the next message, failing on an unexpected frame or empty queue. Check presence snapshots and diffs in their expected order. Use the binary helpers below for opaque bytes. Call `close` to exercise leave and disconnect callbacks. Use [real clients](../../tests/chat) to test timers, protocol upgrades and network loss.

Run `blood test pkg/channeltest` for a [two-client example](probe_tests.blood).

## Connection admission

Use `Probe.connect` to exercise only the final owner policy. To test the
same admission path as a real transport use `Probe.begin_connect`.
It returns `.Ready(probe)` for a local decision or `.Pending(ticket)`
for a deferred lookup. The ticket reserves one place in the hub and has
no mailbox.

```blood
// Inside a test with an application that defers connection checks
let request = channels.Connect { target: "member", auth_token: .Some("fixture") }
let .Pending(ticket) = channeltest.Probe.begin_connect(mut hub, move request)?
    else { assert false; return }
assert channeltest.Probe.take_connect(mut hub, ticket)?.is_none()
let decision: Map<str, std.json.Value> = Map.new()
decision.insert("approved", .Bool { value: true })
assert hub.complete_connect(ticket, .Continue(move decision))
let .Some(reader) = channeltest.Probe.take_connect(mut hub, ticket)?
    else { assert false; return }
assert reader.close(mut hub)
```

The owner rechecks the original request with the lookup values on
collection. A denied or stale ticket fails with `Access.Denied`.
A busy policy or excessive result fails with `Access.Capacity`. Use
`hub.abort_connect(ticket)` to simulate a lost connection. The
[admission tests](admission_tests.blood) exercise both serializers and
read an approved private preference during the first channel join.

[Per-connection limits](../channels/#per-connection-channel-limits) apply
to ordinary and deferred probes. An excess join produces a correlated
error. Read it with `reply_as` and status `"error"`, then check an existing
channel still accepts events. The [example](limits_tests.blood) exercises
V1, V2 and a custom codec, then reuses a slot after leaving.

## Consume a matching reply or event

Use `take_reply_as` when a channel can push notifications while a request
is in flight. An earlier notification stays queued for the next assertion.

```blood
let tag = reader.push<Edit>(mut hub, "books", "save", input)?
let saved = reader.take_reply_as<Edit>(mut hub, "books", tag)?
let change = reader.take_event_where<Edit>(mut hub, "books", "change",
    { item => item.value == saved.value }, .Broadcast)?
assert change.value == saved.value && !reader.has_reply(hub, "books", tag)?
```

Like [Phoenix.ChannelTest assertions](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/channel_test.ex#L530-L648),
the selective helpers consume only the first matching packet. They inspect
the bounded mailbox synchronously and never wait for future messages.
Finish deferred work first. Keep using `reply_as`, `event_as` and `next`
to assert strict delivery order.

* `take_reply_as<T>` matches JSON by topic, request reference and status
  (default `"ok"`). `take_event_as<T>` matches topic, event and delivery
  (default `.Either`). `take_event_where<T>` also requires a typed predicate
  to accept the payload. Returning false leaves that candidate in place.
* `take_reply_binary` and `take_event_binary` select opaque bytes with the
  same envelope checks. They skip JSON packets, and JSON helpers skip
  binary packets. Custom client codecs normalize each candidate before
  selection. Legacy V1 supports only JSON and delivery `.Either`.
* A private event carrying a join reference or a binary reply must belong
  to the latest join known to the probe. JSON replies use the exact request
  reference, including for denied joins. An event check never takes a
  `phx_reply`.
* `Error.Empty` means no match. A matching JSON envelope with the wrong
  payload schema reports `Error.Payload` before evaluating the predicate.
  Malformed wire data, unsupported versions, and disconnected or overflowed
  peers fail explicitly. Failed assertions consume nothing.

A scan visits at most the current queue length. On success the
[owner](../channels/select.blood) moves earlier entries in place and
releases exactly one delivery, including its share of any shared packet.
No secondary queue can grow while the test skips unrelated messages.
See [interleaving and overflow tests](select_tests.blood).

## Refute an event or reply without consuming the queue

```blood
let tag = reader.push<Edit>(mut hub, "books", "save", input)?
assert reader.has_reply(hub, "books", tag, .Some("ok"))?
assert !reader.has_event(hub, "books", "removed")?
let saved = reader.reply_as<Edit>(mut hub, "books", tag)?
```

`has_event` checks the exact topic and event of a push or broadcast.
`has_reply` checks topic and request reference, optionally matching one
status. Both search the current bounded mailbox, including opaque binary
frames and shared packets. They leave ordering, byte accounting and shared
reader counts unchanged. A disconnected or overflowed mailbox fails
with `Error.Rejected`. The absence of a message on an unhealthy probe
cannot satisfy a negative assertion.

These synchronous checks inspect the current owner turn. Complete any
deferred work under test first. Keep using `reply` and `event` to verify
the exact order afterward. [Tests](pending_tests.blood) cover both
serializers, mixed binary and text replies, and two shared readers.

## Exercise local server messages

Take an accepted membership with `probe.member(hub, topic)`. Keep that
handle when simulating a delayed event. Looking up a new handle after a
rejoin would target the replacement instead.

```blood
// In a test that provides the channel handler, Guard, Inbox and Calls.
let shelf = reader.member(hub, "books")?
assert shelf.cast<Book>(mut hub, "replace", selected) == .Accepted
assert shelf.info<Book>(mut hub, "read", selected) == .Accepted
let pushed = reader.event_as<Book>(mut hub, "books", "book")?
let prior = shelf.call_as<Book, Book>(mut hub, "borrow", next, 4096)?
assert reader.empty(hub)
```

`cast` and `info` return the owner's delivery status. Only explicit
channel actions produce client events. `call_as` decodes a private
answer. Its optional byte limit defaults to 65536. Over-limit answers
fail with `CallError.Rejected(.TooLarge)` before the owner applies their
actions. A mismatched output type fails with `CallError.Payload` after
a valid answer's actions have run.

A pending, denied, full, revoked or disconnected membership cannot
supply a new handle. A stored handle uses its original hub's generation,
so leaving and rejoining invalidates it even if the client repeats its
join reference. [Membership tests](member_tests.blood) exercise both
wire serializers, revocation, queue overflow and current private state.

## Observe public broadcasts

To test the original publication and the socket's outgoing rule
independently, subscribe the test owner before connecting clients.
This splits the roles of
[Phoenix.ChannelTest.subscribe_and_join](https://hexdocs.pm/phoenix/Phoenix.ChannelTest.html#subscribe_and_join/2)
between one bounded observer on the hub and ordinary probe joins.

```blood
// In a test whose channel broadcasts incoming edits from the sender.
let hub = channels.Hub.new(channels.Limits {})
assert channeltest.subscribe(mut hub, ["books"])
let reader = channeltest.Probe.connect(mut hub, channels.Connect { target: "reader" })?
let input = Edit { value: "paperback" }
let tag = reader.join<Edit>(mut hub, "books", input)?
let _ = reader.reply(mut hub, "books", tag)?
let change = reader.push<Edit>(mut hub, "books", "edit", input)?
let _ = reader.reply(mut hub, "books", change)?
assert channeltest.broadcast_as<Edit>(mut hub, "books", "edit")?.value == "paperback"
assert reader.empty(hub) && !hub.has_broadcasts()

// Inject a publication from the test owner to trigger normal channel output.
let _ = channeltest.broadcast_from<Edit>(mut hub, "books", "edit", input)?
assert reader.event_as<Edit>(mut hub, "books", "edit", .Broadcast)?.value == "paperback"
assert !hub.has_broadcasts()
assert reader.close(mut hub)
```

* `has_broadcast(hub, topic, event)` checks an exact public event without
  consuming any messages. A match succeeds even when later events were
  lost. A missed match fails with `Error.Rejected` for unwatched topics
  and `Error.Gap(n)` for topics with unreported loss. A different topic's
  overflow leaves this check conclusive.
* `broadcast_as<T>` and `broadcast_binary` consume exactly the next
  public broadcast in order. Check the topic and event before decoding.
  The original is visible even when a recipient intercepts, replaces or
  suppresses it. A private push, reply or private inbox notification
  never enters this queue on its own.
* `take_broadcast_as<T>` and `take_broadcast_binary` select the first
  publication of the requested type, topic and event. To check a typed
  condition use `take_broadcast_where<Edit>(mut hub, "books", "edit", { e => e.value == "new" })`.
  A false predicate skips an item. Invalid JSON or a wrong schema fails
  without consuming anything. An unmatched read reports `Error.Empty`,
  `Error.Rejected` for an unwatched topic, or `Error.Gap(n)` when that
  topic lost events. Loss stays pending until an ordered read reports it.
  See the [public selection tests](select_broadcasts_tests.blood).
* `next_broadcast` returns the raw event and any remote node identity.
  Use `!hub.has_broadcasts()` to check this queue without consuming it.
  Probe mailboxes, including `event_as(..., .Broadcast)`, describe what
  the client received after all outgoing rules.
* `broadcast_from` and `broadcast_binary_from` send from the test
  subscription on a selected topic. Every eligible channel processes the
  event. The owner skips its own observation and still records the event
  for attached peers. These pure helpers cannot run termination hooks.
  In a handler, `Action.broadcast_from` excludes the originating socket
  from client delivery.
* Choose 1 to 64 distinct topics at setup. Optional message and byte
  limits default to 32 events and 65,536 logical bytes. Overflow preserves
  earlier events, then raises `Error.Gap(lost)` on the next read. Each
  check is synchronous. A valid subscription with no event ready returns
  `Error.Empty`. See the [executable tests](broadcasts_tests.blood).

To test a subscriber that can close or restart during a broadcast,
call `hub.publish_from_feed` under the handler. This follows
[Phoenix.ChannelTest sender exclusion](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/channel_test.ex#L516-L523).
The owner skips its own feed and each socket receives the outcome of
its own rule.

```blood
// The test subscribed to books before connecting. The reader joined
// and its outgoing rule returns .Close on chapter_end.
let chapter = channels.Push { event: "chapter_end" }
let sent = hub.publish_from_feed("books", chapter)?
assert sent.filtered == 1
reader.terminal(mut hub, "books", .Close)?
assert !channeltest.has_broadcast(hub, "books", "chapter_end")?
```

The [owner tests](owner_tests.blood) exercise a full feed, recovery on
a binary event and local delivery with a replicated Presence leave.

## Typed messages

```blood
@derive(std.Json)
priv struct Edit { value: str }

// Inside a test with a connected probe and a channel that echoes edits
let changes = Edit { value: "paperback" }
let joined = reader.join_as<Edit, Edit>(mut hub, "books", changes)?
let reply = reader.request<Edit, Edit>(mut hub, "books", "update", changes)?
assert joined.value == reply.value
let sent = reader.event_as<Edit>(mut hub, "books", "change", .Private)?
let shared = reader.event_as<Edit>(mut hub, "books", "change", .Broadcast)?
assert sent.value == shared.value && reader.empty(hub)
```

`join_as<Input, Output>` and `request<Input, Output>` send a frame and
consume exactly its immediate reply. Pass an optional final `"error"`
to expect a rejection. For deferred work keep the returned tag from
`join`, `push` or `heartbeat` and call `reply_as<Output>` when the
response is due. Heartbeats use the topic `"phoenix"`. A schema mismatch
returns `Error.Payload`. The typed APIs read a complete frame and decode
its JSON value into the requested type.

`event_as<Output>` checks the topic and event. Its optional delivery
argument defaults to `.Either`. Use `.Private` to require the stored join
reference or `.Broadcast` for a frame with no references. The same check
works for typed presence snapshots and diffs. A wrong frame returns
`Error.Unexpected` after consuming it. `empty` checks a connected,
healthy mailbox without consuming anything.

## Application serializers

Use a [client adapter](client_codec.blood) when the application supplies a
[server codec](../channels/#application-serializers). A probe uses V2
messages internally. Your adapter converts a client message to the actual
wire format and converts each incoming packet back to the V2 shape
expected by the assertions. The hub runs the same server codec as it
would behind the listener.

```blood
let hub = channels.Hub.new(channels.Limits { codec: .Some(server_codec()) })
let reader = channeltest.Probe.connect(mut hub, channels.Connect {
    target: "reader", serializer: .Custom, transport: .WebSocket,
})?
reader.use_codec(hub, channeltest.ClientCodec {
    encode: client_write, decode: client_read, bytes: 65536,
})?
let tag = reader.heartbeat(mut hub)?
assert reader.has_reply(hub, "phoenix", tag)?
let _ = reader.reply(mut hub, "phoenix", tag)?
```

Here `server_codec`, `client_write` and `client_read` are application
functions. See the [executable example](client_codec_tests.blood), which
adds different binary markers to requests and responses. Both client
functions take a borrowed byte slice, a binary flag, a byte limit and a
mutable `channels.Packet`. Set the output bytes and flag, then return
`.Ok(())` or an error from `channels.Invalid`. An adapter can change the
frame type, for example to carry a JSON reply inside a binary envelope.
Preserve the topic, event, references and distinction between a reply,
private push and broadcast.

* Bind once after successful connection. For deferred admission, bind the
  probe returned by `take_connect`. A missing adapter for `.Custom`,
  attempted rebinding or a non-custom peer returns `Error.Version`.
  No frame is sent or consumed by an unbound custom probe.
* `bytes` must be positive and defaults to 1 MiB. The probe checks
  both input and output lengths and checks UTF-8 on text output. Limit
  allocations in the callbacks too. The server enforces its own limits.
* A conversion error returns `Error.Malformed`. As with the built-in
  serializers, reading the next packet consumes it. `has_event` and
  `has_reply` can decode multiple packets and never consume any of them,
  including a malformed one. Keep callbacks pure and deterministic.

This tests the client packet contract, channel logic and server codec.
Use a real socket for HTTP negotiation, WebSocket fragmentation or
long-poll page framing.

## Legacy JSON

Use `channels.Connect { target: "reader", serializer: .V1 }` to run the
same probe against the legacy JSON envelope. Heartbeats, requests, replies
and presence helpers follow the negotiated format. V1 omits the outgoing
join reference, so presence checks use the topic, event and payload only.
An explicit `.Private` or `.Broadcast` check on `event_as` returns
`Error.Version` before reading a V1 packet. So do the binary helpers.
Leave the delivery mode at `.Either` for legacy events.

## Binary v2

```blood
let data: Vec<u8> = [0, 255, 42]
let tag = reader.push_binary(mut hub, "books", "cover", data)?
assert reader.reply_binary(mut hub, "books", tag)? == data
assert reader.event_binary(mut hub, "books", "cover", .Broadcast)? == data
```

These helpers encode the client's length-prefixed binary push and check
the three distinct server layouts for replies, private pushes and public
broadcasts. The body can contain arbitrary bytes, including invalid UTF-8.
A reply can still arrive from a callback that closed the channel.
The next join replaces the remembered reference. See
[the binary and typed tests](typed_tests.blood) for an executable fixture.

## Typed presence groups

Choose the group schema that your application expects. A group can
include both its `metas` array and public profile fields.

```blood
@derive(std.Json)
priv struct Device { phx_ref: str, phx_ref_prev: Option<str> }

@derive(std.Json)
priv struct Group { metas: Vec<Device>, display: Option<str> }

let state = reader.presence_state<Group>(mut hub, "books")?
let change = reader.presence_diff<Group>(mut hub, "books")?
```

The first call requires a private snapshot and returns groups by public
key. The second requires a broadcast and returns `joins` and `leaves`
using the same group type. The [test](presence_tests.blood) follows two
devices under one key, a metadata replacement and a disconnect.

## Channel endings

After consuming any preceding reply, call
`reader.terminal(mut hub, "books", .Error)?` to verify a recoverable
`phx_error`. Use `.Close` for an ordinary `phx_close`. The helper checks
the original join reference in the fields carried by the selected
serializer, consumes the frame and forgets the ended generation.
The probe remains connected and can join again explicitly. To test
[codec recovery](../channels/#recovering-a-failed-broadcast), trigger an
application action or call `hub.publish` under the handler. Consume any
successful private replies and pushes before checking the terminal
message. The [custom probe test](client_codec_tests.blood) also checks
the original broadcast on a V2 observer, then rejoins and verifies the
next event on both probes. The
[real client tests](../../tests/chat/phoenix.mjs) exercise the automatic
rejoin timer.
