# Sharing a public broadcast across independent channel policies

A public event on a topic can reach a direct channel and a different
channel following that topic. Their policies must agree on the original
input even if one policy changes or suppresses its own output. Both
policies now borrow one decoded message. The owner keeps it for just this
broadcast. A later post has its own input even on the same topic.

[The fixture](../../../examples/publisher_chat/bench_policies.blood)
uses one connection. The direct channel joins books and requests
interception for one event. The follower joins alerts and requests book
updates. The combined cases install both on the same connection. Each
matching policy verifies the event shape and suppresses its own output.
The plain case uses a different event with an unmatched rule, sends one
unmodified client packet and drains it. This isolates the cost of
preparing policy input from most wire serialization. No sockets,
producer queue, peer traffic or application I/O are involved.

## One decoded input

[Earlier](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ef838fb/before.json) and [revised](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ef838fb/after.json) results show allocations
and cumulative heap bytes per iteration, then median and p95 microseconds
from 11 samples. Fixtures build inputs and join channels before the loop.
They verify the exact delivery counts on each iteration. Heap bytes
measure cumulative allocation. They exclude objects allocated before
the loop and do not indicate peak live memory.

| Recipients and body | Earlier allocations / bytes | Revised allocations / bytes | Earlier µs | Revised µs |
| --- | ---: | ---: | ---: | ---: |
| No match | 1 / 136 | 1 / 136 | 0.58 / 1.24 | 0.25 / 11.03 |
| Both, 2 numbers | 6 / 1,264 | 3 / 632 | 1.03 / 3.11 | 0.53 / 10.80 |
| Direct, 4,096 numbers | 13 / 459,976 | 13 / 459,976 | 80.28 / 998.50 | 291.82 / 1,049.47 |
| Follower, 4,096 numbers | 13 / 459,976 | 13 / 459,976 | 67.71 / 128.75 | 201.60 / 2,246.38 |
| Both, 4,096 numbers | 26 / 919,952 | 13 / 459,976 | 153.47 / 981.13 | 72.23 / 3,529.67 |
| Both, 32 KiB binary | 2 / 65,552 | 1 / 32,776 | 6.34 / 35.89 | 2.47 / 33.02 |

With two policies the 4,096-number post now costs one decode
(459,976 bytes) across both deliveries. The two-number case saved 632
bytes. The 32 KiB case made one counted buffer copy instead of two.
Each single-policy case and the unmatched rule used the same allocations
on both revisions.

Treat the times as individual noisy runs. Some calibrated samples had
only one iteration. Both single-policy medians rose even though the
mixed case now does the same shared preparation and its median fell.
The revised mixed p95 reached 3.53 ms. This sample supports the allocation
claims. It cannot establish a latency improvement for each reader.

The [allocation check](../../../tests/cluster/policy_allocations.py)
compares mixed readers with the single-policy controls and verifies that
the extra decode or binary copy disappeared. The native
[delivery tests](../../../pkg/channels/shared_input_tests.blood) also
alternate JSON and binary events while replacing the direct packet,
following the original and excluding a saved channel. A callback that
constructs its own owned copy still pays for it.

## Matching public pushes

A forwarded public event has the destination channel's topic and join
reference. The earlier subscription path built each outgoing push
independently, including identical ones. The revised path can share
one representation per broadcast among recipients with the same
destination topic, join reference and built-in serializer. A subscriber
with its own replacement or application serializer always gets its own
packet. The owner runs each policy and checks each mailbox budget.

[This fixture](../../../examples/publisher_chat/bench_follows.blood)
uses one channel per connection. Subscribers follow a single news topic.
It posts once, checks the delivery counts, then visits and releases
each encoded packet. The 8 KiB fixture uses an object with 8,192 ASCII
characters in its text field. Distinct references require separate
frames. Private replacements encode each receiver's ID independently.

| Readers and input | Earlier allocations / bytes | Revised allocations / bytes | Earlier µs | Revised µs |
| --- | ---: | ---: | ---: | ---: |
| One, 8 KiB JSON | 4 / 16,889 | 4 / 16,889 | 3.78 / 15.07 | 1.50 / 48.82 |
| 64, empty object | 64 / 8,704 | 1 / 136 | 37.91 / 356.43 | 29.90 / 294.31 |
| 64, 8 KiB JSON | 67 / 541,112 | 4 / 16,889 | 115.38 / 180.17 | 10.60 / 439.11 |
| 64, 32 KiB binary | 129 / 2,139,144 | 3 / 65,688 | 121.14 / 199.80 | 9.95 / 10.36 |
| 64, 8 KiB JSON, distinct references | 67 / 541,112 | 67 / 541,112 | 30.16 / 32.27 | 85.88 / 568.02 |
| 64, private replacements | 64 / 8,704 | 64 / 8,704 | 21.82 / 576.17 | 18.78 / 625.79 |

With matching destinations the 64-reader JSON fixture fell from 541,112
to 16,889 bytes, equal to one reader. Binary fell from 2,139,144 to 65,688
bytes. The distinct-reference and private cases kept their exact
allocation totals. A single cached destination keeps extra state bounded
when recipients disagree. Unmatched destinations still require individual
encodes. The distinct-reference median rose from 30 to 86 µs and the
matching JSON p95 rose from 180 to 439 µs on the shared host. A quiet
wire-level run is needed to attribute either change.

[Native checks](../../../pkg/channels/forwarded_tests.blood) verify exact
bytes across destination topics, join references, legacy and custom
serializers, a blocked reader and a departing reader. The
[Chromium test](../../../tests/chat/publisher_client.mjs) uses the
stock Phoenix client with two subscribers accepting original posts
over WebSocket and long polling and a third receiving rewritten
headlines. Browser time is outside both sets of measurements.

## Reproduction

Both revisions use Blood 0.0.25, store `e480e909`. The earlier
source was `33737fab14fa3fbe83058cc07278edf9d2cd12ad`, with the fixture in place. The revised
source was `ef838fbb9f5c26b3f086f2b9e7eb44bd3e15ebb5`. The process was pinned to CPU 1 on a shared
Linux host with four cores of quota. Allocate a separate idle machine
for stronger timing comparisons.

The hashes identify the measured branch. On a branch with cherry-picked
changes, find the corresponding entries by subject, earlier change first.
Other commits can affect timings and binary hashes.

```sh
git log -1 --format=%H --fixed-strings --grep='Measure mixed broadcast policies and following channel fanout'
git log -1 --format=%H --fixed-strings --grep='Share decoded broadcasts and matching public subscription frames'
```

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
# Collect before.json on the fixture revision
taskset -c 1 blood bench examples/publisher_chat -k policies_ --samples 11 \
  --warmup-ms 20 --min-ms 12 --frozen --json >build/before.json
# Change to the revised source and repeat
taskset -c 1 blood bench examples/publisher_chat -k policies_ --samples 11 \
  --warmup-ms 20 --min-ms 12 --frozen --json >build/after.json
python3 tests/cluster/policy_allocations.py build/after.json --earlier build/before.json
```
