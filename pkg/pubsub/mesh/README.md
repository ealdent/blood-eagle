# PubSub transport

`mesh` exchanges bounded [PubSub publications](../) over TCP between
Blood processes on trusted development hosts. It requires no broker or HTTP
server. To use it with Phoenix clients, see the
[channel adapter](../../channels/cluster/) and [example](../../../examples/cluster_chat/).

**Use only with trusted hosts and disposable data.** The listener binds
`127.0.0.1` by default. The `.TrustedLoopback` mode is unencrypted and has
no authentication. Any local program can claim an absent configured
peer's ID. For authenticated and encrypted links, use the optional
[meshtls layer](../meshtls/) and `.Authenticated` mode. Keep secrets out
of publications. By default, each configured peer sees every exported
topic and body, even when it has no local subscribers.

## Static peer addresses

Set `Config.ip` for this process's listening address and `Peer.ip`
for each neighbor's dial address. Both are `std.sys.Ipv4Addr` values
and default to `std.sys.Ipv4Addr.LOCALHOST`. Each node needs a unique ID and each
listener needs a unique address and port pair. The lower ID dials,
using the source address selected by the operating system. A configured
address is a destination, never an identity check.

```blood
let config = mesh.Config {
    node: 1, ip: std.sys.Ipv4Addr.parse("127.0.0.2")?, port: 4242,
    peers: [mesh.Peer { node: 2, ip: std.sys.Ipv4Addr.parse("127.0.0.3")?, port: 4242 }],
    security: .Authenticated,
}
config.validate()?
```

Only a protected mesh can set an address other than `127.0.0.1`.
An unprotected configuration with a private or alternate loopback
address fails validation with `.Security`. The allowed IPv4 blocks
are loopback (`127.0.0.0/8`) and the three [RFC 1918](https://www.rfc-editor.org/rfc/rfc1918)
private ranges (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`).
This check applies to every entry on both ends. Other addresses,
including `0.0.0.0`, fail with `.Address`. There is no DNS lookup,
automatic interface selection for listeners or fallback to cleartext.

Use [meshtls](../meshtls/) with a separate certificate identity per
node. Choose an assigned, routable interface and limit network access
to the required neighbors. Even a private address can receive traffic
from other systems. The deadline and pending-link cap bound admitted
handshakes, while TLS CPU time still runs on the owner. This pre-alpha
adapter is intended for isolated development networks. The
[three-node test](../../../tests/cluster/routes.py) uses distinct
loopback addresses on Linux and exercises a restart on the same port.
It does not test a physical network.

## Restrict a link to selected topics

Assign a [`pubsub.PeerRoutes` table](../#routing-between-authenticated-peers)
to `mesh.Config.routes`. A restricted configuration requires
`.Authenticated` and one declaration for each configured peer. Missing
or unexpected IDs fail startup. Change the table by restarting the owner.

The sender checks its rules before encoding or spending a sequence
number, snapshot allowance or live queue space. Every admitted frame
still gets the next consecutive sequence number on that link. The receiver
checks the sequence first, then applies its own local table. It ignores
excluded frames without raising false sequence gaps. If the configurations
differ, only topics allowed by both sides reach the application. The
sender's rules determine which bytes actually cross the connection.

`stats().excluded_out` counts attempted transmissions filtered on this
transport, including skipped snapshot entries. `excluded_in` counts
incoming data frames skipped after ordering checks. Traffic suppressed
earlier by the hub appears in neither count. `Stats` now contains ten
counters and uses an explicit `clone()` when a second owned value is
needed.

These are fixed link permissions. They do not track current subscribers.
A permitted topic reaches the peer even if it has no local listeners.

## Owner loop

Give each process a nonzero node ID and a listening endpoint. List all
other IDs and endpoints in `mesh.Config.peers`. The lower ID dials each pair.
Instances have a random nonzero 64-bit incarnation used for ownership and
restart detection. The incarnation provides no proof of identity.

1. Call `mesh.Mesh.open(move config)?`. Defer `network.close()` to release
   the listener and accepted and outgoing streams on every exit path.
2. Register once with `network.register(mut poll)?`. Reserve poll tokens
   from 2⁶² inclusive to 2⁶³ exclusive. Deregister before closing the poller.
3. Start with zero poll timeout. After each wait, including timeouts, pass
   the returned events and current monotonic milliseconds to
   `network.turn(mut poll, events, now_ms)`.
4. Process notices **in order**. On `Up(origin)` send the local snapshot
   with `send_snapshot(origin, batch)`. Apply each `Message` only to local
   subscribers. Remove that owner's state on `Down(origin)`. Call
   `reject(origin)` if application validation or snapshot admission fails.
5. Use `broadcast(publication)` for local changes. It returns the number
   of peers that accepted the publication into their queues. Compute the
   next poll timeout using `network.wait_ns(now_ms)` after queuing. The
   application must wake the poller if another source of work becomes ready.

A full mesh requires one link per pair. Each local broadcast costs one
encoding and queued copy per permitted connected peer. Receivers never forward
messages. Partial topologies deliver to direct neighbors only.

## Limits and recovery

On each new link, `send_snapshot` can enqueue one initial batch before
ordinary publications. It shares sequence numbers and FIFO ordering with
the later data. `network.snapshot_limits()` returns the configured budget
for this batch. The default is 4,096 publications and 4 MiB of logical
data, plus a 34-byte header per publication. Configured maxima are 65,536
publications and 8 MiB. An oversized batch fails and closes that link.
This one-time allowance cannot be reused while the link remains active.
The adapter releases the snapshot buffer as soon as its last byte leaves
the queue. A partial publication following that snapshot stays in order.

The default live per-link transmit budget is 256 publications and 1 MiB
including headers. A write frees its bytes immediately and frees each
publication slot when its last byte leaves the queue. On a protected link
that happens as the adapter seals a record. The bounded ciphertext output
and kernel buffers are separate. A still-partial frame occupies one slot.

Previously a stream sending 16 KiB each turn could reset the link despite
only 42 bytes of backlog, because a nonempty queue kept charging written
messages. The [partial-write tests](send_tests.blood) reproduce this
pattern. The queue now tracks the first unfinished frame using lengths
from its own encoding. A full write skips that bookkeeping. On refill it
compacts only when the bytes already written cover the cost of copying the
tail. The live buffer can hold up to twice the byte limit including its
written prefix, plus allocator growth. A reconnect snapshot has its own
allowance.

Each incoming publication can use up to 256 KiB excluding its header. The
owner allows eight pending handshakes and up to 32 configured peers.
Each turn accepts at most 16 streams and performs one read of up to 64 KiB,
decodes at most 64 frames and attempts one write per link.
The receiver finishes decoding complete buffered frames before checking
for another read or EOF. Otherwise a peer closing after an 80-message
burst could lose everything after the first 64 frames. A partial final
frame is discarded on connection loss.

The defaults give each handshake two seconds and retry a failed outbound
connection after 250 ms. Idle links send a heartbeat every second. A link
with no accepted frame in five seconds, or a stalled write for five seconds,
expires. A full queue, invalid frame or missing sequence closes just that
link. A replacement starts with a fresh handshake. Applications can use
`reset()` for a gap in their shared outbound batch.

For longer outages set `config.backoff = .Some(mesh.Backoff {})`. The
first retry still waits `retry_ms`. Repeated failures double that peer's
window up to `maximum_ms` (default 10 seconds). A stable offset from the
owner's random incarnation and peer ID spreads retries across the last
`spread_percent` of each window (default 25 percent). Delays stay between
the base and cap. Set spread to zero for exact doubling. Caps must be at
least the base and at most ten minutes, spread at most 50 percent.

Only a verified peer hello resets the window. Connecting TCP without
completing TLS, peer admission or the hello still counts as a failure.
One failed link consumes no extra scheduler or worker. `wait_ns` includes
the next eligible retry. Longer delays reduce work during an outage at
the cost of later Presence recovery. The loopback and TLS
[restart check](../../../tests/cluster/backoff.py) verifies delivery and
snapshot recovery with repeated failed handshakes.

Delivery is best effort. A successful enqueue does not confirm receipt.
The transport provides no persistent replay, global ordering or quorum.
Duplicate suppression lasts one connection. An application that needs
persistent state must supply a fresh snapshot on every connection.
`stats()` reports cumulative connection, rejection, overflow, ordering,
receive and queue counts. A queued count includes messages lost on close.

## After a traffic burst

The mesh still decodes at most 64 frames per link in one turn. If the
read contains more, the owner remembers the first unread byte and asks
the poller for an immediate turn. The link finishes that batch before
reading the descriptor, processing another protected record or accepting
a close. Only a partial frame needs to move to the front before a new
read. Sequence checks apply across turns, including duplicates and
private frames.

This matters when many small publications arrive together. A 64,512-byte
read can carry 1,536 frames of 42 bytes each. Moving the unread tail
after every 64 frames copied 741,888 bytes over 24 turns. An offset
removes those copies. With another 41 bytes of an incomplete frame
in that read, the owner now moves just those 41 bytes. Decoding still
copies data into owned publications.

Blood's [byte buffers](https://github.com/anomalyco/blood/blob/v0.0.25/std/bytes.blood#L79-L94)
keep their capacity when emptied. A quiet peer could retain a large
allocation in each direction until disconnect. The mesh now treats
each direction independently.

* Live buffers up to 128 KiB stay available for reuse. This fits two
  maximum socket reads.
* Larger allocations stay available during a burst. A standalone
  heartbeat sent or accepted on that direction releases an empty
  oversized buffer. A replay cannot serve as that heartbeat.
* Eight small drains also release it. Each drains more than a header and
  at most 16 KiB, the size of a protected application record. A larger
  transfer resets the count. Only fully drained buffers qualify for
  reclamation. A continuously busy queue can retain its allocation.
  The one-time outbound snapshot still has its own lifetime.

A new burst after reclamation needs fresh allocations. The thresholds
allow common reads and back-to-back large frames to reuse capacity.
The policy covers plaintext queues, excluding the protection layer's
record buffers, pending poll messages, decoded publications and kernel
socket memory. Releasing a buffer gives memory back to the allocator.
The process can keep those pages. A later read can allocate another
ordinary buffer even when the only traffic is heartbeats.

Run `blood test pkg/pubsub/mesh` for the [buffer and ordering checks](buffers_tests.blood).
Run `node tests/cluster/mesh_buffers.mjs` for a separate
[copy and capacity model](../../../tests/cluster/mesh_buffers.mjs) with
no package installation. It verifies 1,024 generated read patterns.
In its 16-link example, a 192 KiB frame in each direction grows the
32 buffers to 8 MiB combined. Seven small drains between bursts keep
those blocks available. An eighth small drain or a standalone heartbeat drops
their retained capacity to zero before the next burst. These figures
describe modeled buffer capacity. Throughput and resident memory depend
on the workload and allocator.

## Frame format

Version 1 uses big-endian integers. Each frame starts with the following
34 bytes, then the UTF-8 topic, UTF-8 event and remaining body bytes.

| Bytes | Meaning |
| --- | --- |
| 0–3 | Total frame size including this header |
| 4 | Protocol version |
| 5 | Kind, 1 hello, 2 text, 3 binary, 4 heartbeat |
| 6–7 | Topic length in bytes |
| 8–9 | Event length in bytes |
| 10–17 | Sender node ID |
| 18–25 | Sender incarnation |
| 26–33 | Sequence number |

Each direction starts with an empty hello, sequence zero. All other frames,
including heartbeats, advance by one. An older or equal sequence is ignored.
A gap or origin change ends the connection. Hello and heartbeat frames
have empty bodies, topics and events. Publication bodies are opaque at
this layer. The receiving adapter decides whether the contents are valid.

## Private long-poll frames

A `Peer` must opt into `poll_frames` on each side. Only authenticated
links can enable this option. Use it exclusively between Blood Eagle
owners authorized to receive the same private session material. A public
topic route never grants access. After authentication each side advertises
its grant in the private version of the hello. A one-sided offer leaves
the public link usable between these versions without sending any private
payload. Upgrade both ends before enabling offers. Earlier peers reject
the new hello kind. Only reciprocal grants create an independent FIFO for
opaque poll frames. These bytes never enter PubSub publications, change
reports or Presence snapshots.

Use `poll_link(node)` to obtain the current connection epoch. Bind all
sends, receives and outstanding calls to this exact epoch. Every reconnect
uses a fresh epoch. One private frame can contain at most `poll_bytes()`
bytes. The default `poll_queue` in each direction permits up to 64 frames
and 256 KiB including wire headers. A full private send queue refuses
the frame and leaves the public link open. A full private receive queue
discards the incoming frame, counts an overflow and continues processing
other traffic. Callers must handle deadlines and dropped replies.

Private and public frames share one ordered TLS stream. Their queue budgets
are independent, but network congestion on that stream delays both. At
least one empty send or receive queue is common, so only an opted-in
authenticated link allocates private queue state. The mixed queue test
in [poll_tests.blood](poll_tests.blood) checks that a partial private
frame still leaves the full public budget available after compaction.
