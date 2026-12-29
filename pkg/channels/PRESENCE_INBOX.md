# Receive Presence changes in a background task

The [server observer](README.md#observe-public-metadata-on-the-server)
runs on the listener thread. Use a `PresenceInbox` when processing public
device changes could take longer than a socket turn. An event or snapshot
belongs to the reader as soon as `receive` returns. The reader can do
I/O or update a cache without holding up unrelated requests or heartbeats.

## Connect one owner and one consumer

Use the same `PresenceWatch` settings for both ends, or give the reader a
smaller topic selection or different budgets. Each end validates its own
configuration. Install the watch before any clients or peer links arrive.

```blood
let watch = channels.PresenceWatch { topics: ["room:books"], messages: 16 }
let box = channels.PresenceInbox.new(watch)?
defer box.release()
```

Pass the inbox by reference to a function that provides the handler. For
a custom owner, install `hub.watch_presence(watch)` once and check that it
succeeded. Then drain committed changes after each turn and on shutdown.

```blood
fn drain(mut hub: channels.Hub, box: channels.PresenceInbox) {
    provide { channels.EnqueuePresence(box) } {
        if hub.has_presence_events() { hub.flush_presence() }
    }
}
```

For the [socket listener](socket/README.md#observe-presence), provide
`channels.EnqueuePresence(box)` alongside `socket.ObservePresence(watch)`.
The attachment drains changes and calls the handler's `stop`, which closes
the inbox. A custom handler can forward the same ordered callbacks to
`box.handle_metas(event, current)` and `box.resync(topic, current)`. Call
`box.close()` after the last callback in that case.

A background task calls `box.receive(timeout_ms)`. The default is zero for
a single nonblocking check. Never wait on the socket owner.

| Result | Reader action |
| --- | --- |
| `.Change(event)` | Apply the public leaves and joins for `event.topic`. The source is `.Local`, `.Peer` or `.OwnerLoss`. |
| `.Resync { topic, current: .Some(groups) }` | Replace the entire topic with these groups. An empty map means no devices remain. |
| `.Resync { topic, current: .None }` | Discard the previous state and mark that topic unavailable. |
| `.Empty` | No item arrived before the timeout. |
| `.Busy` | Another receive is already in progress. Use one reader to process changes in order. |
| `.Invalid` | Check the timeout. The maximum is 30,000 milliseconds. |
| `.Closed` | The inbox has closed and no pending items remain. |

Closing wakes an idle reader. A reader can still drain queued changes and
snapshots after close. Release the inbox only after the owner and reader
have finished. Release discards any unread items.

## Memory and overload

The owner journal and reader inbox are separate bounds. The inbox
retains up to `messages` ordinary changes totaling at most `bytes` of
topic names and encoded diffs. Every selected topic also has space for
one pending replacement of up to `state_bytes` encoded group bytes.
Allow additional memory for the queue, typed fields, map entries and a
delivery already owned by the consumer.

If a change cannot fit, the inbox keeps earlier accepted events in
order and adds one replacement marker for that topic. Later changes for
the same topic update that snapshot until the reader takes it. Other
topics can still use any free ordinary slots. Replacements preserve
per-topic state and can include changes newer than another topic's next
event. They cannot recover individual missed joins or leaves.

An oversized replacement invalidates that topic. Each subsequent change
retries with the current state until a full replacement fits. No partial
set of keys is delivered. An idle topic generates no retry traffic.
The queue is in memory and contains public device metadata before any
local enrichment. Keep credentials out of those fields.

`box.stats()` reports unread changes and bytes, pending replacements
and their encoded bytes, accepted changes, changes merged into snapshots
(`coalesced`), explicit owner resyncs, reader activity and closure. See
the [publisher example](../../examples/publisher_chat/#background-presence-reader)
for a consumer running inside a bounded HTTP worker. For directory I/O
use [background profiles](PROFILES.md) with a dedicated reader and the
owner's publisher. Setting `profiles` on the watch enables local caching.
Setting it on the inbox alone does not run any lookups.
