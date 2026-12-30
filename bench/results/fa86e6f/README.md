# Obtaining a local broadcast receipt

An ordinary [publisher](../../../pkg/channels/publisher/) call
returns a ticket when the queue accepts a post. A saved sender can leave
between acceptance and dispatch. A full socket can lose the message even
when other subscribers on the same topic receive it. The new
[optional receipt](../../../pkg/channels/publisher/#waiting-for-one-local-dispatch)
lets the producer wait for this post's local outcome.

The producer waits on a bounded reply channel. The listener handles
posts in its existing command order, counts insertions, refusals and
deliberate filtering, then tries to return the three counts. There is
no per-recipient acknowledgement on the wire. A timed out producer
can abandon an already admitted post. The owner skips a post cancelled
before it starts processing. An in-flight publication can still finish,
so a retry can duplicate delivery.

## What the example measures

The [driver](../../../tests/cluster/sender_bench.py) submits a JSON index
over one persistent HTTP connection and reads an alert for each index
over one or 16 WebSockets. Each socket subscribes through a separate
alerts channel. The earlier and revised ticket routes return 202 with
an admission sequence. The revised receipt route returns 200 only when
local dispatch succeeds. Each reply must match the expected counts,
and the driver verifies all alert contents and their order.

Each configuration runs in a fresh process. After six warmups each
process handles 256 measured posts. The driver reads every alert
before issuing the next post. Each socket answers a final heartbeat.
The server must report no queue backlog, missed post or stale sender.

Two initial series showed substantial changes in host load between
processes. To compare servers under similar conditions we also ran
three processes side by side. Every iteration exercises each process
once, rotating which process goes first after each set of three
requests. Six rounds cover every initial ordering. The tables below
show that interleaved comparison. The initial results are retained
[below](#initial-series). The three series checked a combined 481,032
alert deliveries, counting warmups.

Timing pairs show the median and p95 in microseconds over 1,536
samples per row. HTTP includes reading and verifying the whole
producer reply. All alerts additionally covers reading and checking
each WebSocket. The CPU columns are median scheduled microseconds
per post over the six rounds for the listener and whole server. CPU
includes background work while the driver exercises the other servers.
Waiting for the HTTP response before reading any alerts can hide work
that occurs in parallel. This does not measure time to first byte or
simultaneous publisher throughput.

### A regular application post

In [this experiment](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fa86e6f/ordinary.json) every process starts with only the
alerts subscriptions.

| Readers | Reply | HTTP | All alerts | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Earlier ticket | 321.32 / 3,324.77 | 350.03 / 3,437.55 | 233.74 | 309.77 |
| 1 | Revised ticket | 307.05 / 3,232.66 | 336.07 / 3,352.92 | 224.98 | 291.96 |
| 1 | Receipt | 359.16 / 3,232.18 | 382.87 / 3,299.01 | 219.57 | 335.09 |
| 16 | Earlier ticket | 415.59 / 3,776.64 | 715.01 / 4,377.74 | 438.27 | 557.22 |
| 16 | Revised ticket | 412.19 / 3,865.61 | 714.86 / 5,007.14 | 367.12 | 453.31 |
| 16 | Receipt | 470.18 / 4,095.92 | 728.60 / 4,946.93 | 412.80 | 526.50 |

For CPU 1, Linux reported 709 of 1,518 CPU scheduling ticks as stolen.
The shared cgroup was throttled in 152 periods.

### A post on behalf of a channel

For [this experiment](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fa86e6f/from.json) the first connection also joins
the books channel and saves its address. The owner skips this sender
on direct delivery. Its sibling alerts subscription must still receive
the post.

| Readers | Reply | HTTP | All alerts | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Earlier ticket | 320.79 / 3,519.22 | 347.98 / 3,675.28 | 276.67 | 373.46 |
| 1 | Revised ticket | 313.73 / 3,439.36 | 344.71 / 3,760.49 | 228.62 | 316.62 |
| 1 | Receipt | 365.87 / 4,246.13 | 395.36 / 4,334.93 | 266.97 | 375.97 |
| 16 | Earlier ticket | 427.74 / 4,304.77 | 719.60 / 5,209.99 | 516.75 | 637.05 |
| 16 | Revised ticket | 422.53 / 3,852.57 | 724.09 / 4,999.03 | 424.16 | 514.45 |
| 16 | Receipt | 495.64 / 4,731.17 | 807.31 / 5,535.11 | 433.47 | 589.24 |

For CPU 1, Linux reported 824 of 1,727 CPU scheduling ticks as stolen.
The shared cgroup was throttled in 173 periods.

For each of the four combinations of sender and audience, the producer
saw a longer median HTTP wait for a receipt than for a revised ticket
in all six rounds. The difference in pooled medians was 52–73 µs.
With 16 readers the regular ticket took 412 µs and the receipt took
470 µs. With a saved sender they took 423 and 496 µs. The range of
individual round differences was 27–113 µs across all 24 pairs.

The earlier and revised tickets had similar median times through
all 16 alerts. They were 715 and 715 µs for regular posts and
720 and 724 µs for saved senders. With one reader the largest
absolute difference was 14 µs. CPU measurements varied widely, and
Linux marked almost half of the sampled CPU 1 ticks as stolen.
These samples support keeping the receipt optional. They do not
establish a speedup for either ticket route.

These runs measure the application-facing cost of waiting for the
local outcome, including JSON response encoding and validation.
[Native tests](../../../pkg/channels/publisher/receipts_tests.blood)
cover timeouts, refusals, queue ordering and stale senders. The
[wire tests](../../../tests/cluster/publisher.py) also check encrypted
peers. A peer's recipients never contribute to the local counts.

## Initial series

These runs exercised one process at a time. Each row combines two
series of six rounds, yielding 3,072 measured posts. The time columns
show the same median and p95 over all samples. The CPU columns take
the median of 12 per-process averages.

For a regular post, the [first](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fa86e6f/ordinary-first.json) and
[second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fa86e6f/ordinary-second.json) series gave the following results.

| Readers | Reply | HTTP | All alerts | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Earlier ticket | 252.52 / 2,675.52 | 280.77 / 2,856.95 | 166.44 | 198.17 |
| 1 | Revised ticket | 238.34 / 2,760.33 | 262.80 / 2,920.00 | 150.07 | 203.03 |
| 1 | Receipt | 306.26 / 3,381.05 | 327.10 / 3,490.49 | 199.31 | 281.47 |
| 16 | Earlier ticket | 354.04 / 3,652.98 | 535.27 / 4,485.30 | 308.13 | 369.50 |
| 16 | Revised ticket | 343.28 / 3,309.17 | 533.63 / 3,822.48 | 280.97 | 346.63 |
| 16 | Receipt | 413.04 / 3,647.13 | 642.38 / 4,374.60 | 342.02 | 441.32 |

For CPU 1, Linux reported 1,330 of 2,738 CPU scheduling ticks as stolen.
The shared cgroup was throttled in 254 periods.

For a post on behalf of a channel, the [first](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fa86e6f/from-first.json)
and [second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fa86e6f/from-second.json) series used the saved sender.

| Readers | Reply | HTTP | All alerts | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Earlier ticket | 259.90 / 3,097.16 | 283.93 / 3,156.14 | 155.86 | 193.45 |
| 1 | Revised ticket | 252.63 / 2,738.58 | 276.19 / 2,879.66 | 170.55 | 228.64 |
| 1 | Receipt | 304.29 / 3,408.48 | 326.03 / 3,478.42 | 183.64 | 251.50 |
| 16 | Earlier ticket | 363.59 / 3,262.55 | 551.55 / 3,818.64 | 289.26 | 363.40 |
| 16 | Revised ticket | 359.48 / 3,229.96 | 551.00 / 3,788.01 | 290.28 | 348.57 |
| 16 | Receipt | 416.47 / 3,387.09 | 629.08 / 3,895.10 | 327.88 | 416.57 |

For CPU 1, Linux reported 1,109 of 2,434 CPU scheduling ticks as stolen.
The shared cgroup was throttled in 236 periods.

The regular 16-reader ticket gave pooled median times of
535.27 µs before and 533.63 µs after the change. Within rounds,
the revised median minus the earlier median ranged from
-580.10 to +192.30 µs with a paired median of -5.09 µs.
Scheduling delays and cgroup throttling can distort consecutive trials.
The interleaved runs change the workload by keeping all three servers
alive. Neither series isolates small changes to a single in-memory call.

## Reproduction

Build the earlier server at `5b8de0a2bdaa6f30742b8c881461b521485ddb27`
and the revised server at
`fa86e6f9bd554d6c9c95cc8768b0c9e6471a4582`. Both builds used Blood 0.0.25, store
`e480e909`. The driver and server shared CPU 1 on a Linux host
with four cores of quota.

The hashes identify the measured branch. On a branch with cherry-picked
changes, find the corresponding entries by subject, earlier change first.
Other commits can affect timings and binary hashes.

```sh
git log -1 --format=%H --fixed-strings --grep='Move captured broadcasts directly into eligible task inboxes'
git log -1 --format=%H --fixed-strings --grep='Return bounded local broadcast receipts to waiting producers'
```

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
# Save the earlier release before changing the checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-feed
# In the revised checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-receipt
for mode in ordinary from; do
  taskset -c 1 python3 tests/cluster/sender_bench.py build/publisher-receipt \
    --earlier build/publisher-feed --rounds 6 --samples 256 --receipts "$mode" --interleave \
    >"build/$mode.json"
  python3 tests/cluster/sender_bench.py --check "build/$mode.json"
done
```

To reproduce the initial series, run the same loop twice without
`--interleave` and save each pair under a separate name.
