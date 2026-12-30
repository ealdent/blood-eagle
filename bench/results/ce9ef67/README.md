# Outgoing rules for 32 readers

A channel can now count accepted messages independently for each reader.
In a [six-round run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ce9ef67/paired.json), the new summary rule took **391 µs**
at the median to acknowledge a message and deliver all 32 counts.
Unchanged rules had overlapping round medians across releases. The
shared host was heavily throttled, so these runs cannot establish a
small speedup or slowdown.

## What a reader receives

The [example](../../../examples/cluster_chat/#count-messages-per-reader)
sends all messages through the same WebSocket stack. Plain joins install
no rule. Normal joins install a matching rule that forwards the original.
Private joins send a personalized message containing the reader's name
and original body. Summary joins now store the recipient's count and send
only that total. The smaller output and extra state work change together.
Comparing summary with private measures a whole application choice.

| Build | Rule | Median µs | p95 µs | Round medians µs | Listener CPU µs | Listener range µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Earlier | plain | 352.8 | 540.7 | 346.6–377.8 | 93.1 | 89.3–101.4 |
| Current | plain | 350.1 | 526.3 | 345.9–356.1 | 93.3 | 88.4–114.5 |
| Earlier | normal | 358.9 | 569.5 | 352.9–371.3 | 102.7 | 96.5–176.7 |
| Current | normal | 359.4 | 609.2 | 351.6–378.2 | 99.5 | 94.6–142.2 |
| Earlier | private | 401.2 | 687.4 | 388.2–411.1 | 143.3 | 111.2–250.7 |
| Current | private | 393.7 | 583.9 | 389.4–399.8 | 114.4 | 112.8–124.8 |
| Current | summary | 390.9 | 585.0 | 378.6–401.0 | 134.7 | 125.4–147.4 |

The earlier build is `c716f04`. The current build is `ce9ef67`.
The [driver](../../../tests/cluster/intercept_bench.py) starts a fresh
owner per case and joins 32 clients to one room, including the sender.
All joins opt out of Presence tracking. Each timed sample begins when the
Python client sends a JSON message with a 32-byte body. It ends after
decoding the sender's acknowledgement and checking all 32 deliveries.
The count check includes the 12 warmups. Each case recorded 512 more
samples per round, with the seven-case order reversed on alternate rounds.

Median and nearest-rank p95 pool 3,072 times per case. Round medians
show the range across six runs. Listener CPU uses Linux main-thread
`schedstat` deltas divided by publications in that run. The last two
columns show the median and range of those per-run averages. Raw files
also include driver CPU, binary hashes and host CPU counters. Shared
cgroup throttling appeared in 115 of 116 recorded periods across the
timed runs. The driver and owner shared one core.

The [pilot](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ce9ef67/pilot.json) used four rounds of 200 samples. Its current
private-rule round medians ranged from 222 to 402 µs. A
[longer check](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ce9ef67/longer.json) used the same six rounds of 512 as the
final run. Normal-rule medians were 346.5 and 346.7 µs and private-rule
medians were 380.3 and 380.7 µs. These first two comparisons used the
example before its small result type derived `Copy`. The paired file
uses the rebuilt release. All three retain the same earlier binary.

A separate [native test](../../../examples/cluster_chat/delivery_tests.blood)
uses a 32 KiB binary body. Three successive summary decisions together
allocate less than one extra body copy and retain only mode and count.
That bound applies to the callback and assertions. It excludes transport
buffers, membership storage and writing output.

## Repeat

Use Blood 0.0.25 (store `e480e909`) on Linux x86-64. In the checkout of
each revision build the example, replacing `NAME` with `earlier` and
`current` respectively. Run the driver in the current checkout.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 1 blood build cluster_chat.main --release --frozen -o /tmp/NAME
taskset -c 1 python3 tests/cluster/intercept_bench.py /tmp/earlier /tmp/current \
  --readers 32 --samples 512 --rounds 6 > /tmp/intercepts.json
python3 tests/cluster/intercept_bench.py --check /tmp/intercepts.json
```
