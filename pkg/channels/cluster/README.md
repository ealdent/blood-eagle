# Channels across processes

This optional adapter runs the [socket listener](../socket/) and
[PubSub links](../../pubsub/mesh/) on one nonblocking poller. The ordinary
HTTP worker pool is independent of peer and channel traffic. Existing local
socket entry points do not load a mesh or acquire a cluster mutex.

**Use only on trusted development hosts.** Default peer links are
unauthenticated connections on `127.0.0.1`. [Authenticated TLS peer
links](../../pubsub/meshtls/) are opt-in and required for
[other private IPv4 addresses](../../pubsub/mesh/#static-peer-addresses).
The peer address does not change the client listener. For example,
`cluster.serve_using` still binds HTTP to `127.0.0.1`. A distinct local
peer address can reuse that port number. By default, every peer can see
all published events and presence metadata. The application must approve each public event and
presence field. A configured ID is a routing identity, never a credential.

## Start a node

Declare direct dependencies on `cluster`, `mesh`, `channels` and `socket`
as in the [example](../../../examples/cluster_chat/package.blood). Provide
a `channels.SocketHandler` to authorize channel operations, plus
`socket.Requests` for ordinary HTTP. Call `cluster.serve` once per process.

```blood
let topology = mesh.Config {
    node: 1, port: 4241, peers: [mesh.Peer { node: 2, port: 4242 }],
}
let stats = cluster.serve(4141, socket.Options {}, move topology)?
```

Configure the second process with ID 2, peer port 4242, HTTP port 4142 and
peer 1 at port 4241. This example uses separate ports on the same
address. Each communicating pair must list one another. The call
returns cumulative peer statistics on shutdown.
Local WebSocket connections and long-poll tokens belong to one process.
Route subsequent poll requests to that process by default, or explicitly
[trust another listener](#long-polling-across-listeners) to relay them.
Rejoin if the owner process dies.
See [cross-owner behavior](../COMPATIBILITY.md#choosing-what-travels-to-another-process)
for message scopes and recovery.

On graceful shutdown, the listener offers final Presence departures to
the peer adapter even if no local event observer is installed. It can
close a link before that peer reads its last packet. Surviving nodes
release any remaining devices for the departing owner on link loss.
The [peer checks](../../../tests/cluster/peers.py) cover overlapping
WebSocket and long-poll sessions with the same public key, and verify
that every reference disappears once on both plain and TLS links.

To own the listener or signal watcher yourself, open `Cluster.open`, defer
`cluster.close()`, call [`serve_on`](serve.blood) with the listener and
signal watcher. Each cluster has one owner.
The adapter swaps the peer table out of its cell for a turn and restores it
afterwards, so no lock spans network operations.

For revocable application sessions, provide `cluster.Attached(active)`
as the [socket attachment](../socket/attachment.blood) with your own
`channels.Guard` and `socket.Wire`. Here `active` is the open cluster.
Call `socket.serve_bounded_guarded_using_on` to check access on every
poll resumption, inbound message and attempt to send queued data. The
`cluster.serve` convenience function uses the public-session guard.

For authenticated peer links use `cluster.serve_using`,
`active.serve_using_on` or `cluster.AttachedUsing(active)`, with
`mesh.Config.security` set to `.Authenticated` and one
`meshtls.Encrypted(owner)` layer. Both endpoints of each link must select
the same mode. Client session authorization and peer transport protection
are independent.

An application using [deferred channel handlers](../workers/) instead calls
`pool.serve_using_on` with those same layers. The worker pool delivers
completed actions first. The cluster can publish the resulting broadcasts
to peers in that turn. Session revocation and task cancellation are local
application decisions. A worker cannot revoke a session on a different
node through this transport.

## Channel recovery

[Phoenix handles a failed broadcast in a PubSub worker](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/channel/server.ex#L94-L155)
by asking clients with that serializer to rejoin the affected channel.
The receiving owner chooses this policy independently of the sender.
The default filters a binary event for a JSON-only V1 reader and closes
the socket on a failed application codec. To request a channel rejoin,
set [the legacy option](../#legacy-json) or the
[application codec policy](../#recovering-a-failed-broadcast).

`cluster.serve`, `serve_using`, `serve_on` and `serve_using_on` use
`cluster.AttachedChannels(active)`, which has access to the local
`channels.SocketHandler`. Choose that layer for a custom listener, with
the appropriate `mesh.Protection` layer and the handler that owns the
memberships. A custom backend can call `Hub.apply_channel_changes`.
The lower-level `cluster.Attached`, `cluster.AttachedUsing` and pure hub
operations retain the defaults and require no channel lifecycle hooks.

During one [backend turn](../peer_recovery.blood), detach each failed
join from its room and external broadcast sources immediately. Save
a local ID and decision per departing membership, grouped by topic,
until the turn finishes. A new peer can receive its snapshot before
that turn's local departures. After processing all reports, the owner
runs termination callbacks, announces Presence leaves and queues one
`phx_error` per affected join. Other channels remain joined. The original
publication never travels back to the sender. A full mailbox or a failed
terminal encoding still requires a socket disconnect.

An [outgoing callback](../#end-one-channel-from-a-broadcast) on this
owner may request `.Close` or `.Rejoin` for an intercepted publication.
It can also do so on a subscription to another topic. The same order
applies to these departures. A normal close sends `phx_close`.
The peer cannot select another owner's private decision.

Rejoining requires authorization again and produces a new Presence
reference. Recover important missed events from application state.
The [native tests](../peer_recovery_tests.blood) cover overlapping peer
arrivals, filtered routes, two serializers, repeated failures and shared
delivery. The [browser test](../../../tests/cluster/browser.py) exercises
both stock client generations against separate nodes.

## Per-peer topics

On an authenticated topology, set `mesh.Config.routes` to a
[validated table](../../pubsub/#routing-between-authenticated-peers).
The cluster installs it automatically. Each declaration covers both
live delivery and snapshot recovery. A peer gets only authorized
topic state during reconnect. The receiver also checks its own table.
The [example](../../../examples/cluster_chat/) configures each process
independently. The [three-node test](../../../tests/cluster/routes.py)
covers mismatched tables, two client transports and a peer restart.

A restricted table excludes socket group disconnects by default.
Set `disconnects: true` for the relevant peer on both ends, in addition
to the explicit control support described below. A control-only link
uses `topics: []`. Keep durable revocation independent of these transient
control messages.

## What crosses a link

A local public broadcast goes to the local subscribers and then the permitted
peer processes. They deliver directly to their own subscribers without forwarding.
Sender exclusion applies only on the originating node. Public replication
excludes acknowledgements, private pushes, admission checks, connection
IDs, headers and identities. The optional private poll exchange carries
a resumed request and its client-visible reply separately. Text events
must carry JSON objects. Binary bodies stay binary.
An empty event name is reserved for a serialized presence diff.

Each owner exports only its local tracked devices. The hub scopes a device
reference to a node and process incarnation. On connection it sends a
sequence of snapshot frames per occupied topic, then ordered updates. On
loss it sends local subscribers departures only for that owner. Other devices under the
same public key remain visible. A reconnect exchanges new snapshots, so
state converges without replaying old broadcasts. A current client can see
leave and join diffs during a transient network interruption.

## Sizing and failure

Keep limits consistent across nodes. `channels.Replication` defaults to
16 remote owners, 4096 devices per owner, 1024 topics per owner and 1024
devices per owner per topic. The sender uses the lower of the channel and
transport publication byte limits for each snapshot frame. A single device
record including its public key and the topic must fit within that limit.

A reconnect used to send all state through the same 256-entry queue as
normal traffic. That made a 257th occupied topic sufficient to prevent
recovery. The adapter now groups at most 128 devices per frame and reduces
that group if its encoded body is too large. Even several devices sharing
one key can span frames. Links admitted together share one local snapshot.
Each link retains its own encoded bytes until the write completes.
Snapshot generation and encoding run on the socket owner's thread.
Large initial snapshots can delay unrelated events for that turn.

`mesh.Config.snapshot` admits up to 4,096 initial publications and 4 MiB
of logical data by default. Frame headers are extra. Each link then has a
separate budget of 256 normal publications and 1 MiB including headers.
Partial writes release their bytes and every completed message, so a busy
peer can drain and refill continuously. See [mesh limits](../../pubsub/mesh/#limits-and-recovery)
for retained buffer and protected record costs.
The hub uses a shared outbound budget for the current turn as well.
Size client mailboxes for the combined presence state. These are logical
limits, so allow additional memory for decoded metadata and buffer growth.

A full link resets just that peer. Overflow in the shared hub batch resets
all peers, since every peer missed an update. If an initial batch exceeds
the snapshot limit, reduce occupancy or raise that budget to restore the
link. A newly connecting reader can observe the owner's records in several
diffs. Clients converge after the final page and subsequent updates.

By default, a node sends public broadcasts to all peers. A receiving node
with no local subscribers validates the wire JSON without constructing
the corresponding object or outgoing packet. It always maintains remote
presence, including topics with no current readers. If a topic has
neither subscribers nor a presence observer, the hub moves the incoming
fields directly into that owner's replica. A later visitor still sees the
current snapshot. When an owner departs, only locally subscribed topics
require a departure message.

Ordinary transient events during a disconnect are lost. The adapter has
no durable delivery, total ordering across owners or multi-host discovery.
This protocol refreshes each owner's state from that owner on reconnect.
It does not reconcile concurrent writes to a single replicated device.

## Disconnection across owners

The [publisher adapter](../publisher/) can request closure of a public
socket group on every connected owner. This requires both authenticated
peer links and `channels.Replication { allow_disconnect: true }` passed to
`Cluster.open`. The built-in plain transport refuses this configuration.
Deploy compatible settings and inbox callbacks across the whole cluster.

A binary control has an empty event, the public group ID as topic, and
a single byte of value 1 as its body. Named application events never enter
this path. Each recipient verifies the owner lifetime and transport order,
queues only distinct IDs within its message and byte limits, then resolves
the groups through the local application's `channels.Inbox.socket_id`.
Any invalid or over-budget control closes the link. New snapshots restore
presence only. They do not replay previous broadcasts or disconnects.

A custom peer adapter must authenticate every participant before enabling
`hub.enable_disconnects()`, call it before accepting clients, then call
`hub.apply_disconnects()` after ordered input and before local output.
Use `hub.publish_disconnect(group)` for remote owners and
`hub.disconnect_socket(group)` for local ones. Public IDs are visible to
every participating peer. Use a separate authorization store for durable
revocation and a guard that refuses old or expired sessions.

## Long polling across listeners

**Enable this only between listeners trusted with the same private
client data.** A client can choose a routing prefix. Granting a peer this
access lets it receive a request target including query parameters, cookies,
Authorization, the Phoenix token, selected connection headers, POST bodies
and the wire replies. Use the same application, authority, mount paths,
authorization policies and response limits everywhere. Keep request targets,
credentials and payloads out of logs and traces. Prefer sticky routing if
the nodes have different privileges or the extra hop is too expensive.

A fresh GET always opens a session locally. By default its token carries
24 random bytes and another listener cannot resume it. To enable forwarding,
configure both directions on [authenticated TLS links](../../pubsub/meshtls/).
Node 1 can opt in to private requests from node 2 as follows.

```blood
let topology = mesh.Config {
    node: 1, port: 4241, security: .Authenticated,
    peers: [mesh.Peer { node: 2, port: 4242, poll_frames: true }],
}
let options = socket.Options { poll_relay: .Some(socket.PollRelay {}) }
```

Run with `cluster.serve_using` and the same protected transport as above.
See the [runnable two-owner example](../../../examples/cluster_chat/#sharing-a-long-poll-endpoint).
The ordinary topic allowlist and group-disconnect permission confer no
right to forward a poll. List only direct trusted peers. The mesh verifies
both offers after authentication and before sharing the first request.
An unmatched offer keeps only public replication on that link. Upgrade
both peers before configuring offers. Enabling
`poll_relay` with no usable attachment or a frame limit larger than
the configured mesh accepts fails startup.

With this option, a decimal node ID and period precede the unchanged
random token. This label is a routing hint. For a nonlocal token the
listener checks the request, then sends a single normalized GET or POST to
the named peer. The owner verifies the exact token, mount, audience, version
and any configured [guard](../socket/guard.blood) before serving it through
the same [poll API](../socket/poll_stream.blood). Only the owner has the
session, channel membership and queued messages. On a reply the front
listener writes its own HTTP headers. Neither a public topic nor a second
hop is involved. The owner rechecks authorization before draining a held
GET. Revocation cannot retract bytes already handed to the exchange or
the client.

| Independent admission limits | Default |
| --- | --- |
| Front listener awaiting responses | 64 GETs and 64 POSTs, with up to 16 of each per peer |
| Owner holding remote GETs | 64 total, 16 per peer |
| Owner holding [staged POSTs](../socket/#sharing-a-listener-during-a-large-post) | Off by default. When enabled, up to 64 total and 16 per peer, also subject to the owner's dispatch limits |
| Listener transfer queues, per direction | 64 frames or 512 KiB, at most 64 KiB per frame |
| Completed responses awaiting their client | 512 KiB total |
| Mesh poll queue per peer and direction | 64 frames or 256 KiB including mesh framing |
| Deadline on the front listener | 3 seconds for POST, `poll_ms` plus 3 seconds for GET |

Tune [`socket.PollRelay`](../socket/poll_exchange.blood) separately from
[`mesh.Config.poll_queue`](../../pubsub/mesh/config.blood). Include the
request target, forwarded headers, HTTP framing and the private envelope
in the frame budget. The response bound includes canonical HTTP headers.
Queue bytes count data, excluding container overhead, socket buffers and TLS.
Ordinary messages and polls have separate limits but share an ordered TLS
stream. Congestion can delay both. A POST has separate admission from
waiting GETs so it can wake a saturated set of readers.

An oversized request fails before dispatch. An oversized first queued
message closes its session just as on a locally capped response. A full
queue, broken link or missed deadline can produce logical 500, HTTP 503
or a transport error. A missing session on a reachable owner returns logical
410 and an empty token. The front listener never opens a replacement or
retries a submitted POST. It cancels abandoned GETs and staged POSTs on a best-effort basis.
Only replies matching that request and that connection epoch are accepted.
A lost reply can follow an applied POST or a consumed page. Reconcile
application state on rejoin and use application-level idempotency where
duplicates matter. Restarting the owner requires a fresh connection.
