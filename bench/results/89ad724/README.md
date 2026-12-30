# Keeping other sockets responsive during task delivery

One public post can reach up to 64 application inboxes. A listener that
captures 1,024 of those posts in one turn can offer 65,536 deliveries
before returning to its other connections. The [task feed](../../../pkg/pubsub/#sharing-the-owner-with-other-work)
can now distribute a configured number of posts before checking its
other work. Zero still drains the entire captured prefix.

Use a budget for latency-sensitive connections sharing a listener with
large task bursts. In the largest case with normal runtime settings,
eight posts per turn took the median worst WebSocket heartbeat from
66.16 to 29.89 ms and the long-poll heartbeat from 39.86 to 11.64 ms.
The last observed delivery took roughly twice as long. The ordinary
runtime repeat had just three rounds per transport on a shared host.

The longer comparison used strict lock-order checks. Every round of
the largest case showed a lower worst heartbeat with eight posts per
turn, across both transports. New HTTP requests could inspect partially
filled inboxes. Small bursts gave mixed results. The default stays
unchanged so applications can choose whether to trade overall completion
time for service to other clients.

## What ran

The [example](../../../examples/publisher_chat/feed_profile.blood)
registers one, eight or 64 application inboxes for a books room. The
[driver](../../../tests/cluster/feed_fairness.py) uses a producer over
HTTP to send a private notification to a joined WebSocket channel. This
builds a single action containing 16, 64 or 1,024 local public binary posts
with unique, ordered two-byte indices. The sender is excluded. The
listener captures each post once. Every application inbox subscribes to
the room and holds the whole burst through the measurement.

One thread issues the notification, checks the sender's acknowledgement
and reads the last inbox depth over HTTP until every post arrives.
Another sends one heartbeat at a time on an unrelated WebSocket or
long-poll client. It checks every reply. Long polling uses one POST
and one or more GET requests for each round trip. There are no imposed
delays between requests.

After timing, the listener shuts down and the application verifies the
exact contents of every inbox, including topic, event, index, order, local
origin and terminal closure. Verification and startup are outside the
sample. The listener rejects an unauthenticated HTTP trigger and a client
attempt to invoke the same server event.

## Reading the tables

* **Slowest idle / burst** compares the median worst round trip over
  12 idle heartbeats on each warmed connection with the median worst
  heartbeat overlapping the producer request through confirmation of
  final inbox depth. Parentheses give the full range of individual
  burst maxima. A faster trial can have fewer overlapping requests.
* **Silence** counts the longest interval between heartbeat responses,
  clipped at both ends to the burst. This includes time between client
  requests. The raw traces keep start and end times relative to issuing
  the producer request, including any negative starts.
* **Last observed** measures wall time from issuing the request through
  observing the last delivery at the final inbox. **Listener CPU** is
  Linux `schedstat` time on its main thread in the trial, including
  the unrelated traffic. It excludes HTTP workers and the driver.
* **First depth** counts posts visible on the first HTTP check after
  the sender received its marker. **Beats / checks** counts the
  overlapping heartbeat requests and completed depth queries. These
  checks add real competing work. The tables include their cost.
* **RSS change / peak** shows the change in resident set size from just
  before the burst to its completion, then the largest process high-water
  mark across that group, in MiB. The latter includes startup. These
  figures do not count cumulative heap allocation or memory per post.
* The tables show medians except for the ranges and peak memory.
  Every task has its own queue and logical byte limit. A budget is in
  posts per collection, independent of the number of matching tasks.

## Initial measurement

Before changing the collector, each burst distributed all its posts
in one turn. Cases ran in alternating order across fresh processes.

### WebSocket

| Tasks | Posts | Budget | Slowest idle / burst ms | Silence ms | Last observed ms | Listener CPU ms | First depth | Beats / checks | RSS change / peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 64 | 0 | 1.25 / 3.06 (2.15–3.82) | 3.06 | 7.28 | 2.70 | 64 | 28 / 1 | 0.07 / 4.86 |
| 1 | 1,024 | 0 | 0.06 / 5.77 (3.79–7.86) | 3.92 | 10.14 | 6.39 | 1024 | 9 / 1 | 0.39 / 5.23 |
| 8 | 16 | 0 | 0.06 / 2.20 (0.64–4.05) | 2.10 | 2.94 | 1.25 | 16 | 4 / 1 | 0.11 / 4.93 |
| 64 | 64 | 0 | 0.08 / 8.48 (5.09–12.53) | 8.48 | 13.69 | 10.06 | 64 | 9 / 1 | 0.84 / 5.70 |
| 64 | 1,024 | 0 | 0.06 / 127.55 (118.38–918.79) | 127.55 | 134.27 | 127.76 | 1024 | 7 / 1 | 10.18 / 15.09 |

### Long polling

| Tasks | Posts | Budget | Slowest idle / burst ms | Silence ms | Last observed ms | Listener CPU ms | First depth | Beats / checks | RSS change / peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 64 | 0 | 26.61 / 5.92 (4.55–8.58) | 2.85 | 2.85 | 0.65 | 64 | 1 / 1 | 0.06 / 4.91 |
| 1 | 1,024 | 0 | 3.97 / 7.52 (4.57–24.18) | 7.15 | 8.38 | 5.16 | 1024 | 2 / 1 | 0.38 / 5.24 |
| 8 | 16 | 0 | 22.19 / 4.34 (3.33–5.32) | 2.89 | 2.89 | 0.69 | 16 | 1 / 1 | 0.10 / 4.95 |
| 64 | 64 | 0 | 7.76 / 25.36 (15.96–32.59) | 15.97 | 32.62 | 11.64 | 64 | 3 / 1 | 0.77 / 5.69 |
| 64 | 1,024 | 0 | 4.10 / 176.46 (154.79–250.59) | 173.38 | 173.38 | 129.25 | 1024 | 3 / 1 | 10.14 / 14.98 |

## Same release with three budgets

All three budgets use the same binary. The case order reverses on
alternating rounds, and the first budget rotates among cases and rounds.

### WebSocket

| Tasks | Posts | Budget | Slowest idle / burst ms | Silence ms | Last observed ms | Listener CPU ms | First depth | Beats / checks | RSS change / peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 64 | 0 | 0.62 / 3.23 (0.43–6.46) | 3.07 | 7.12 | 2.34 | 64 | 10 / 1 | 0.07 / 4.92 |
| 1 | 64 | 8 | 0.75 / 3.52 (1.90–10.88) | 3.39 | 6.30 | 2.56 | 64 | 18 / 1 | 0.08 / 4.87 |
| 1 | 64 | 32 | 0.13 / 3.56 (2.20–12.94) | 2.73 | 6.74 | 3.15 | 64 | 12 / 1 | 0.07 / 4.91 |
| 1 | 1,024 | 0 | 0.06 / 6.65 (3.55–30.51) | 6.65 | 11.68 | 4.74 | 1024 | 15 / 1 | 0.45 / 5.25 |
| 1 | 1,024 | 8 | 0.04 / 5.16 (1.81–27.99) | 5.09 | 14.55 | 6.08 | 1024 | 11 / 1 | 0.45 / 5.25 |
| 1 | 1,024 | 32 | 0.04 / 6.39 (1.77–25.87) | 4.90 | 15.22 | 4.76 | 416 | 20 / 3 | 0.44 / 5.23 |
| 8 | 16 | 0 | 0.08 / 3.30 (0.98–56.95) | 3.24 | 5.29 | 1.28 | 16 | 14 / 1 | 0.11 / 4.96 |
| 8 | 16 | 8 | 0.06 / 2.46 (1.69–5.90) | 2.47 | 5.68 | 2.40 | 16 | 10 / 1 | 0.11 / 4.96 |
| 8 | 16 | 32 | 0.09 / 2.99 (1.09–21.41) | 2.99 | 8.28 | 2.89 | 16 | 22 / 1 | 0.10 / 4.95 |
| 64 | 64 | 0 | 0.06 / 12.54 (4.14–26.18) | 12.55 | 21.05 | 11.41 | 64 | 47 / 1 | 0.78 / 5.69 |
| 64 | 64 | 8 | 0.86 / 8.28 (4.00–69.74) | 8.29 | 30.22 | 12.75 | 55 | 38 / 2 | 0.78 / 5.70 |
| 64 | 64 | 32 | 0.09 / 14.97 (6.36–38.34) | 14.98 | 29.88 | 10.59 | 64 | 31 / 1 | 0.78 / 5.70 |
| 64 | 1,024 | 0 | 0.08 / 181.70 (149.23–297.66) | 181.70 | 196.26 | 139.42 | 1024 | 31 / 1 | 10.18 / 15.09 |
| 64 | 1,024 | 8 | 0.13 / 32.26 (22.49–68.16) | 32.27 | 351.90 | 185.78 | 48 | 105 / 33 | 10.25 / 15.18 |
| 64 | 1,024 | 32 | 0.12 / 41.62 (27.69–122.23) | 41.63 | 343.97 | 186.94 | 96 | 55 / 10 | 10.18 / 15.10 |

### Long polling

| Tasks | Posts | Budget | Slowest idle / burst ms | Silence ms | Last observed ms | Listener CPU ms | First depth | Beats / checks | RSS change / peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 64 | 0 | 15.12 / 6.24 (4.57–11.42) | 4.53 | 5.15 | 2.21 | 64 | 1 / 1 | 0.06 / 5.01 |
| 1 | 64 | 8 | 4.81 / 7.46 (4.44–35.65) | 5.12 | 13.09 | 5.19 | 44 | 3 / 1.5 | 0.07 / 4.91 |
| 1 | 64 | 32 | 6.68 / 5.20 (2.26–12.20) | 4.02 | 7.20 | 0.78 | 64 | 1.5 / 1 | 0.06 / 4.92 |
| 1 | 1,024 | 0 | 4.91 / 6.92 (4.39–8.70) | 6.12 | 6.93 | 5.13 | 1024 | 2 / 1 | 0.39 / 5.25 |
| 1 | 1,024 | 8 | 4.08 / 5.70 (3.77–9.06) | 5.33 | 11.36 | 3.88 | 1024 | 2.5 / 1 | 0.39 / 5.25 |
| 1 | 1,024 | 32 | 4.09 / 5.33 (3.39–16.51) | 5.05 | 6.11 | 4.76 | 1024 | 2 / 1 | 0.39 / 5.24 |
| 8 | 16 | 0 | 14.29 / 6.23 (5.52–7.43) | 5.59 | 10.32 | 3.97 | 16 | 2.5 / 1 | 0.10 / 5.02 |
| 8 | 16 | 8 | 17.93 / 5.90 (3.35–9.98) | 4.31 | 4.33 | 1.74 | 16 | 1.5 / 1 | 0.10 / 4.96 |
| 8 | 16 | 32 | 6.82 / 5.30 (3.07–8.11) | 3.66 | 5.81 | 1.97 | 16 | 1.5 / 1 | 0.10 / 4.96 |
| 64 | 64 | 0 | 7.71 / 12.35 (5.55–36.89) | 9.85 | 10.23 | 8.35 | 64 | 1 / 1 | 0.77 / 5.69 |
| 64 | 64 | 8 | 3.93 / 7.86 (6.17–15.67) | 7.75 | 14.06 | 10.29 | 36 | 3 / 2 | 0.78 / 5.70 |
| 64 | 64 | 32 | 3.80 / 12.25 (7.89–17.96) | 11.97 | 13.94 | 8.61 | 64 | 1.5 / 1 | 0.76 / 5.70 |
| 64 | 1,024 | 0 | 6.87 / 167.13 (97.60–216.75) | 166.75 | 168.79 | 132.86 | 1024 | 2 / 1 | 10.13 / 15.12 |
| 64 | 1,024 | 8 | 4.73 / 36.52 (14.88–123.06) | 36.53 | 334.87 | 173.79 | 49.5 | 23.5 / 32.5 | 10.22 / 15.21 |
| 64 | 1,024 | 32 | 4.59 / 88.54 (24.31–307.78) | 88.54 | 259.89 | 168.01 | 112 | 8.5 / 10 | 10.16 / 15.21 |

### Paired rounds for 64 tasks and 1,024 posts

For each budget, the next table counts trials with a lower value than
the default in the same round. Parentheses give the median paired
difference in milliseconds, budget minus default. The last column counts
trials where the first HTTP check already saw some posts but others
remained queued for delivery. This check establishes progress on
independent connections without assuming a particular machine speed.

| Transport | Budget | Slowest beat | Silence | Completion | Partial first check |
| --- | ---: | ---: | ---: | ---: | ---: |
| ws | 8 | 9/9 (-158.24) | 9/9 (-158.24) | 0/9 (151.03) | 9/9 |
| ws | 32 | 9/9 (-140.18) | 9/9 (-140.18) | 1/9 (147.71) | 9/9 |
| poll | 8 | 6/6 (-116.56) | 6/6 (-116.32) | 1/6 (189.47) | 6/6 |
| poll | 32 | 5/6 (-28.93) | 5/6 (-28.67) | 1/6 (114.82) | 6/6 |

For the largest WebSocket burst, the median listener CPU increased from
139.42 to 185.78 ms with an eight-post budget. In a typical run the driver
also completed 105 overlapping beats and 33 depth checks, versus 31 and
one with the default. This is the cost of running competing traffic
through the same listener, including the extra monitoring it can now
serve. The trial does not isolate the CPU cost of the scheduling check.
The median increase in resident set size stayed close to 10 MiB with
each budget. Every trial retained all 65,536 queued deliveries.

Expect variation. The pilot WebSocket maximum reached 918.79 ms during
a run with nine cgroup throttles. Three pilot trials without a reported
throttle still had maxima between 118 and 129 ms. With 32 posts per
turn, one long-poll trial in the comparison reached 307.78 ms. Every result from
the stated schedules is included. Separate one-round smoke runs and
shutdown checks sit outside those schedules. Even two identical collection sizes, such
as zero and 32 for a 16-post burst, can record different results.

### Repeat with the ordinary runtime

The pilot and main comparisons use Blood's optional strict lock-order
checks. As a check under ordinary settings the same release ran
three more rounds per transport with `BLOOD_RT_LOCKDEP` unset. The
largest case is below. The raw results include all smaller cases.

#### WebSocket

| Tasks | Posts | Budget | Slowest idle / burst ms | Silence ms | Last observed ms | Listener CPU ms | First depth | Beats / checks | RSS change / peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 1,024 | 0 | 0.18 / 66.16 (37.25–87.35) | 66.16 | 70.19 | 48.35 | 1024 | 8 / 1 | 10.13 / 14.92 |
| 64 | 1,024 | 8 | 0.07 / 29.89 (18.06–33.47) | 29.90 | 136.87 | 67.55 | 75 | 74 / 23 | 10.12 / 14.84 |
| 64 | 1,024 | 32 | 0.03 / 24.72 (23.32–26.82) | 24.72 | 109.49 | 68.58 | 96 | 41 / 11 | 10.20 / 14.99 |

#### Long polling

| Tasks | Posts | Budget | Slowest idle / burst ms | Silence ms | Last observed ms | Listener CPU ms | First depth | Beats / checks | RSS change / peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 1,024 | 0 | 4.43 / 39.86 (38.04–73.54) | 37.89 | 38.09 | 37.03 | 1024 | 1 / 1 | 10.09 / 14.96 |
| 64 | 1,024 | 8 | 3.65 / 11.64 (11.55–14.93) | 11.64 | 85.22 | 47.18 | 56 | 16 / 23 | 10.10 / 14.96 |
| 64 | 1,024 | 32 | 3.97 / 24.96 (12.86–201.88) | 24.80 | 98.99 | 57.79 | 224 | 7 / 9 | 10.01 / 14.87 |

Costs differ between the two sets. Compare budgets within each set
because runtime settings and host load both changed. The extra repeat
still shows the trade-off. For example,
with eight posts per turn the largest long-poll burst took 85.22 ms
through the last observation versus 38.09 ms with the default. Median
listener CPU rose from 37.03 to 47.18 ms. With a budget of 32, one
ordinary long-poll trial took 201.88 ms for its worst heartbeat.
The loop makes no deadline guarantee.

A post budget never preempts a channel callback, changes admission limits or
splits one post across turns. A small budget can let new producers fill
the feed faster than the listener empties it. After capture loses an item,
the broker reports the losses after the admitted prefix and before any
future post. Ordered gap and refill tests are in
[the native suite](../../../pkg/pubsub/batch_tests.blood).

### Stopping during the burst

With a one-post budget, separate checks requested shutdown after
observing 25 and 67 of 1,024 posts in the last inbox. Both processes
exited successfully after verifying every inbox. These figures record
the last observed depth before each signal. The listener can make
additional progress before it receives the signal. The pilot binary
finished the entire burst before the first observation, so it failed
this partial-progress check as expected.
[A native test](../../../pkg/channels/batch_feed_tests.blood)
exercises the final turn with a known backlog and an extra arrival.

## Reproduction

The listener and driver shared CPU 1 on Linux. Other applications shared
the host and the CPU quota. Each counter below sums trial deltas.
Throttling is measured for the cgroup and can include unrelated jobs.
Stolen ticks indicate time the guest CPU was unavailable. Short trials
can finish within one tick. Re-run on a dedicated host before choosing
a budget for an application.

| Raw report | Rounds | Trials | Throttles | Stolen / total ticks |
| --- | ---: | ---: | ---: | ---: |
| [pilot-ws](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/89ad724/pilot-ws.json) | 5 | 25 | 10 | 95 / 177 |
| [pilot-poll](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/89ad724/pilot-poll.json) | 3 | 15 | 9 | 36 / 80 |
| [matrix-ws](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/89ad724/matrix-ws.json) | 9 | 135 | 109 | 543 / 1127 |
| [matrix-poll](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/89ad724/matrix-poll.json) | 6 | 90 | 37 | 296 / 576 |
| [default-ws](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/89ad724/default-ws.json) | 3 | 45 | 11 | 75 / 149 |
| [default-poll](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/89ad724/default-poll.json) | 3 | 45 | 7 | 71 / 134 |

Both releases used Blood 0.0.25 (`e480e909`). The trial source was
`9ebff6a8f5db0786dd5415c70225b966c1882e54`, producing SHA-256
`0e4ecaf095f6f214f8c4e9ea6d8e7eeee0135eaa211e7798477809b27b1d564d`. The comparison used
`89ad7249a629d34a92bffcad7695ac6a46275264`, producing
`f0454b18f9c4aa377c62ba8c6dd70a684378864c0c763479e60ca18f7b79d42c`.

The hashes identify the measured branch. On a branch with cherry-picked
changes, find the corresponding entries by subject, earlier change first.
Other commits can affect timings and binary hashes.

```sh
git log -1 --format=%H --fixed-strings --grep='Measure heartbeats while a channel posts to task subscribers'
git log -1 --format=%H --fixed-strings --grep='Let task broadcasts yield between bounded batches on the socket owner'
```

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
# Build this on the fixture revision
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-burst
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-burst --rounds 5 >build/pilot-ws.json
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-burst --rounds 3 --poll >build/pilot-poll.json

# Switch to the comparison revision
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-feed-batch
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-feed-batch --rounds 9 >build/matrix-ws.json
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-feed-batch --rounds 6 --poll >build/matrix-poll.json
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-feed-batch --shutdown
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-feed-batch --shutdown --poll
unset BLOOD_RT_LOCKDEP
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-feed-batch --rounds 3 >build/default-ws.json
taskset -c 1 python3 tests/cluster/feed_fairness.py build/publisher-feed-batch --rounds 3 --poll >build/default-poll.json
for report in build/pilot-*.json build/matrix-*.json build/default-*.json
do
    python3 tests/cluster/feed_fairness.py --check "$report"
done
```
