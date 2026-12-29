# presence

Track devices under public keys and generate the JSON shapes consumed by [Phoenix Presence](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/presence.ex). The tracker owns local state. It returns data to the caller for delivery on the transport of their choice.

```blood
let tracker = presence.Tracker.new(presence.Limits {})
let meta: Map<str, std.json.Value> = Map.new()
meta.insert("status", .Str { value: "reading" })
let diff = tracker.track("books:42", 7, "reader", move meta)?
let state_json = std.json.encode(tracker.list("books:42"))
let diff_json = std.json.encode(diff)
```

Use one ID per device. A topic and ID identify one tracking slot. A public key can group several devices in its `metas` array. Keep credentials and personal details out of keys and metadata.

* Send `list(topic)` as `presence_state` after joining. `get_by_key` reads a single group.
* Send each successful `track`, `update` or `untrack` change as `presence_diff` to peers. An update removes the old reference and adds a new one. Look for the previous reference in `phx_ref_prev`.
* Call `disconnect(id)` on transport loss. It returns one diff per topic. Repeating a disconnect or untrack is harmless.
* If all consumers are shutting down and no leave diff is needed, use `tracker.forget(topic, id)`. It returns true once per removed record, releases the same membership and frees the metadata without constructing a diff.
* Limits bound the number of devices and topics through [pubsub](../pubsub), plus each public key and each JSON-encoded metadata object before system fields. The tracker rejects caller-supplied `phx_ref` and `phx_ref_prev`. A rejection leaves both the tracker and reference counter unchanged.

References are unique in one tracker lifetime. On restart, clients should reconnect and replace their local snapshot. `blood test pkg/presence` exercises state transitions and exact JSON. `blood bench -k presence_state --json` measures grouping and encoding a room.

## Reading one key

`tracker.get_by_key(topic, key)` returns just the matching devices in their
current room order. To include another owner, call
`peer.append_key(topic, key, mut group)`. The channel hub combines these
operations in `presence_by_key`. For JSON, `write_state` with `.Some(key)`
applies the same selection before budgeting or loading profile fields.

On reaching 64 devices a room stores a one-byte tag for each public key in
device order. Targeted reads search this compact buffer and compare every
candidate with the full key. Different keys sharing a tag stay separate.
A scan is still linear in the number of devices, and a single key covering
the whole room still needs every record. Full-state reads skip the filter.

The tag buffer grows with the room. A device table with at least 512
hash slots shrinks when a departure leaves 32 or fewer devices. The
owner moves at most 32 records in order, reserves space for 64 and
drops the tag buffer until the room reaches 64 again. Smaller tables
reuse their storage. An empty room releases its table and tags.

This applies to local tracking and to each replica independently. A
replica validates the full diff, checks the size after both departures
and arrivals, then applies it. This avoids shrinking and growing the
same table during a replacement. The [quiet room profile](../../examples/cluster_chat/#measuring-quiet-rooms)
measures memory retained across rooms and time spent at the transition.

When a new device has no application fields, its only metadata is
`phx_ref`. The tracker and each replica keep that reference inline.
State and snapshot writers encode the field directly with the same
escaping and byte limits.
Calls that return metadata still return ordinary owned maps. The tracker
keeps no second copy of the reference. A replica also uses the reference
as the map key for ordered updates.

A local update with no application fields keeps both `phx_ref` and
`phx_ref_prev` inline. The tracker preserves their order in every snapshot
and public diff. Application fields still need a full metadata map. A
replica also keeps the exact incoming map whenever it contains anything
in addition to `phx_ref`, including a previous reference.

Releasing a local device with only protocol fields now builds one small
map for the public leave diff. Use `forget` when no one needs that diff.

In a [matched comparison](../../bench/results/579e876/) with 128 rooms
peaking at 1,024 devices each, storing bare references inline reduced
resident memory growth from 8.28 to 5.22 MiB. With a status field
on every device, heap bytes allocated over the run rose by 0.72%.

## Editing the current record

Use `update_with` to change selected fields on the owner. The callback
receives a private copy of the latest application metadata on the selected
device. Other devices sharing the same public key are unaffected.

```blood
let changed = tracker.update_with("books:42", 7, { mut fields =>
    fields.insert("page", .Str { value: "intro" })
    let _ = fields.remove("idle_since")
})?
```

Supply a final `.Some(previous_ref)` to require an exact `phx_ref` match.
A moved reference fails with `.StaleReference`. A missing local device
fails with `.Untracked`. Both skip the callback. The same optional check
is available on `metadata(topic, device, expected_ref)`, which returns an
owned copy without either protocol field. A reference is public and
grants no authorization.

Keep callbacks short. They run synchronously before validating the final
record and publishing one replacement diff. Invalid fields or too much
data leave the original reference and metadata intact. For server tasks
send a [field patch](../channels/publisher/#tracking-an-application-task)
to the listener instead of moving a callback across a worker boundary.
Run `blood bench -k _device --json` to compare transformation and replacement
of the same two fields.

Updates and removals transfer the old fields into the leave. The
[local fixtures](../../bench/layers/presence_patch.blood) measured 22
allocations for either update and 29 for a track followed by an untrack
on Blood 0.0.25. Copying those fields previously needed 27 and 44.
Moving the fields reduced the second figure to 39. [Compact membership
storage](../pubsub/#memory-for-a-single-membership) removed ten more.

## Multiple owners

Call `tracker.set_origin(node, incarnation)` before tracking the first device to prefix each reference with two nonzero integers. Use stable node IDs and a new incarnation after a restart. A tracker without an origin keeps its original short references.

For each connected owner, create a separate `Replica.new(node, incarnation)`. Feed it complete changes in order with `apply(topic, diff)?`, including initial joins from that owner's snapshot. The transport must remove duplicate sequence numbers and reset on gaps. Each change is checked against the owner, current references and record limits before mutation. Defaults allow 4096 device records across 1024 topics, up to 1024 per topic, and 2048 bytes of application metadata per record.

Use `replica.apply_owned(topic, move diff)?` when the receiver can consume
the change. Both entry points validate the entire delta before removing
or adding any records. `apply` lets an observer or subscriber reuse the
original diff. `apply_owned` moves the decoded device fields into the
replica. A leave matches the stored key and reference without retaining
or copying the sender's metadata.

Start a local view with `tracker.list(topic)` and append each replica's records via `replica.append(topic, mut view)`. The same public key may have local and remote devices. When the owner disappears, consume that replica with `departures()` and send the resulting leaves to the local subscribers. Establish a fresh replica on reconnect. This model assigns a device to exactly one live owner and fully refreshes that owner's state after a partition.

### Paging a reconnect

`tracker.snapshot(topic, max_bytes, mut sink, emit)` visits the devices in
one stable local view. It passes serialized join diffs to the callback,
using at most 128 devices per part. Each part is filled in order, and a
device that does not fit is retried in a fresh part.
Multiple parts may contain distinct devices for the same key. Preserve
their order, then send later changes on the same ordered link. A false
result means a single device did not fit or the sink rejected a part.
Discard the entire batch in that case. The [channel adapter](../channels/replication.blood)
uses a bounded outbox for this purpose.

After removing a disconnected replica, use `replica.topics()` and
`replica.append(topic, mut diff.leaves)` to build departures selectively
for each locally observed topic. The existing `departures()` convenience
method still collects every affected topic. For an encoded leave diff,
`replica.departure_json(topic, max_bytes)` enforces the limit before
returning a complete object. If the result is absent, the owner must
resynchronize the affected clients to avoid stale records.

## Bounded JSON for a client snapshot

`StateWriter.new(max_bytes)` accepts local and remote contributions to
one complete Phoenix `presence_state` object. Call
`tracker.write_state(topic, mut writer)`, then
`replica.write_state(topic, mut writer)` on each attached owner.
`writer.finish()` consumes the builder and returns an optional serialized
JSON string. Every contribution must fit, including escaped key names,
group wrappers and separators. Overflow invalidates the entire snapshot.
The writer never exposes a partial object that would falsely remove
missing devices from a client's state.

The budget controls encoded bytes. Ordinary metadata uses a 256-byte
scratch area. Larger records are measured before reserving space. The
writer places each key and its first run of devices in one shared buffer.
When each key appears in a single run, a plain snapshot can use that
buffer as the response. Interleaved records need a separate tail per
revisited key. Those snapshots and enriched responses assemble a final
contiguous string. The index, buffer capacity and any tails count as
extra heap use. Continue using `tracker.list` for application-side map access.

## Adding public group fields

A server can add application fields beside each group's `metas` array.
[The sample directory](../../examples/cluster_chat/directory.blood)
looks up a display name and a public branch label in one batch.

```blood
let source = presence.Fetch { load: public_profiles, profile_bytes: 512 }
let writer = presence.StateWriter.new(65536)
if tracker.write_state(topic, mut writer) {
    let text = writer.finish_with(topic, source)
}
```

Supply a pure function matching
`fn(str, [str], Map<str, std.json.Value>) -> Map<str, presence.Profile>`.
It receives the topic, distinct public keys and the configured context.
The callback returns a profile with a `fields` map for each known key.
Preload any external data outside the channel owner. The lookup runs
synchronously, so keep it bounded by the requested keys. An empty group
set skips the callback.

Pass `.Some(key)` as the final argument to `write_state` on each owner
to select that key. Other devices consume no output budget. A missing
key yields `{}` and never reaches the application lookup.

The state writer keeps each device and reference unchanged. It ignores
unknown keys and omits an individual profile that includes `metas` or
exceeds `profile_bytes` (2048 by default). The size check covers the
entire JSON object of additional fields. A zero limit disables lookup.
The full client budget includes escaped field names, values and separators.
If the combined result does not fit, no partial snapshot is returned.

`diff.encode_with(topic, source, max_bytes)` invokes the lookup separately
for each nonempty side. `replica.departure_json(topic, limit, .Some(source))`
also supports enrichment. Profile fields belong to client representations.
The tracker, replica and reconnect snapshots contain device metadata only.
The [channel hub](../channels/) keeps configured application context
and derived fields local to the node that serves each client.

For asynchronous lookups use the channel owner's
[background profiles](../channels/PROFILES.md). A custom owner can
build a local `Fetch.prepared(profile_bytes)` and call
`source.replace(topic, move profiles)` after loading an entire topic.
An empty replacement removes the table. `source.table(topic)` borrows it,
and `source.take(topic)` removes it and transfers ownership. Ordinary
function-backed sources reject `replace`. Prepared reads skip the callback
and apply the same field checks. A custom owner controls the number of
tables, allowed keys and size before storing them. `profile.bytes(limit)`
returns the serialized field bytes or `.None` for invalid and oversized
profiles.

For a prepared table, `source.profile_diff(topic, groups, next, maximum)`
previews a replacement using the group's existing device references.
It borrows the raw groups and the new profile map, skips unchanged rows
and returns a complete local diff or `.None` when nothing changed. The
operation fails with `.Capacity` if the diff would exceed the byte limit
and `.Shape` on a function-backed source. Install the replacement only
after a successful preview.

For a backend using `replica.departures()`, the consumed replica
transfers its full maps into the resulting leaves. A device with only a
reference builds its public map at this point. The
`blood bench bench/layers -k presence_release_owner --json` fixture
installs a borrowed snapshot of 64 devices and takes all departures.
On Blood 0.0.25 this took 372 allocations and 67,648 bytes with two
application fields per device. The original transfer of ownership,
measured before the compact filter and inline references, reduced the
cost from 691 allocations and 96,776 bytes to 371 allocations and
68,616 bytes. The built-in hub uses `departure_json` for individual
subscribed topics.

## Checking single-key reads and mutations

The [large-room fixtures](../../bench/layers/presence_projection.blood)
look up one public key on four owners with 1,024 devices each. Compare
them with the same request at 16 devices per owner. Both return four
matching devices. The [local fixtures](../../examples/cluster_chat/bench_presence.blood)
fill a room with 4,096 distinct subjects, then exercise single-device
reads, metadata replacement and a leave followed by a join. The wide
case uses 255-byte keys sharing a 250-byte prefix.

```sh
blood bench bench/layers -k presence_large_one_key --json > build/projected.json
python3 tests/cluster/presence_allocations.py --projection build/projected.json
blood bench examples/cluster_chat -k subject_ --json > build/subjects.json
python3 tests/cluster/presence_allocations.py --subjects build/subjects.json
```

The [departure comparison](../../bench/results/579e876/) used a build
that stored one reference inline. Its first update to a device without
application fields built the old map for the leave, the new map for
storage and another copy for the join. This took 27 allocations with
short keys and 29 with wide keys, over the
[limits of 25 and 27](../../tests/cluster/presence_allocations.py).
Keeping the new pair of references inline removed one map, leaving
22 allocations and 3,616 bytes for short keys or 24 allocations and
4,144 bytes for wide keys. [Native tests](device_fields_tests.blood)
cover the first edit and further replacements on the same device.

The first filter prototype took the low byte of the standard string
hash. That left many short subjects with identical tags when only
their last digits changed. Mixing the hash before taking one byte
spread those subjects across the filter. [Tests](room_tests.blood)
check the two key distributions, deliberately force collisions,
compare results with full-state grouping after removals and edits,
and bound the tag buffers for both a tracker and a replica. At 4,096
devices the native test requires at most 8 KiB of tag capacity per owner.
This excludes the vector header and allocator overhead. A separate
reference handle per device previously took 96 KiB for 4,096 live
devices on the same 64-bit target.

The following comparison isolates the filter change before [compact
membership storage](../pubsub/#memory-for-a-single-membership) further
reduced the cost of joining and leaving.

On Blood 0.0.25, replacing a per-device reference handle with a tag
buffer reduced cumulative allocation by 190,664 bytes per full local
room in both cases. Growing the filter cost seven allocations per
4,096-device fill. Exact-key reads, replacements and rejoins used the
same allocation counts and bytes before and after. The per-operation
numbers exclude setup except in the fill cases. They include temporary
diffs and data structure growth, so they do not measure retained memory.

| Operation | Six-byte keys, allocations | Bytes | 255-byte keys, allocations | Bytes |
| --- | ---: | ---: | ---: | ---: |
| Fill the room | 86,123 | 17,457,608 | 94,315 | 19,620,296 |
| Read one key | 6 | 752 | 6 | 752 |
| Update metadata | 22 | 4,592 | 24 | 5,120 |
| Leave then rejoin | 27 | 5,048 | 29 | 5,576 |

## Checking snapshot costs

Run these commands at the workspace root with the pinned Blood compiler.

```sh
blood bench bench/layers -k presence_writer_ --json > build/presence.json
python3 tests/cluster/presence_allocations.py build/presence.json
```

The [fixtures](../../bench/layers/presence_writer.blood) include 512
distinct keys, interleaved and adjacent devices, large metadata and
one large first record followed by 63 small ones. Each fixture compares
the serialized length with the tracker map's JSON. Native tests compare
bytes, including escaped keys, enrichment and pagination. The check
bounds allocations and bytes per snapshot independently of wall time.

## Checking replica costs

The [peer fixtures](../../bench/layers/presence_replica.blood) apply one
join and one leave on an otherwise empty room with no local readers. They
include incoming buffers, JSON decoding, validation and replica mutation.
They exclude snapshot construction, network I/O and local fanout.

```sh
blood bench bench/layers -k presence_replica_ --json > build/replica.json
python3 tests/cluster/presence_allocations.py --replica build/replica.json
```

Blood 0.0.25 reported the following per cycle before and after moving
accepted metadata into the replica. The script allows some headroom for
different builds and checks for a nonzero checksum. The table records
the original ownership change, before the compact key filter. Adding that
filter and removing duplicate reference handles later reduced the bytes
for each 64-device case by another 1,488 at the cost of one allocation.

| Devices | Allocations before | Allocations after | Bytes before | Bytes after |
| --- | ---: | ---: | ---: | ---: |
| One | 51 | 29 | 12,560 | 9,424 |
| 64 under one key | 1,357 | 697 | 324,992 | 232,536 |
| 64 distinct keys | 1,495 | 835 | 381,200 | 288,744 |
| 64 keys with a 900-byte field each | 1,751 | 963 | 774,808 | 536,944 |
