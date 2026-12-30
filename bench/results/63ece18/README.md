# Memory after a room empties out

Rebuilding large subscriber tables cut median resident memory growth
from **73.10 MiB to 8.16 MiB** across 128 rooms. The cost falls on
one departure per room. The transition from 33 devices to 32 took
**2.184 µs before compaction and 45.832 µs with it** at the median.

Compaction change · Parent · [Release samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/63ece18/full.json) · [Executable hashes and host counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/63ece18/runs.txt)

## What stayed live

The [fixture](../../../examples/cluster_chat/room_profile.blood) fills
one room at a time with 1,024 distinct devices. Each has a public reader
key and a Presence reference. Each join and leave updates the local
tracker and its PubSub index, then applies the change to one replica
in the same process.

Eight devices stay in each room while the next one fills. At peak
the tracker holds 2,040 devices, including 1,016 from the first 127
rooms. The final sample keeps 1,024 active devices on each owner.
After sampling, the program verifies the surviving keys, references and
order on both sides of every room.

One thread runs 131,072 joins and 130,048 leaves in sequence. The
driver sets `BLOOD_THREADS=2` in each child and runs one child at a time.
The fixture has no concurrent client traffic, background replication or
network I/O. It measures the cost of updating in-memory state. Other
work on the same owner can wait through the longer departure. The
profile cannot predict client latency.

## Full application builds

The [driver](../../../tests/cluster/room_profile.py) ran 12 pairs of fresh
processes, reversing the order after each pair. Each row shows medians
across processes except for departure times, which use nearest ranks
over the 1,536 timed transitions per build. All allocation counts and
byte totals were identical across processes for a given build.

| Measured value | Parent | With compaction |
| --- | ---: | ---: |
| RSS growth, MiB | 73.10 | 8.16 |
| Peak RSS, MiB | 74.89 | 9.92 |
| Cumulative heap bytes | 687,955,728 | 692,550,416 |
| Heap allocations | 2,888,538 | 2,890,714 |
| Time across all changes, ms | 333.07 | 283.87 |
| Process CPU time, ms | 340.76 | 287.76 |
| Paired changes per second | 784,559 | 919,889 |
| 33 to 32 devices, p50, µs | 2.184 | 45.832 |
| 33 to 32 devices, p95, µs | 2.652 | 145.986 |
| Share of elapsed time in those 128 departures | 0.11% | 2.99% |

The [heap counters](https://github.com/anomalyco/blood/blob/v0.0.25/std/perf.blood#L9-L13)
count everything allocated on the measuring thread during the 261,120
changes, including memory later released. Compaction added **2,176
allocations and 4,594,688 bytes** across the run. That averages 17 extra
allocations and 35,896 extra bytes per room. The resident set size (RSS)
measures the process, including allocator reuse and startup. Growth is
the final reading minus the reading before setup. Peak RSS is the
process high-water mark through that last sample.

The 128 departures that trigger compaction account for 0.049% of
the changes. Their median share of elapsed time rose from 0.11% to
2.99%. Across the entire run, the new build finished sooner in nine of
12 pairs. Process CPU time includes startup, the final checks and
writing the report. The timer for the changes excludes those costs.

Both builds and the driver ran on logical CPU 1 of a shared Linux host
with five virtual CPUs, a four-CPU quota and 16 GiB of memory. The
group saw no quota throttling in 91 scheduling periods during the full
run. Linux still recorded 192 of 910 CPU 1 ticks as steal time, when
the host was servicing other work. Elapsed times ranged from 304 to
712 ms for the parent and 247 to 510 ms with compaction. Treat the
timings as measurements on this host. The RSS ranges were much tighter,
72.97–73.16 MiB and 8.09–8.23 MiB respectively.

## Why a drop to 32 costs more

The [PubSub index](../../../pkg/pubsub/membership.blood) replaces a
topic's subscriber set when the set has at least 512 hash slots and
falls to 32 IDs. The [Presence tables](../../../pkg/presence/room.blood)
on each owner also shrink at 32 or fewer surviving rows if they have
at least 512 slots. Each table moves at most 32 entries in dense order
and reserves space for 64. The Presence tables drop their key filters
until the room reaches 64 devices. A
[replica](../../../pkg/presence/replica.blood) uses the final size of
each diff, so replacing many devices at once can skip a rebuild.

All three rebuilds coincide in the timed departure here. Smaller tables
skip them. Going back and forth between 32 and 33 devices reuses the new
storage. A room that regrows to its old peak will have to allocate again.
Rooms that stay above 32 keep their larger tables. The
[subscription tests](../../../pkg/pubsub/membership_tests.blood) check
order and repeated churn. The [Presence tests](../../../pkg/presence/room_tests.blood)
check metadata, replacement and rejoining from multiple snapshot pages.
All 81 native PubSub and Presence tests passed at the measured revision.

## Earlier runs

The [original samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/63ece18/recovered.json) and the [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/63ece18/replay.json)
each used three alternating pairs of the same two release binaries.
Those binaries used a smaller entry point that called the fixture
directly. Their workspaces contained only PubSub, Presence and the
profile. The 35 package source files in each workspace matched the
respective revision byte for byte. The fixture matched in both. All
15 changed files in the recovered checkout matched the published change.

| Run | RSS growth before → after | 33 to 32, p50 before → after | 33 to 32, p95 before → after |
| --- | ---: | ---: | ---: |
| Original | 74.25 → 7.29 MiB | 3.384 → 91.523 µs | 5.470 → 4,893.262 µs |
| Same binaries on CPU 1 | 74.27 → 7.29 MiB | 3.598 → 77.360 µs | 4.237 → 197.687 µs |

The original host's CPU quota throttled the group in 325 of the 328
scheduling periods around the run. The repeat saw zero throttled periods
out of 34. Both produced exactly the same cumulative allocation counts
and byte totals as the full builds. Keep the timing samples separate.
Elapsed times include scheduler delays. The 4.89 ms p95 under load
cannot isolate the cost of rebuilding the tables.

## Reproduce

Use Linux, Python 3 and [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25).
Run from the repository root with the two commits available. Select
another allowed CPU if CPU 1 is unavailable. The only baseline changes
are the new fixture and its one-line entry point.

```sh
set -eu
mkdir -p build
dir=$(mktemp -d build/quiet-rooms.XXXXXXXX)
revision=63ece187679efd02fae7fc4d6f7c6fb236a02783
mkdir "$dir/before" "$dir/after"
git archive "$revision^" | tar -xf - -C "$dir/before"
git archive "$revision" | tar -xf - -C "$dir/after"
git archive "$revision" examples/cluster_chat/main.blood \
  examples/cluster_chat/room_profile.blood | tar -xf - -C "$dir/before"
export BLOOD_THREADS=1
for build in before after
do
  (cd "$dir/$build" && taskset -c 1 blood build cluster_chat.main --release -o "../profile-$build")
done
taskset -c 1 python3 "$dir/after/tests/cluster/room_profile.py" \
  "$dir/profile-after" --baseline "$dir/profile-before" --rounds 12 > "$dir/full.json"
python3 bench/results/63ece18/summarize.py "$dir/full.json"
(cd "$dir/after" && taskset -c 1 blood test pkg/pubsub pkg/presence --engine native)
```

Run `python3 bench/raw.py fetch` from the repository root, then run
[summarize.py](summarize.py) without arguments to verify the archived
summaries and print the ranges for all three runs.
