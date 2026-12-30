# Replacing a PubSub consumer

A new consumer can start on a clean inbox while producers keep publishing.
At the 1,024-message limit a warm handoff allocates **123,008 bytes** to move
the queued descriptors out of the routing lock. The first version grew
its temporary vector ten times, allocating 491,600 bytes cumulatively.
Reserving the known backlog plus one optional gap marker cut this by 75%.
A first drain of a full, previously unread inbox had a larger setup cost.

## What changes for an application

With producers paused, a consumer can disconnect, read its old counters,
drain its messages and optional gap through a borrowed callback, and then
subscribe again. That loop leaves counters in place and creates a gap in
routing. A single [handoff](../../../pkg/pubsub/#replacing-a-task-consumer)
switches the subscription set and resets the counters under the same
lock that orders publication. The trade-off is a bounded scratch vector.
Both approaches require a trusted application to retire the old reader.

The following [paired run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/86c2725/paired.json) shows the final build's time per
switch and average allocations. The manual loop allocated zero bytes in
all cases. Other inboxes stay live. Both paths include releasing the old
inbox's share of each body.

| Queue | Manual median µs | Handoff median µs | Handoff p95 µs | Handoff round medians µs | Handoff allocations | Handoff bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Empty | 0.90 | 0.55 | 0.70 | 0.54–0.58 | 0 | 0 |
| 1 direct | 2.26 | 0.78 | 1.07 | 0.75–0.85 | 1 | 264 |
| 32 direct | 26.81 | 2.46 | 3.99 | 2.40–2.53 | 1 | 4,104 |
| 1,024 direct | 1061.87 | 61.12 | 484.26 | 52.69–63.40 | 1 | 123,008 |
| 32 shared | 27.47 | 2.79 | 19.21 | 2.55–3.30 | 1 | 4,104 |

Each full inbox also has a single ordered loss marker. Direct cases use
32-byte binary bodies. The shared case keeps 32 KiB binary bodies alive
in a second inbox, about 1 MiB total. Its switch still uses 4,104 bytes.
An empty inbox allocates nothing. These are cumulative allocation counters
for one measured thread, excluding broker setup and queue filling.

## Why reserve the whole backlog

The [initial](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/86c2725/before.json) and [reserved](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/86c2725/reserved.json) checks recorded
the same allocation totals as the paired run. At 32 queued messages the
first version allocated 7,712 bytes across four allocations. The new
version allocates 4,104 bytes once. The [test](../../../pkg/pubsub/handoff_tests.blood)
also checks the first and a later full handoff on one inbox. The first
native check measured **614,608 bytes**. Blood 0.0.25's
[queue implementation](https://github.com/anomalyco/blood/blob/v0.0.25/std/sync/channel.blood#L420-L446)
can grow its own output buffer on the first receive. Separate assertions
allow 768 KiB for that first switch and 192 KiB after reuse. The release
driver warms each queue before collecting the table.

Timing varied with other host activity. The first two checks measured
60.28 and 39.09 µs for the largest handoff. Alternating the two binaries
gave a much smaller difference, 63.00 and 61.12 µs. Their respective p95
times were 341.51 and 484.26 µs. The paired earlier build had round medians
from 44.19 to 75.74 µs. Keep the change for its repeatable allocation
reduction. These measurements offer no reliable latency improvement
between those two builds. Timings cover the entire call, including body
release after unlocking. They do not isolate mutex hold time or contention
with a simultaneous publisher.

## Repeat

Build `publisher_chat.main` at `e36e365` and `86c2725` with Blood 0.0.25
(store `e480e909`). Set the output path to `/tmp/earlier` and
`/tmp/current` respectively. Run the [driver](../../../tests/cluster/handoff_profile.py)
in the current checkout. The original host ran Linux x86-64 with concurrent
jobs. The driver and binaries used CPU 1.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 1 blood build publisher_chat.main --release --frozen -o /tmp/current
taskset -c 1 python3 tests/cluster/handoff_profile.py /tmp/current \
  --baseline /tmp/earlier --rounds 4 >/tmp/paired.json
python3 tests/cluster/handoff_profile.py --check /tmp/paired.json
```

Each [fresh process](../../../examples/publisher_chat/handoff_profile.blood)
alternates the two operations, then reverses their order. After eight
warmups it records 256 samples of each. The paired run reverses binary
order each round and pools 1,024 observations per case for median and
nearest-rank p95. The two single-build checks used three rounds each.
The [wire test](../../../tests/cluster/publisher.py) separately verifies
a blocked reader and a fresh consumer after a protected peer restart.
