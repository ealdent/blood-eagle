# Socket diagnostics

A socket owner can opt in to a read-only local inventory and a bounded stream of [channel events](../observations.blood). This package wraps a [socket attachment](../socket/attachment.blood). The hub and socket server have no dependency on the meter or its exporter. Applications that supply their own transport can [drain observations directly](../README.md#inventory-and-events).

To forward the same batches to a [socket logger](logger/), replace `diagnostics.Hooks.Silent` with the log policy and hook. Without a meter use `diagnostics.Events(batch_size)` as the outer attachment. It forwards events and drain progress without a sampling timer or inventory.

## Wiring

Create one `Meter` per listener. A shareable HTTP handler can call `meter.snapshot()` from a worker. The owner records events after reads and before mailbox delivery. A graceful drain includes departures from the final sweep. Each call works on a detached snapshot, so rendering and network I/O never hold the meter lock.

```blood
let meter = diagnostics.Meter.new(diagnostics.Config { sample_ms: 100 })?
defer meter.release()
provide { Dashboard(meter), Rooms, socket.Attachment.None,
          diagnostics.Hooks.Silent, diagnostics.Observe(meter) } {
    socket.serve_bounded_linked_on(listener, signals, options, workers)?
}
```

See the [inspector](../../../examples/inspector/) for a complete application. For a linked cluster, use `cluster.Attached(cluster)` in place of `socket.Attachment.None`. The observer delegates registration, poll turns, wake checks and cleanup to the inner attachment. For TLS add `secure.Encrypted(owner)` and choose `socket.serve_bounded_using_on`. Pick the guarded variant when using [revocable sessions](../socket/README.md#revocable-application-sessions).

Implement a custom `diagnostics.Hooks` layer instead of `Hooks.Silent` to receive each nonempty batch. The callback is synchronous on the socket thread, outside the registry lock. Bound work and hand off blocking operations. A hook can replace the snapshot exporter with application-specific counters.

```blood
priv layer Count: diagnostics.Hooks {
    let failures = std.sync.Atomic.new<u64>(0)
    fn events(_at_ms: u64, batch: channels.Batch) {
        failures.store(batch.counts.failures, .Relaxed)
    }
}
```

## Displaying the inventory

Use the optional [socket dashboard](view/) to render the sampled
inventory, recent event rows and queue depths in an existing application.
It takes a snapshot by reference. Keep authorization on the request side
and take the snapshot on a worker after that check.

## Inspect one socket

Set `Config.peer_queries` to a positive capacity to accept requests
from independent tasks. Obtain a numeric ID from a recent event or
the socket inventory. Call `meter.inspect_peer(id)` **after** checking
operator access, including on retries. The meter never blocks waiting
for a socket event or copies the full inventory for this lookup.

| Result | Meaning |
| --- | --- |
| `Disabled` | Individual requests are off. |
| `Pending` | The owner will read this ID at an inventory sampling turn. Retry after the sample interval and bound the wait. |
| `Busy` | Other requests or unclaimed answers occupy every slot. Back off. |
| `Ready(sample)` | The caller took the detached answer. Check `sample.result.status`, `sample.result.truncated` and the owner's monotonic `sample.sampled_ms`. |

A lookup reads the [selected peer](../#inspect-one-socket) even when
the inventory prefix omitted it. It copies at most 64 committed joins,
further limited by `inventory.memberships`. Counts remain exact at sample
time. `Absent` means the peer was missing when sampled. It can disconnect
between a `Connected` sample and the next read.

To look up the owner of a join, pass a number from `result.joins`
to `meter.inspect_membership(number)`. Check operator access on this
route too. The sample includes the socket and only the selected join
when `inventory.memberships` is positive. A peer can still be connected
when a membership lookup returns `Absent`.

Pending and answered queries of both kinds share one capacity. A socket
and a membership with the same numeric ID occupy distinct slots. Calls
for the same kind and ID share one request. Only one caller takes the
answer. A later caller may take an unclaimed sample. At each sampling
turn the owner drops answers aged at least two sampling intervals or
`answer_ms`, whichever is longer. The default is 1,000 ms. Set a value
from 1 to 60,000 ms and allow for the browser's retry interval.
A slow reader may need to request another sample. Use a separate meter
per listener and expose lookups only to callers with the same access.
No samples advance after the owner stops.

See the [protected HTTP example](../../../examples/inspector/#inspect-one-socket)
for status codes and retry behavior.

## Shutdown progress

The observer saves one [WebSocket drain report](../socket/#watching-a-drain).
Read `meter.drain_progress()` while the owner shuts down or after the
listener returns and before releasing the meter. The result stays `None`
if the owner never began draining a WebSocket. Each new report replaces
the last one without consuming a slot in the channel event history.
The HTTP listener stops accepting before the first report.

A `diagnostics.Hooks` layer can also implement the optional
`draining(status: socket.DrainProgress)` callback. The meter publishes the
latest value before invoking that callback outside its lock. A callback
may read the meter, but must not wait for more owner events. The
[inspector example](../../../examples/inspector/#shutdown-report)
writes the final aggregate after the listener exits.

## Cost and semantics

| Configuration | Default | Accepted values |
| --- | ---: | --- |
| `batch` | 256 | 1 to 4,096 event records between owner turns |
| `recent` | 64 | 0 to 1,024 recent events in delivery order |
| `peer_queries` | 0 | 0 to 16 simultaneous individual lookups. A positive capacity enables the membership number index |
| `sample_ms` | 250 | 1 to 60,000 milliseconds between inventory scans |
| `inventory.sockets` | 256 | 0 to 4,096 rows |
| `inventory.memberships` | 1,024 | 0 to 16,384 rows |

A queue at capacity drops new records while retaining cumulative counts. `dropped` measures that loss. The recent history overwrites its oldest record on wrap. Set the history and both row limits to zero for totals alone.

Inventory counts include all local sockets, active local channels and their memberships, even when row limits truncate the result. `remote_nodes` counts attached peers. Queue sizes cover packets still owned by the hub. The event timestamp is the owner's monotonic millisecond reading at batch delivery. Counters can be newer than the rows. They reset after listener restart. The meter provides no persistent audit trail.

The [Prometheus exporter](prometheus.blood) emits seven fixed event labels and aggregate measurements. The snapshot also contains transport and reason enums and process-local numeric IDs. No topic name, request data, application event name, payload or credential enters a record. Restrict access because membership and activity can reveal usage patterns. The observer covers recognized socket requests and channel activity. Ordinary HTTP, TCP admission and TLS negotiations are outside the channel counters.

Run `blood test pkg/channels/diagnostics` for sampling, ring wrap, callback and validation tests. The [live comparison](../../../tests/chat/inspection_bench.py) measures the same executable with and without observation.
