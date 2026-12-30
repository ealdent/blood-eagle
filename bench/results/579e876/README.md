# When the reference is the only Presence field

When a device joins without application metadata, Presence now stores its
reference inline. The tracker and replicas still return ordinary maps and
the same Phoenix JSON. This keeps a large room from retaining and later
freeing thousands of one-field maps.

With 128 rooms peaking at 1,024 devices, median resident memory growth
fell from **8.28 to 5.22 MiB**. The median pause on the drop from 33 to
32 devices fell from **43.06 to 7.21 µs**.
For each room we took the slowest departure between 80 and 16 remaining
devices. The median of those times fell from **43.66 to 7.47 µs**.

**The benefit is specific to records without application fields.** The
status workload kept its maps and allocated 0.72% more bytes overall.
Some long-tail measurements worsened. At the 1,024-device peak with
bare references, the p95 of each room’s longest departure across the
entire drain rose from 358.14 to 399.17 µs.

## Which operation pays

The [tracker](../../../pkg/presence/tracker.blood) generates a reference
and emits the join. A [replica](../../../pkg/presence/replica.blood)
validates that join before taking the reference out of an otherwise empty
map. Each owner keeps just the [reference](../../../pkg/presence/device_fields.blood)
until it needs to return a map. Writing state or a snapshot to JSON
takes the reference directly. In these two builds, a metadata update
adds a previous reference and uses a full map. A later change also
stores that pair inline for local updates without application fields.
The departure profile never updates a device.

On the next departure, from 32 to 31, the paired allocation count rose
from 6 to 11 and the allocated bytes from 1,464 to 1,760 at the median.
Local work at 31 took 0.336 → 0.377 µs at p50. Applying the diff on the
replica took 0.544 → 0.308 µs. The caller now pays for one small map
when it asks for the leave diff. A caller that only needs to release a
local device can use `forget`. The full run below includes the map
allocations saved on joins.

| 1,024-device peak, 128 rooms | Existing maps | Inline references |
| --- | ---: | ---: |
| Cumulative heap bytes | 692,550,416 | 570,473,232 |
| Allocations | 2,890,714 | 2,885,594 |
| RSS growth, MiB | 8.28 | 5.22 |
| Peak RSS, MiB | 10.30 | 7.22 |
| Elapsed time for joins and departures, ms | 275.62 | 229.57 |
| Process CPU, ms | 280.36 | 235.64 |
| Leave to 32, local p50, µs | 36.65 | 3.72 |
| Leave to 32, replica p50, µs | 6.25 | 3.51 |
| Leave to 32, paired p95, µs | 126.92 | 64.95 |
| Sum of 65 paired departures per room, p50, µs | 88.95 | 42.81 |

## Looking beyond one transition

In a separate trial, moving local records directly into the replacement
table removed a temporary vector. The pause still grew with the original
room size. We kept the original transfer order and reduced the number of
maps retained while the room is full.

The [compaction policy](../63ece18/) still rebuilds large tables
at 32 survivors and reserves room for 64 in dense device order. The new
[fixture](../../../examples/cluster_chat/room_window.blood) times every
departure from peak to eight survivors and records both owners separately.
It retains every observation from 80 through 16 survivors. This catches
a change that only moves work to the preceding or following departure.
At a peak of 1,024, 32 survivors still had the longest median within
this range in both builds. The slowest departure across the entire
drain fell at this size in 280 of 1,024 rooms before and 130 after.

Across all ten cases without application fields, the median of the
slowest departures fell both inside the 80–16 range and across the
entire drain. The p95 for the entire drain fell in five cases and rose
in five. At 4,096 devices the median growth in resident memory changed
from 14.80 to 7.22 MiB.

The paired peaks 96/97, 384/385 and 1,536/1,537 exercise the
[table growth steps](https://github.com/anomalyco/blood/blob/v0.0.25/std/map/table.blood#L121-L165).
Each timing cell shows the existing and new builds in microseconds.
Each room contributes its longest paired departure in the indicated
range. The maximum covers all rooms and all departures in that case.

| Peak per room | Pairs | 80–16 p50 | 80–16 p95 | All p50 | All p95 | Maximum |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 96 | 3 | 2.35 → 0.70 | 63.81 → 23.47 | 2.35 → 0.80 | 69.08 → 39.24 | 394.70 → 1,147.51 |
| 97 | 3 | 5.78 → 5.00 | 422.26 → 270.83 | 5.80 → 5.02 | 503.99 → 690.71 | 4,013.44 → 2,426.08 |
| 384 | 3 | 21.86 → 8.55 | 1,062.97 → 160.36 | 79.70 → 32.51 | 2,056.93 → 1,330.59 | 10,908.20 → 3,457.20 |
| 385 | 3 | 18.15 → 6.23 | 144.79 → 85.11 | 36.51 → 24.48 | 678.57 → 816.54 | 2,271.86 → 2,184.74 |
| 1,024 | 8 | 43.66 → 7.47 | 145.72 → 121.27 | 90.36 → 74.31 | 358.14 → 399.17 | 1,899.34 → 5,639.09 |
| 1,024 with status | 5 | 60.09 → 61.10 | 624.63 → 717.70 | 157.97 → 180.11 | 1,816.10 → 2,047.05 | 46,023.65 → 6,388.10 |
| 1,024 long references | 5 | 51.21 → 7.36 | 357.26 → 68.43 | 105.47 → 74.86 | 808.73 → 278.64 | 20,138.76 → 1,412.33 |
| 1,536 | 3 | 90.91 → 10.64 | 974.59 → 433.47 | 237.33 → 206.06 | 2,716.70 → 2,765.01 | 89,067.43 → 15,397.14 |
| 1,537 | 3 | 51.70 → 9.62 | 822.31 → 137.24 | 231.02 → 150.95 | 2,362.77 → 1,234.88 | 15,944.69 → 3,249.39 |
| 2,048 | 3 | 111.25 → 9.21 | 979.90 → 102.68 | 181.91 → 105.37 | 2,559.82 → 1,199.24 | 111,506.28 → 36,581.52 |
| 4,096 | 3 | 260.01 → 11.13 | 1,173.34 → 211.59 | 325.20 → 212.36 | 2,231.35 → 2,366.29 | 49,202.54 → 11,555.69 |

The long-reference run uses two 20-digit origin fields. The status run
adds one application field per device, keeping the full map in both
builds. With status, the change increased cumulative heap allocation
from 706,181,904 to 711,285,520 bytes and RSS growth was
8.50 → 8.49 MiB. The enum that distinguishes the two forms
adds space to every record, including devices that keep full maps.
Median elapsed time for this control went from 418.19 to 569.14 ms.
Individual runs ranged from 349 to 1,407 ms before and from 323 to
922 ms after. Those ranges and the 270 steal ticks in 647 during this
group make the timing effect difficult to isolate.

## How to interpret the times

The 42 alternating pairs of fresh processes drained 10,752 rooms in
total. Each process fills one room at a time. Eight readers stay while
the next room fills. Every mutation updates the tracker, its PubSub
membership and one in-memory replica in sequence. The profile checks the
final keys, references, order and fields against the expected survivors
on both owners. There is no network traffic or concurrent client load.

Three clock reads separate local work from applying the diff. The paired
duration includes the middle read. The two separate medians need not add
to the paired median. The timer for all changes includes the measurement
loop. Process CPU also includes startup, final verification and writing
the series. Compare timings within this profile. The earlier
[single-transition fixture](../../../examples/cluster_chat/room_profile.blood)
reads the clock much less often.

The [driver](../../../tests/cluster/room_window.py) alternated the two
binaries, each with two runtime threads and strict lock checking, on
logical CPU 1 of a shared Linux host. [Counters and binary hashes](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/579e876/counters.json)
record the host and each group. Timings include scheduling delays.
Across the measured runs the group was throttled in 2 of
445 periods and CPU 1 recorded 1,499 steal ticks out of
4,475. A faster median gives no upper bound on a single
departure. Heap counters are cumulative on the measuring thread.
Resident set size (RSS) includes allocator reuse and the whole process.

## Reproduce

Run on Linux with Blood 0.0.25, Python 3 and a clone that includes
the two changes and the base revision. The commands overlay the new
departure profile on both builds and the Presence change on one.

```sh
set -eu
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
dir=$(mktemp -d build/reference-rooms.XXXXXXXX)
base=c49b89a62b804c78db65a563e88eb786beec13d7
fixture=$(git log -1 --diff-filter=A --format=%H -- examples/cluster_chat/room_window.blood)
change=$(git log -1 --diff-filter=A --format=%H -- pkg/presence/device_fields.blood)
test -n "$change"
test -n "$fixture"
for target in baseline candidate
do
  mkdir "$dir/$target"
  git archive "$base" | tar -xf - -C "$dir/$target"
  git archive "$fixture" examples/cluster_chat/main.blood examples/cluster_chat/room_window.blood \
    tests/cluster/room_window.py | tar -xf - -C "$dir/$target"
  if [ "$target" = candidate ]
  then
    git archive "$change" pkg/presence | tar -xf - -C "$dir/$target"
  fi
  (cd "$dir/$target" && taskset -c 1 blood build cluster_chat.main --release -o "../$target-bin")
done
measure_quiet_rooms() {
  name=$1
  shift
  taskset -c 1 python3 "$dir/baseline/tests/cluster/room_window.py" "$dir/candidate-bin" \
    --baseline "$dir/baseline-bin" "$@" > "$dir/$name.json"
}
measure_quiet_rooms room-quiet-1024-0-0 --rounds 8 --peak 1024
measure_quiet_rooms room-quiet-1024-1-0 --rounds 5 --peak 1024 --wide
measure_quiet_rooms room-quiet-1024-0-1 --rounds 5 --peak 1024 --status
measure_quiet_rooms room-quiet-96-0-0 --rounds 3 --peak 96
measure_quiet_rooms room-quiet-97-0-0 --rounds 3 --peak 97
measure_quiet_rooms room-quiet-384-0-0 --rounds 3 --peak 384
measure_quiet_rooms room-quiet-385-0-0 --rounds 3 --peak 385
measure_quiet_rooms room-quiet-1536-0-0 --rounds 3 --peak 1536
measure_quiet_rooms room-quiet-1537-0-0 --rounds 3 --peak 1537
measure_quiet_rooms room-quiet-2048-0-0 --rounds 3 --peak 2048
measure_quiet_rooms room-quiet-4096-0-0 --rounds 3 --peak 4096
python3 bench/results/579e876/summarize.py "$dir"/*.json
```

The [measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/579e876/measurements.json) retain process totals, per-room
maximum distributions and the p50, p95 and highest value of each
counter at every survivor count from 80 through 16. The driver writes
all individual observations. [summarize.py](summarize.py) verifies the
raw driver results before reducing them. To read the stored results, run
`python3 bench/raw.py fetch` from the repository root, then invoke
`python3 bench/results/579e876/summarize.py` without arguments. Process summaries use medians across runs.
Departure percentiles use nearest ranks across rooms.
