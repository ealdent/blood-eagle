# Phoenix realtime compatibility

Use disposable data and credentials on trusted development hosts. Blood
Eagle speaks the Phoenix socket protocol to clients. Its server uses
explicit Blood owners, queues and worker tasks. Existing Elixir code and
Erlang cluster connections need separate integration.

## Choosing a listener

A WebSocket stays on the listener that accepted it. By default, route
**every GET and POST for one long-poll token to the same process**. That
process owns the session, queued replies and pending receive. Another
listener treats an unknown token as expired and returns logical 410.

Accepted GETs and successful POSTs both renew poll sessions by default.
An opt-in [receive deadline](socket/#expiring-unread-poll-sessions)
requires another GET even if uploads continue. The stock client's
[automatic fallback](socket/#automatic-fallback-and-orderly-leave) can
move from an unavailable WebSocket to a fresh, authorized poll.

[Phoenix can locate a remote long-poll owner][phoenix-poll] using its
process registry or private PubSub topic. Blood Eagle can forward a
resumption to [one explicitly trusted owner](cluster/#long-polling-across-listeners)
on an authenticated peer link. This exposes the request, credentials and
reply to both listeners. The owner retains the only copy of the session.
Rejoin and load fresh state after losing that owner.

A long-poll POST may contain up to 100 frames by default. The listener
validates every frame before dispatch. Optional [dispatch limits](socket/#sharing-a-listener-during-a-large-post)
share the owner with other connections while a batch runs. A waiting
GET can return an ordered prefix. The POST acknowledges after the
final dispatch. A failed request can have partial effects. The owner
can limit JSON values across all parked POSTs in addition to limiting
one incoming body. Application codecs pay for the larger of their
input and normalized frame sizes. Capacity failures before dispatch
have no channel effects.

The default [V2 codec](codec.blood) handles JSON arrays and binary frames.
[Opt-in V1](socket/#legacy-json) handles JSON objects with no join reference.
An application can configure [one more format](README.md#application-serializers)
with pure callbacks for input, replies, private pushes and shared
broadcasts. The listener matches exact versions by default. For
[Phoenix-style selection][phoenix-serializer], register up to eight
[additional requirements](socket/#additional-serializer-versions).
Blood uses Cargo syntax and preserves exact selectors ahead of ranges.
A WebSocket subprotocol does not select a serializer. The chat example
pairs custom callbacks with the
[Phoenix JavaScript client](../../tests/chat/custom.mjs) using an explicit
transport subclass for long polling.

[Phoenix broadcast failures](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L94-L155)
stop the affected channels so their clients can rejoin. Blood Eagle defaults
to disconnecting after a shared application codec failure and filtering
binary events for JSON-only V1 readers. The [application codec](README.md#recovering-a-failed-broadcast)
and [legacy JSON](README.md#legacy-json) have independent opt-in rejoin
policies. Both cover application broadcasts sent by a handler, a publisher
or a peer through the [cluster listener](cluster/#channel-recovery).
The receiving owner chooses its policy. Pure delivery, including raw
`Hub.relay` and `Hub.apply_changes`, retains the defaults.

For [Phoenix-style sender exclusion](README.md#choose-which-sender-to-skip),
set `Action.broadcast_sender` to `.Channel`. An authorized panel on the
same connection can receive the event. The default skips the whole socket
for `Action.broadcast_from`. Both broadcast lists use the usual cluster
scope unless `Action.broadcast_scope` is `.Local`.
A [server producer](publisher/#broadcast-on-behalf-of-a-channel) can
also skip one current member with `Publisher.broadcast_from`, including
when that member follows the public topic through a subscription.

An [outgoing policy](README.md#end-one-channel-from-a-broadcast)
can also end its own channel. A normal close sends `phx_close`, and
a recoverable error asks the client to rejoin. The callback is pure
and synchronous. Use a handler-aware publisher for either decision.
A [test or task sender](README.md#watch-public-application-broadcasts)
can use `Hub.publish_from_feed` to skip its own feed and still run
termination hooks. A pure owner must close the socket if asked to stop
a membership.
An adapter that matches every `channels.Outgoing` variant must now
handle both `.Close` and `.Rejoin`. Existing callbacks returning
`.Forward`, `.Replace` or `.Suppress` can keep those decisions.

[Connect](api.blood) carries the target, mount captures, transport, serializer,
origin, selected subprotocol, optional token and configured headers. Keep
credentials private. [Phoenix connect information][phoenix-info] can include
the accepted peer address. Blood's [Net.accept][blood-net] returns the
descriptor without that address. The built-in listener does not infer the
remote address from a client-supplied forwarding header.

[Phoenix transport controls][phoenix-controls] include incoming Ping
and Pong. Blood can [observe both](socket/#websocket-controls-and-idle-probes)
and close one connection. Pongs are automatic. An application needing
arbitrary control replies must supply its own transport.

[Channels per connection](README.md#per-connection-channel-limits) default
to 32 here and 100 in Phoenix. Set a shared ceiling on the hub. Applications
can lower it for a named socket or an authorized client. A join waiting
for a worker reserves a place before any private lookup starts.

## Choosing what runs on the owner

The [handler](api.blood) and [worker adapter](workers/) cover joins,
dispatch, replies, leave and termination. Use the bounded worker adapter
for slow admission and event callbacks. It can also [defer selected server
messages](workers/#defer-server-messages), including private notifications.
Private groups can [rotate the first admission](README.md#share-admission-opportunities-within-a-private-group)
under pressure. Compact workers [share JSON preparation](workers/#shared-input-encoding)
within a delivery pass.
As with [Phoenix](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L434-L461),
server info and cast callbacks have no client reply. An independent task
can also [request a private result](workers/#order-private-server-calls)
in the same bounded worker queue. Synchronous server calls, public
broadcast interception, guards and lifecycle hooks still share the
listener with unrelated connections. Keep them short. An application can
[close or fail one channel](README.md#close-or-recover-one-channel).
A runtime trap can still terminate the process. There is no independently
supervised process per channel or live equivalent of Phoenix's
[`code_change` callback][phoenix-channel].

An outgoing callback can [remember its own private assignments](README.md#remember-a-decision-for-the-next-broadcast)
on a direct channel or an authorized subscription. The change is local
to that join. The callback can forward, suppress or replace one packet.
It has no access to arbitrary socket state or application I/O. Existing
patterns that exhaustively match `Outgoing` need a case for `.Update`.

[Phoenix dispatches fetch work to tasks][phoenix-fetch]. Blood supports
[preloaded public fields](../presence/#adding-public-group-fields)
and [background profiles](PROFILES.md). The latter send membership
immediately, then publish a separate local diff after an independent
worker returns. By default any change on the same topic supersedes
outstanding work. Enable `ProfileLimits.follow_metadata` for lookups that
can survive local status edits. A lookup based only on public names
can [survive changes to local or remote devices](PROFILES.md#keep-a-lookup-while-names-stay-the-same)
with `ProfileLimits.follow_public_keys`. Frequent changes to the names
or loss of an owner can still leave a room without labels. A refresh can fire the
Phoenix client's `onJoin` callback again with matching references. The
[Presence inbox](PRESENCE_INBOX.md) provides change notifications
for the worker. Configure up to 32 exact
[watched topics](watch.blood) before accepting connections.
An overflow replaces that topic's delta history with a snapshot or an
invalidation. A consumer must handle both.

## Choosing what travels to another process

| Operation | Scope and recovery |
| --- | --- |
| Public broadcast | Choose the local owner, the cluster or a specific peer. Peer routes can narrow the allowed topics. A queue ticket confirms admission. For local or cluster posts, an [optional receipt](publisher/#waiting-for-one-local-dispatch) also counts local mailbox deliveries, refusals and filters. No acknowledgement confirms delivery on another node or at a client. Reconcile durable state separately after a gap. |
| Long-poll resumption | Local by default. A trusted listener may relay the request and wire response over a private link. An owner change requires a fresh connection. |
| Presence | Each owner publishes its own device references. On link loss, the other side removes those references. Reconnection rebuilds that owner's records in bounded pages. Intermediate states are visible. |
| Public group disconnect | Local by default. Cross-owner closure requires authenticated links and explicit opt-in. Revoke access independently to prevent a later authorized reconnect. |
| Direct push, private group, cast or server call | Targets a local membership. A rejoin creates a new target. These messages and private socket assignments stay local. |

Configure [peer addresses and routes](../pubsub/mesh/) explicitly in both
directions. Plain links are limited to `127.0.0.1`.
[Authenticated links](../pubsub/meshtls/) can use other loopback and
private IPv4 addresses. Peers do not discover each other, forward through
intermediate nodes or replay transient events missed during a partition.
The protocol orders events per connected origin. There is no global order
or durable consensus between owners.

[Stock-client checks](../../tests/chat/) exercise both socket transports.
[Cluster tests](../../tests/cluster/) exercise concurrent publishers,
selective delivery, peer loss, restarts and authentication. Linux tests use
multiple addresses on the same loopback interface. They do not establish
latency or reliability across physical hosts.

[phoenix-poll]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/transports/long_poll.ex#L220-L258
[phoenix-serializer]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket.ex#L706-L733
[phoenix-info]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/transport.ex#L461-L510
[phoenix-controls]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/socket/transport.ex#L197-L217
[phoenix-channel]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel.ex#L395-L477
[phoenix-fetch]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/presence.ex#L626-L648
[blood-net]: https://github.com/anomalyco/blood/blob/v0.0.25/std/sys/net.blood#L69
