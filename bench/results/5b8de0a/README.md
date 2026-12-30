# Storage used between public broadcasts and task consumers

A socket owner can copy public posts into its bounded application feed.
When routing them to server tasks, the previous broker copied the body
again under the routing lock. A single reader received this second
buffer directly. Multiple eligible readers shared the second buffer
for larger posts.

The [broker](../../../pkg/pubsub/broker.blood) now takes ownership of
the staged message. It can move that body into one inbox or into the
shared handle used by multiple consumers. A standalone task can also
choose `publish_owned` to give up its buffer. Ordinary borrowed
publication remains available, with the same accounting. A supplied
buffer with spare capacity takes the borrowed path. Small posts therefore
cannot leave oversized production buffers sitting in an inbox.

## Capture, fan-out and inspect

The [fixture](../../../examples/publisher_chat/bench_inbox.blood)
captures one binary post, collects the feed and reads every receiver
with `with_delivery`. Each consumer checks the body length and last
byte. The final two cases use a borrowed publication, bypassing feed
capture. All task inboxes and subscriptions already exist when timing
starts. The measurements include the initial copy into the feed.

[Earlier](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5b8de0a/before.json) and [revised](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5b8de0a/after.json) allocation columns show
mean allocation count and heap bytes per iteration. Timings are median
and p95 microseconds per iteration over 11 Blood samples.

| Body | Readers | Earlier allocations / bytes | Revised allocations / bytes | Earlier time | Revised time |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16 B | 1 | 2 / 64 | 1 / 32 | 2.12 / 21.59 | 2.44 / 4.21 |
| 16 B | 16 | 17 / 544 | 17 / 544 | 26.43 / 48.00 | 14.53 / 324.01 |
| 16 KiB | 1 | 2 / 32,784 | 1 / 16,392 | 2.02 / 29.25 | 1.19 / 167.71 |
| 16 KiB | 16 | 3 / 32,904 | 2 / 16,512 | 13.09 / 766.73 | 29.45 / 54.32 |
| 512 KiB | 1 | 2 / 1,048,592 | 1 / 524,296 | 37.64 / 937.75 | 30.03 / 176.70 |
| 512 KiB | 16 | 3 / 1,048,712 | 2 / 524,416 | 45.24 / 3,166.19 | 53.85 / 702.33 |
| 16 KiB borrowed | 1 | 1 / 16,392 | 1 / 16,392 | 3.65 / 5.43 | 2.67 / 5.13 |
| 16 KiB borrowed | 16 | 2 / 16,512 | 2 / 16,512 | 25.74 / 330.86 | 29.90 / 177.20 |

The broker saves one body allocation for both large message sizes,
regardless of reader count. The copy counter falls from one to zero
on these paths. The initial write still copies the producer's bytes
into the feed. Borrowed cases and 16-byte posts to 16 readers retain
their previous allocation counts and bytes.

Some median times rose, including 13.09 to 29.45 µs for a 16 KiB
post to 16 readers. These were separate builds and runs on a busy
shared host. The earlier 16 KiB post appeared faster than the borrowed
control which skipped feed capture. In the 512 KiB case with 16 readers
the harness calibrated one iteration per sample earlier and 32 in the
revised run. The median rose while the minimum fell from 40.20 to
26.23 µs. With 11 samples p95 is the slowest sample in each series.
These runs establish the allocation savings and leave the latency
impact unresolved.

Each recipient still pays the full logical size of the post against
its own inbox limits. Short posts to several recipients keep independent
storage. A receiver requesting mutable ownership instead of using the
read callback may have to copy a shared message. The [native checks](../../../pkg/pubsub/transfer_tests.blood)
cover sender exclusion, backpressure, gaps, remote origin, the 256-byte
sharing threshold and independent mutation.

These fixtures measure the local broker and synchronous inspection
under load on one shared CPU. They do not include HTTP parsing,
transport encoding, remote link delay or task scheduling. The allocation
counters provide the clearest evidence for the storage change.

## Reproduction

Build at `dc7a7d571c1a76b5fda4a18427e1f86cbf99071b` and then
`5b8de0a2bdaa6f30742b8c881461b521485ddb27`. Both runs used Blood
0.0.25 with store vintage `e480e909`, CPU 1 and two runtime threads.

The hashes identify the measured branch. On a branch with cherry-picked
changes, find the corresponding entries by subject, earlier change first.
Other commits can affect timings and binary hashes.

```sh
git log -1 --format=%H --fixed-strings --grep='Measure application feed capture and task inbox traffic'
git log -1 --format=%H --fixed-strings --grep='Move captured broadcasts directly into eligible task inboxes'
```

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
# Earlier checkout, save before.json
taskset -c 1 blood bench examples/publisher_chat -k task_feed_ --samples 11 \
  --warmup-ms 20 --min-ms 12 --frozen --json >build/before.json
# Revised checkout
taskset -c 1 blood bench examples/publisher_chat -k task_feed_ --samples 11 \
  --warmup-ms 20 --min-ms 12 --frozen --json >build/after.json
python3 tests/cluster/feed_allocations.py build/after.json --earlier build/before.json
```
