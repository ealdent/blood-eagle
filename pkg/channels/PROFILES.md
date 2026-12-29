# Load public Presence profiles outside the listener

A [preloaded lookup](../presence/#adding-public-group-fields) can return
public fields in the first snapshot. If a lookup needs I/O, opt into
background profiles. The listener sends membership immediately. A worker
loads fields for the current public keys and returns them to the listener.
Existing clients get an additional `presence_diff` only for changed groups.
New clients see the most recent completed profiles in their first state.

A key may be visible for its whole lifetime without a profile. Use the
channel join to authorize access and choose a public key. Keep credentials
and private fields out of keys, profiles and device metadata.

[Measure socket and HTTP response times](../../bench/results/d3b2bba/) while a lookup waits.

## Wire a worker

Choose up to 32 exact topics. The [example](../../examples/publisher_chat/profiles.blood)
uses one worker and one topic. The worker consumes the [Presence inbox](PRESENCE_INBOX.md)
and makes requests to the same owner's [publisher](publisher/). No worker,
directory or extra diff is enabled by default.

```blood
let config = channels.PresenceWatch {
    topics: ["room:books"],
    profiles: .Some(channels.ProfileLimits {}),
}
let box = channels.PresenceInbox.new(config)?
defer box.release()
```

Provide `socket.ObservePresence(config)` and `channels.EnqueuePresence(box)`
around the publisher's listener. Start the independent reader after
opening the process signal watcher. On shutdown close the inbox and join
the reader before releasing the publisher or the inbox.

1. Receive a committed change or a replacement from the inbox. Coalesce
   bursts by topic, since each lookup uses the complete set of keys. A
   missing replacement invalidates the prior state. Wait for a complete
   replacement or request a fresh ticket.
2. Call `p.profile_ticket(topic, timeout_ms)` from the worker. A
   `.Ready(work)` reply exposes only `work.topic()` and `work.keys()`.
   Give the actual directory operation a separate deadline. Drop the
   work if that operation fails.
3. Return a complete `Map<str, presence.Profile>` with
   `p.apply_profiles(move work, move rows)`. Omitted keys lose earlier
   fields. Unknown keys, empty profiles and reserved `metas` fields
   invalidate the entire replacement. A result for a different publisher
   is rejected.
4. A queued update still needs a current ticket when the listener handles
   it. By default any committed change or a new ticket for the same topic
   supersedes the work. Rejected, stale and oversized lookups leave the
   previous valid fields in place for remaining keys. Use a fresh ticket
   for a retry.

A ticket covers the complete topic. Continuous membership or metadata
changes can supersede every slow lookup. Use preloaded fields if a value
must be available on every event. The cache is keyed by public name.
A departure and return under the same name within one observer drain
can reuse its previously committed fields.

Both publisher operations use the ordinary bounded queue. The request
waits up to 1,000 ms by default and shares the
[call admission and cancellation rules](publisher/). The update returns
admission only. Publisher counters record stale work and failed commits.
A slow reader can still exhaust its own socket mailbox and be disconnected
under the ordinary channel policy.

## Keep a lookup through local status edits

For profiles derived only from public keys, set
`channels.ProfileLimits { follow_metadata: true }`. Suppose a reader
joins, a worker looks up the reader's display name, and the reader marks
their device as busy while that lookup runs. The default discards the
result. With this option the name can appear alongside the **new** status
and device reference even if the status changes several times.

The listener recognizes a local metadata replacement by the link between
the old `phx_ref` and the new `phx_ref_prev` for the same key in a single
committed event. This includes updates to leased devices. The worker
still receives only the public keys. The listener builds the diff from
its latest committed devices. No previous device snapshot travels with
the ticket.

A newer ticket, a device joining or leaving even under the same name, a
remote edit, owner loss or observer resync still invalidates the work.
The setting preserves a lookup through a completed journal flush only.
During a pending change the hub returns `.Busy` for ticket requests and
`.Stale` for updates. A publisher records a stale update in its counters
after admission. A continually changing room can still require a retry.
Use one worker per queue or coordinate ticket requests so workers do not
repeatedly supersede each other.

## Keep a lookup while names stay the same

A directory that looks up public names alone can set
`channels.ProfileLimits { follow_public_keys: true }`. A second tab
joining under the same name no longer displaces a slow lookup for the
first tab. Changes to device metadata on another node can also keep
the lookup. The listener attaches the returned fields to the **current**
devices. The remote owner still receives only ordinary Presence data.
Use this option only if the directory's answer is independent of the
devices, status, owner and order of names. It includes the local edits
covered by `follow_metadata`.

The listener checks each committed diff in order. Every joining name
must already exist before the change, and the number of distinct names
must stay the same afterward. These two checks rule out both a name
swap and a departure followed by a separate return within one flush.
The owner checks only the joining names and the two counts. It keeps
no second copy of the room or its keys.

A new name, loss of the last device for a name, loss of an owner with
devices in the topic, an observer resync or a newer ticket invalidates
the work. The existing byte budgets and pending-change rules still
apply. A worker can still start a later refresh after processing the
first result. Repeated names cannot authorize a connection or establish
a user's identity. Check access separately when authorizing the join.

See the [native checks](profile_key_tests.blood) and
[slow directory example](../../examples/publisher_chat/#resolve-public-labels-in-the-background).

## Limits

| Setting | Default | Charge |
| --- | --- | --- |
| `ProfileLimits.keys` | 256 | Distinct keys per lookup, 1–4,096 |
| `ProfileLimits.profile_bytes` | 2,048 | Serialized JSON object per profile, 1–65,536 bytes |
| `ProfileLimits.cache_bytes` | 262,144 | Raw key bytes and serialized objects across all watched topics on the owner, up to 4 MiB and at least one profile |
| Publisher `response_bytes` | 65,536 | Topic and raw public key bytes in a ticket |
| Publisher `bytes` | 1,048,576 | Topic plus key and profile charges for a queued update |

The byte charges bound logical content. Maps and queued copies also take
memory. Keep the number of in-flight fetches bounded separately. The
listener checks the full projection and the local diff against
both the watch's state budget and the socket's queue budget, and sends
through the ordinary local channel mailboxes. Choose room limits that
leave space for framing and the initial reply.

## Semantics on one owner

The [Phoenix client](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/presence.js#L68-L142)
computes snapshot changes by device reference. A second snapshot with
different fields and the same devices leaves the displayed fields intact.
A diff replaces each affected group while deduplicating its references.
Blood sends that group's current devices in `joins` and no corresponding
leaves. This can invoke `onJoin` for a key already on screen. Compare
device references before announcing a new device. Identical rows produce
no diff. The [browser test](../../tests/chat/profiles_client.mjs) checks
both WebSocket and long polling against the unmodified Phoenix client.

The raw observer, task leases, public subscriptions, server-side channel
sources and peer links never see a profile refresh. Each owner may load
different public fields for the same replicated group. When flushing the
observer, the owner evicts rows whose keys have disappeared, and all
rows for a topic whose state exceeds its budget. Reconnects use the
current local cache.

A custom owner can call `hub.profile_ticket(topic, maximum)` after
`hub.flush_presence()`, transfer the ticket to a worker that calls
`ticket.resolve(move rows)`, then apply the result on that **same hub**
with `hub.apply_profiles(move update)`. Keep direct work scoped to its
issuing hub. Publisher adds owner checks when crossing tasks. Tickets
fail with `.Unhandled` for unconfigured topics, `.Busy` while the journal
has pending changes and `.TooLarge` for incomplete or oversized lists.
A superseded update fails with `.Stale`. Application of a current
update returns a delivery receipt, including any refused recipients.

Choose one profile source per owner. Installing this watch with a
preloaded fetch fails. Replacing the fetch later with `hub.set_fetch`
disables background updates and invalidates outstanding tickets.
