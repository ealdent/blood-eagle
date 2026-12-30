# The cost of ending one subscriber's channel

A [subscriber's callback](../../../pkg/channels/#end-one-channel-from-a-broadcast)
can close or restart just that membership. An ordinary 64-reader
broadcast still used **64 allocations and 4,168 cumulative heap bytes**
with both the plain path and all readers intercepting the event.
This count includes pulling every packet out as an owned value with
`Hub.pop`. Network transports can borrow the common packet.

[Fixture](../../../examples/cluster_chat/bench_chapter.blood) ·
[Earlier build](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/149d704/before.json) · [With outgoing decisions](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/149d704/after.json)

## Measured owner work

Each case has 64 connections to `room:books` and uses the example's real
join and delivery callbacks. The readers observe an empty Presence list
and never add their own devices. The common case sends a `message`
containing `{}` and drains every mailbox. Interception adds the lookup
of a reader preference and forwards the same event.

The last case sends `chapter_end` instead. Eight readers close, eight
request recovery and 48 receive the common broadcast. The fixture
consumes all 64 packets, submits 16 replacement joins and consumes their
replies and empty Presence snapshots before the next step. Every new
join goes through normal authorization. No timer or client retry runs
inside that measurement.

| Readers | Build | Median µs | p95 µs | Allocations | Heap bytes | Buffer copies |
|---|---|---:|---:|---:|---:|---:|
| Plain | Before | 8.78 | 28.42 | 64 | 4,168 | 63 |
| Plain | After | 8.90 | 20.91 | 64 | 4,168 | 63 |
| All intercept | Before | 11.97 | 117.53 | 64 | 4,168 | 63 |
| All intercept | After | 14.99 | 25.37 | 64 | 4,168 | 63 |
| 16 close or restart, then join again | After | 73.79 | 101.72 | 411 | 55,328 | 143 |

Both builds used 15 timed batches per case. Times summarize the
batch averages per iteration. At this sample count p95 is the slowest
batch average. These times include any scheduling delays. The cumulative
heap counts cover the owner thread. Other builds were active on this host.
The timings indicate the scale of work and cannot reliably identify a
small speed change. The [worker tests](../../../pkg/channels/workers/stop_tests.blood)
exercise cancellation during a stop. The [browser test](../../../tests/chat/cluster_client.mjs)
exercises real transport lifetimes and Presence convergence across owners.

## Reproduce

Use Linux on x86-64 and Blood 0.0.25. The development builds used
`77044fd3` and `149d7049` with the same fixture added. Find the equivalent
commit after integration using its subject. Both original processes
used logical CPU 1. Choose an available CPU on your machine.

```sh
revision=$(git log -1 --format=%H --grep='^Let outgoing policies close or restart a single destination channel$')
fixture=$(git log -1 --format=%H --grep='^Repeat successful chapter deliveries with fixed batches and process CPU counters$')
test -n "$revision" && test -n "$fixture" || exit 1
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
root=$(mktemp -d "$PWD/build/chapter.XXXXXX")
for variant in before after; do
  source_revision=$revision
  filter=chapter_
  if test "$variant" = before; then
    source_revision="$revision^"
    filter=chapter_send
  fi
  mkdir "$root/$variant"
  git archive "$source_revision" | tar -C "$root/$variant" -xf -
  git show "$fixture:examples/cluster_chat/bench_chapter.blood" > "$root/$variant/examples/cluster_chat/bench_chapter.blood"
  (
    cd "$root/$variant"
    taskset -c 1 blood bench examples/cluster_chat -k "$filter" --frozen --samples 15 --warmup-ms 80 --min-ms 80 --json
  ) > "build/chapter-$variant.json"
done
```

## Fixed work and alternating builds

The all-intercept median in the first run rose by 3.02 µs. Its earlier
build also had one batch averaging 117.53 µs per publication. To check
the result with equal work, we ran eight pairs of release processes per
case. Both use [the same runner](../../../tests/cluster/chapter_runner.blood)
on CPU 1 and alternate which build runs first. The second release at `d90335c1`
includes the follow-up sender exclusion API and uses ordinary
`Hub.publish` throughout.

| Readers | Time | Before | After | Paired change | Paired range |
|---|---|---:|---:|---:|---:|
| Plain | Process CPU | 8.84 | 8.65 | −0.03 | −0.70 to +0.73 |
| Plain | Elapsed | 8.39 | 8.13 | −0.22 | −0.98 to +0.58 |
| All intercept | Process CPU | 13.93 | 14.63 | +1.04 | −0.67 to +2.68 |
| All intercept | Elapsed | 13.55 | 14.14 | +0.77 | −0.72 to +1.71 |

Each cell reports µs per publication. The process figure divides user
plus system CPU time by 24,576 publications. It includes startup, four
warmup batches, 20 measured batches and final reporting. Elapsed time
uses only those 20 batches, with 1,024 publications per batch. We take
the median of each process's batch averages, then the median across
processes. A paired change subtracts the earlier process in that pair
from the newer one. Both builds drained exactly the same bytes.

The plain path showed little change. The all-intercept case used more
CPU in seven of eight pairs. The example now branches on the event as
well as a reader's preference. The comparison includes that callback
and delivery through the owner. The host reported 192 stolen ticks
out of 929 on CPU 1 and two throttled cgroup periods. Other builds
were active on separate cores. Do not read the elapsed ranges as a
bound on network latency.

[Full paired data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/149d704/pairs.json) ·
[Runner and checks](../../../tests/cluster/chapter_pairs.py)

To reproduce, use the checkout with the paired runner present. Both
archives receive the same benchmark and listener replacement.

```sh
set -eu
first=$(git log -1 --format=%H --grep='^Let outgoing policies close or restart a single destination channel$')
last=$(git log -1 --format=%H --grep='^Publish from an owner feed with channel termination and recovery$')
fixture=$(git log -1 --format=%H --grep='^Repeat successful chapter deliveries with fixed batches and process CPU counters$')
test -n "$first" && test -n "$last" && test -n "$fixture" || exit 1
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
root=$(mktemp -d "$PWD/build/chapter-pair.XXXXXX")
for variant in before after; do
  source_revision=$last
  if test "$variant" = before; then source_revision="$first^"; fi
  mkdir "$root/$variant"
  git archive "$source_revision" | tar -C "$root/$variant" -xf -
  app="$root/$variant/examples/cluster_chat"
  git show "$fixture:tests/cluster/chapter_runner.blood" > "$app/chapter_runner.blood"
  git show "$fixture:examples/cluster_chat/bench_chapter.blood" > "$app/bench_chapter.blood"
  sed -i '/^pub fn main(/,$d' "$app/main.blood"
  (cd "$root/$variant" && taskset -c 1 blood build cluster_chat.main --release --frozen -o "../$variant-chat")
done
taskset -c 1 python3 tests/cluster/chapter_pairs.py \
  "$root/before-chat" "$root/after-chat" > "$root/pairs.json"
python3 tests/cluster/chapter_pairs.py --check "$root/pairs.json"
```
