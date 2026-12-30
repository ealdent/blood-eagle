# Borrow a shared event while preparing private deliveries

The [chat example](../../../examples/cluster_chat/#subscriber-preferences)
can send each reader a different message. Its outgoing callback used to
clone the decoded JSON and the reader's name into an owned structure
before encoding it. The new [writer](../../../examples/cluster_chat/delivery.blood)
borrows both until the synchronous JSON write finishes. Each reader
still owns a separate private packet. The wire format and the common
broadcast remain unchanged.

This optimization applies to the example's opted-in `private` deliveries.
Applications can borrow fields this way when they must wrap a shared
JSON object inside a per-user reply. The framework's ordinary forward
path encodes one common packet. That remains cheaper when readers can
receive the same event.

## One event to 64 readers

Each reader has a 31- or 32-byte public name. Every measured iteration
publishes the same nested object and drains all 64 private replies.
The 64 encoded V2 text messages together total 13,238 bytes. The fixture
measures work on the hub without network framing, TLS, compression or
socket writes. Both binaries returned the same byte count in every
process. A [native test](../../../examples/cluster_chat/delivery_tests.blood)
also checks exact bytes, escaping, nested values and decoding against a
typed owned equivalent.

| Cost per publication | Owned fields | Borrowed fields |
|---|---:|---:|
| Allocations | 646 | 134 |
| Cumulative heap bytes | 92,200 | 38,952 |
| Runtime buffer copies | 320 | 0 |
| Process CPU, µs | 135.58 | 78.45 |
| Elapsed, µs | 138.11 | 74.78 |

Every run avoided 512 allocations (79.3%) and 53,248 cumulative heap
bytes (57.8%) per publication. The counts include all private enqueues
and reads. Cumulative bytes measure allocation traffic. This fixture
does not measure peak or retained memory. The buffer counter omits
writes performed while encoding the output.

We ran eight pairs of fresh processes, alternating which build ran
first. Each process ran four warmup batches and 20 measured batches
with 128 publications in each. CPU time covers startup, setup, all
3,072 publications and exit. The elapsed measurement takes the median
of the 20 timed batch averages. Both columns report medians across
the eight processes for that build.

The borrowed version used less CPU in all eight pairs. The median
saving was 60.51 µs, with a range of 44.64 to 76.42 µs per publication.
Other builds shared the host. Linux attributed 290 of 746 ticks
on CPU 1 to steal time and recorded 75 throttled cgroup periods.
Elapsed time includes scheduling delays.

[Raw paired measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3eb734a/pairs.json) ·
[Benchmark](../../../examples/cluster_chat/bench_chapter.blood) ·
[Runner](../../../tests/cluster/chapter_runner.blood) ·
[Verifier](../../../tests/cluster/chapter_pairs.py)

The [earlier comparison](../149d704/) measured forwards. A separate
trial borrowed the preference and checked for a normal reader before
checking the event. Its paired CPU samples showed both gains and losses,
so we kept the event check first. Here the savings come from avoiding
copies when a reader requires a private replacement.

## Forwarding controls

The same releases ran another eight pairs for each of two control
cases. Each batch had 1,024 publications of an empty JSON object.
The first case skipped per-reader callbacks. In the second, all 64
callbacks returned `Forward`. Both cases and both builds used 64
allocations, 4,168 cumulative heap bytes and 63 counted buffer copies
per publication.

| Process CPU per publication, µs | Before | After | Median paired change | Range of changes |
|---|---:|---:|---:|---:|
| Plain | 13.28 | 14.75 | +1.55 | -11.55 to +10.94 |
| Callback forwards | 21.59 | 23.35 | +1.93 | -6.80 to +17.92 |

The range spans gains and losses in both controls. CPU 1 reported
888 stolen ticks out of 1,986. The cgroup hit its quota in
181 periods during these control runs. Treat the latency and
CPU numbers here as observations on this busy host. The repeatable
benefit is lower allocation for private JSON replacements.

[Raw forwarding controls](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3eb734a/ordinary.json)

## Reproduce

Blood 0.0.25 on Linux, CPU 1. Choose an available CPU on your machine.
The compared app sources used `d90335c1` and that same revision with
the new delivery callback. Both use the same benchmark and runner.
Use a checkout with both commits in its history.
The script checks each process's total encoded bytes and rejects
extra allocations, allocated bytes or buffer copies.

```sh
set -eu
base=$(git log -1 --format=%H --grep='^Publish from an owner feed with channel termination and recovery$')
changed=$(git log -1 --format=%H --grep='^Borrow shared JSON while encoding per-reader private messages$')
test -n "$base" && test -n "$changed" || exit 1
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
root=$(mktemp -d "$PWD/build/addressed.XXXXXX")
for variant in before after; do
  mkdir "$root/$variant"
  git archive "$base" | tar -C "$root/$variant" -xf -
  app="$root/$variant/examples/cluster_chat"
  git show "$changed:tests/cluster/chapter_runner.blood" > "$app/chapter_runner.blood"
  git show "$changed:examples/cluster_chat/bench_chapter.blood" > "$app/bench_chapter.blood"
  if test "$variant" = after; then
    git show "$changed:examples/cluster_chat/delivery.blood" > "$app/delivery.blood"
  fi
  sed -i '/^pub fn main(/,$d' "$app/main.blood"
  (cd "$root/$variant" && taskset -c 1 blood build cluster_chat.main --release --frozen -o "../$variant-chat")
done
taskset -c 1 python3 tests/cluster/chapter_pairs.py --addressed \
  "$root/before-chat" "$root/after-chat" > "$root/pairs.json"
python3 tests/cluster/chapter_pairs.py --check "$root/pairs.json"
taskset -c 1 python3 tests/cluster/chapter_pairs.py \
  "$root/before-chat" "$root/after-chat" > "$root/ordinary.json"
python3 tests/cluster/chapter_pairs.py --check "$root/ordinary.json"
```
