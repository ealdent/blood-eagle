# Let a WebSocket heartbeat pass a busy long-poll sender

A long-poll POST normally runs to completion before another request
can use the socket owner. A POST with 100 typing events in a room
with 32 readers generates 3,200 deliveries. Dispatching up to 16
events per turn **halved the median heartbeat round trip** for a
separate WebSocket in this workload. It cost 23% more listener CPU
and 6% fewer input frames per second over the paired request interval.
Leave pacing disabled unless other requests need time during a large POST.

## What the client saw

The [driver](../../../tests/chat/dispatch_bench.py) sends a POST,
then immediately sends a Phoenix heartbeat on a separate WebSocket.
It reads the heartbeat and checks if the POST reply is still pending.
A pending reply counts as a heartbeat arriving first. A readable POST
could have become available just after the heartbeat, so this count
is a lower bound. After each timed pair, every reader requests and
verifies all typing events in order.

The [compact frame run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c05ebe5/compact-split.json) used one release binary
for both modes. Each row pools four rounds of 100 measured pairs,
after 12 warmups per round. Latencies are in microseconds. The combined
interval starts before the POST and ends once both replies have been
read. The rate divides all input frames by the sum of those intervals.
CPU is mean listener thread time from Linux scheduler counters.

| Readers | Events | Mode | Heartbeat median / p95 | Heartbeat first | Combined median | Input frames/s | CPU µs |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 0 | 1 | Inline | 62.4 / 192.0 | 0 | 195.0 | 4,223 | 58.9 |
| 0 | 1 | 16 per turn | 69.1 / 249.7 | 1 | 216.1 | 3,315 | 65.4 |
| 0 | 100 | Inline | 118.9 / 316.3 | 0 | 257.0 | 334,424 | 118.9 |
| 0 | 100 | 16 per turn | 79.0 / 195.7 | 378 | 235.9 | 358,403 | 129.3 |
| 32 | 1 | Inline | 74.3 / 214.9 | 0 | 218.5 | 3,659 | 72.9 |
| 32 | 1 | 16 per turn | 75.1 / 225.6 | 2 | 222.5 | 3,582 | 77.6 |
| 32 | 100 | Inline | 264.7 / 517.1 | 0 | 442.1 | 199,316 | 276.8 |
| 32 | 100 | 16 per turn | 129.5 / 441.0 | 393 | 446.8 | 187,482 | 340.8 |

With 100 events and 32 readers, per-round heartbeat medians ranged
from 259–274 µs inline and 127–131 µs paced. Mean CPU ranged from
250–298 µs inline and 321–362 µs paced. Both settings run a single
event inline. Their single-event heartbeat medians for 32 readers
overlapped at 71–76 µs and 70–81 µs.

The [run before compact frames](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c05ebe5/dispatch-split.json) also found an
earlier heartbeat in 390 of 400 paced pairs and none inline at 100
events and 32 readers. Median latency fell from 249 to 131 µs.
Mean CPU rose from 247 to 367 µs. The pooled p95 stayed near 478 µs,
with individual paced rounds ranging from 228 to 1,096 µs. Tail
improvements are less certain.

## Memory and interpretation

In the compact run at 100 × 32, previous and current releases with
pacing disabled had similar median heartbeats (265 and 265 µs)
and mean listener CPU (285 and 277 µs). The main reason for compact
frames is [their memory cost](../../../examples/chat/#measure-interleaved-posts-and-heartbeats).
The slot for a validated frame dropped from 392 to 208 bytes. Staging
100 small heartbeats allocated 23,016 bytes on a fresh owner. A batch
of 100 frames with 128 numbers each allocated 1,575,016 bytes because
the decoded JSON dominates. Size wire and JSON limits independently.

The client used logical CPU 3 and the listener used CPU 4 on a shared
five-CPU Linux host with a four-CPU quota. An unrelated compiler could
run on either CPU. The control group was throttled in one of 218 periods
for the compact run and zero of 214 periods in the earlier run.
The CPU counters are recorded for [compact before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c05ebe5/compact-split-before.txt),
[compact after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c05ebe5/compact-split-after.txt), [earlier before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c05ebe5/dispatch-split-before.txt)
and [earlier after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c05ebe5/dispatch-split-after.txt).

In exploratory runs sharing both CPUs between client and server,
the compact inline heartbeat medians for 100 × 32 spanned 41–268 µs
across four rounds. The client can be descheduled before sending its
heartbeat. Assigning each process its own CPU reduced this variation.
These loopback pairs measure interleaving and its cost. They exclude
receiver GETs and cannot establish saturation throughput or predict
latency on a remote network.

## Repeat

To inspect both recorded runs, run `python3 bench/raw.py fetch` from the
repository root, then `python3 bench/results/c05ebe5/summarize.py`.

Build the chat example with Blood 0.0.25 at each revision. Keep the
three binaries in the same directory before running the current driver.
These are the equivalent mainline revisions for the measured source
files.

| Binary | Revision | Change |
| --- | --- | --- |
| `chat-burst-baseline` | `63e47a67` | Original inline dispatch |
| `chat-dispatch-release` | `d5d08cfd` | Optional pacing and reserved frame capacity |
| `chat-compact-release` | `c05ebe51` | Compact validated frames |

```sh
blood build chat.main --release --frozen -o build/chat-compact-release
```

Use two available logical CPUs. Each wrapper replaces itself with the
server so the driver can read the original process's CPU counters.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build/cpu4
for file in chat-burst-baseline chat-dispatch-release chat-compact-release; do
  printf '#!/bin/sh\nexec taskset -c 4 "%s/build/%s" "$@"\n' "$PWD" "$file" > "build/cpu4/$file"
  chmod 700 "build/cpu4/$file"
done
taskset -c 3 python3 tests/chat/dispatch_bench.py build/cpu4/chat-dispatch-release \
  --baseline build/cpu4/chat-burst-baseline --quota 16 --rounds 4 --samples 100 >build/dispatch-split.json
taskset -c 3 python3 tests/chat/dispatch_bench.py build/cpu4/chat-compact-release \
  --baseline build/cpu4/chat-dispatch-release --quota 16 --rounds 4 --samples 100 >build/compact-split.json
```
