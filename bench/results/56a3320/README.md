# Successful broadcasts with receiver recovery enabled

The receiving owner can now [end a channel](../../../pkg/channels/cluster/#channel-recovery)
when its serializer cannot encode a peer broadcast. Existing applications
keep their default failure handling. On a successful publication the
receiver took **56.92 µs of CPU before the change, 56.28 µs with the
default policy and 58.66 µs with recovery enabled**. Variation across runs
was larger than the differences. These measurements leave the direction
and size of any small overhead uncertain.

## What the comparison covers

The [driver](../../../tests/cluster/recovery_bench.py) compares two release
builds of the [cluster example](../../../examples/cluster_chat/). The
earlier build has the same example settings. Both builds use direct
loopback links. The example enables legacy JSON and its rejoin policy on
both processes only for the third case. All readers use Phoenix V2 JSON,
so each case sends identical successful traffic. No channel has to rejoin
during the timing run. The release binary grew by 16,384 bytes, from
3,197,336 to 3,213,720 on this host.

Six readers connect to each process by WebSocket. After 12 warmups,
one reader publishes a JSON object with 1,024 bytes of text and two
tags. The [scaling fixture](../../../tests/cluster/scaling.py) waits for
the reply and checks that all twelve readers got the full object before
sending the next message. Wall time includes Python client work.
Per-process CPU is Linux main thread scheduled time divided by the
number of timed publications. Its window includes one trailing control
broadcast. Timing excludes setup, join and teardown.

The [main run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/56a3320/ordered.json) uses all six orders of the three cases,
2,000 publications per case per order. Each row reports medians of six
runs. Brackets show the lowest and highest value across those runs.

| Case | Receiver CPU, µs | Sender CPU, µs | Wall p50, µs | Wall p95, µs |
| --- | ---: | ---: | ---: | ---: |
| Earlier build | 56.92 [49.20, 81.36] | 83.41 [68.40, 162.97] | 317.86 [261.48, 374.09] | 652.35 [555.35, 856.60] |
| Default | 56.28 [42.78, 80.78] | 85.55 [53.83, 135.25] | 332.78 [235.98, 343.68] | 671.92 [505.16, 943.06] |
| Recovery enabled | 58.66 [46.14, 87.70] | 82.48 [60.32, 144.09] | 311.22 [258.57, 373.10] | 654.60 [543.49, 933.18] |

The [pilot](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/56a3320/pilot.json) used four orders and 1,000 publications per
case per order. It produced 57.12, 57.45 and 56.66 µs of receiver CPU
respectively. Both schedules and every sample are retained. Comparing
within each of the six main orders, the default build used less receiver
CPU than the earlier build in four. Recovery enabled used less in two.

Both servers and the driver shared logical CPU 1 on x86-64 Linux.
The host had five virtual CPUs, a four-CPU quota and concurrent builds.
The CPU group recorded 18 throttled periods across the first six runs
of the main schedule and none during the rest or the pilot. Those
counters cover the entire group during each test, including setup.
There was no queue of concurrent publications. The experiment does
not measure saturation, recovery latency or rejoin storms.

## Repeat with fewer competing builds

A [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/56a3320/repeat.json) used the same executables, six orders, 36,000
publications and CPU placement. One other Blood process was on CPU 0 at
both boundaries. The [host counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/56a3320/host.txt) show zero throttled
periods out of 162. Linux still reported 259 of 1,624 CPU 1 ticks
as steal time while the host served other work.

| Case | Receiver CPU, µs | Sender CPU, µs | Wall p50, µs | Wall p95, µs |
| --- | ---: | ---: | ---: | ---: |
| Earlier build | 52.36 [48.10, 83.56] | 70.15 [66.17, 85.78] | 284.17 [273.45, 334.99] | 635.79 [604.25, 709.91] |
| Default | 54.65 [43.82, 61.45] | 79.79 [60.90, 96.05] | 316.96 [247.66, 341.06] | 680.32 [548.30, 759.22] |
| Recovery enabled | 55.05 [49.53, 65.39] | 77.43 [73.29, 92.96] | 292.52 [278.52, 352.68] | 697.52 [654.02, 798.37] |

Pairing each run with the earlier build in its own order, the median
receiver CPU change was −0.22 µs for the default and +2.97 µs with
recovery enabled. Three of six default runs and two of six opt-in runs
used less receiver CPU than the earlier build. The paired median change
in wall p50 was +4.58 µs and +9.85 µs respectively. Even the quieter
repeat leaves considerable run-to-run variation.

## Failure and allocation checks

The [native test](../../../pkg/channels/peer_recovery_tests.blood) compared
the pure and handler-aware paths in the same binary after warmup. The
cumulative heap bytes for a successful delivery to 32 readers using an
application serializer were identical. Their mailboxes retained one
packet. Once encoding failed, the owner removed each affected membership
once and preserved deliveries to healthy readers. Ending the memberships
requires temporary storage proportional to the number of failures.

The [browser check](../../../tests/cluster/browser.py) mixed Phoenix 1.2.1
and 1.8.19 WebSocket and long-poll clients. On the earlier build the legacy
readers stayed joined despite the receiving owner requesting rejoin. The
test timed out waiting for recovery. With the change, both policies passed
on plain and authenticated peer links. Only the affected channel rejoined.
Both modern readers received the exact 8 KiB binary payload. All clients
agreed on the final Presence references.

## Reproduce

Use Linux and Blood 0.0.25. The measured source commits on the development
branch were `a0f99461` and `56a33208`. To pick the equivalent change after
integration, find the commit by subject and use its parent as the baseline.
The JSON files include SHA-256 hashes of the measured binaries. Choose a
logical CPU available on your host.

```sh
revision=$(git log -1 --format=%H --grep='^Honor receiver channel recovery on failed peer broadcasts$')
test -n "$revision" || exit 1
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
root=$(mktemp -d "$PWD/build/receiver.XXXXXX")
for variant in before after; do
  source_revision=$revision
  if test "$variant" = before; then source_revision="$revision^"; fi
  mkdir "$root/$variant"
  git archive "$source_revision" | tar -C "$root/$variant" -xf -
  git show "$revision:examples/cluster_chat/main.blood" > "$root/$variant/examples/cluster_chat/main.blood"
  (cd "$root/$variant" && taskset -c 1 blood build cluster_chat.main --release --frozen -o ./example)
done
taskset -c 1 python3 tests/cluster/recovery_bench.py "$root/before/example" "$root/after/example" --pilot > build/pilot.json
taskset -c 1 python3 tests/cluster/recovery_bench.py "$root/before/example" "$root/after/example" > build/ordered.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 tests/cluster/recovery_bench.py --check bench/results/56a3320/pilot.json
python3 tests/cluster/recovery_bench.py --check bench/results/56a3320/ordered.json
python3 tests/cluster/recovery_bench.py --check bench/results/56a3320/repeat.json
blood test pkg/channels --engine native --frozen -k recovery
```

For browser dependencies and commands, see the
[example](../../../examples/cluster_chat/#legacy-clients-on-a-receiving-node).
