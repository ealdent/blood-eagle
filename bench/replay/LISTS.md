# Match fields and size the index for keyed lists

The [Pulse renderer](../../pkg/pulse/KEYED.md) binds a list to one dynamic field of a template. `KeyedRows.new(file_count)` reserves the rows within a list. `panel.reserve_lists(2)` reserves space for two independent list indexes on the panel.

Pulse previously let the first binding grow the backing vector. In this build its allocation matched an explicit reservation of four entries. Reserving one entry used 576 fewer bytes. The file-transfer panels and the Field log toolbar fixture bind one list each. The first successful bind now reserves one position. By default, a panel with no lists allocates no list index.

## How many lists does the template own?

For an eight-field template we bound one list per selected field. The fixture prepares the markup and eight source lists before timing. Each timed step clones the same sealed layout and calls `track_rows` once per selected field. The borrowed lists have one item each and the same keys in their separate indexes. Each list contributes ten ASCII bytes. Matching these short fields required no heap allocation in either build. The hint in the last column equals the number of list fields.

Each cell shows **allocations / allocated bytes** per panel. These are total allocations during the step, including temporary storage and the copies needed to keep the source lists. Every variant makes the same number of buffer copies for a given workload.

| List fields | Previous default | New default | Explicit hint |
| ---: | ---: | ---: | ---: |
| 1 | 9 / 1,312 | 9 / 736 | 9 / 736 |
| 2 | 15 / 1,576 | 16 / 1,776 | 15 / 1,192 |
| 3 | 21 / 1,840 | 22 / 2,040 | 21 / 1,584 |
| 4 | 27 / 2,104 | 28 / 2,304 | 27 / 2,104 |
| 8 | 52 / 4,704 | 53 / 4,904 | 51 / 3,928 |

One list saves 576 bytes without any extra allocation. With multiple direct binds, starting at one costs an additional allocation and 200 bytes unless the caller provides a hint. The second bind grows to four in this build. The extra 200 bytes count toward total allocations while the panel retains only the current index. Explicit reservations for one and four entries matched the new and previous defaults respectively, for every workload above.

When `nest` inserts groups from a child template, it already knows how many new indexes to expect. It reserves room for every occurrence before copying child indexes. A [native budget test](../../pkg/pulse/keyed_rows_tests.blood) also checks that moving two ordinary lists into a preallocated panel requires no further allocations or buffer copies. Over-reserving a temporary `KeyedRows` can still require compacting its own row index.

## What changes in the Field log?

This change preserves the sealed HTML and row boundaries. This change affects how the server finds each list within a sealed template and stores its index. The [release fixture](NEST.md) renders the whole group component with its form and optional buttons. It gives the template ownership of the toolbar list with `take_rows`. The table shows **allocations / allocated bytes** for the keyed version. Every case records zero buffer copies in Blood's allocation counters. The plain and nested variants kept the same allocation counts and allocated bytes throughout.

The **Borrow fields** column isolates borrowing. Previously, checking the dynamic fields against the list passed a string slice directly to a byte-slice parameter. For a long field this created an owned string. A zero-allocation test failed inside `matching_field` with a trace through `str_slice_v2` and `str_copy_bytes_heap`. Passing an explicit `view str` to the same matcher keeps the comparison on the existing HTML. The last column also changes the initial group reservation.

| Group | Previous | Borrow fields | Borrow and size |
| --- | ---: | ---: | ---: |
| 2 rows | 37 / 10,696 | 35 / 9,400 | 35 / 8,824 |
| 39 rows | 37 / 10,696 | 35 / 9,400 | 35 / 8,824 |
| 39 rows, folded | 21 / 6,016 | 20 / 5,496 | 20 / 4,920 |
| 1 row | 19 / 4,720 | 19 / 4,720 | 19 / 4,720 |

A four-action toolbar now allocates 1,872 fewer bytes. Borrowing the two long fields saves 1,296 bytes and two allocations. Sizing the index for one list saves a further 576 bytes. This still costs 1,016 more bytes per render than a plain toolbar. Reserving a list helps even on a folded group. A single sighting does not bind a list, so it has no change.

Elapsed times on this shared host include scheduler delays. The raw batches let readers inspect that variation. A smaller allocation count alone cannot predict HTTP latency.

## Reproduce

The [record](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/list-storage.json) includes the exact source of both binding probes and all new raw runs. The probes use a development build with three batches of 256 iterations after one warmup batch. The first records Blood's default and compares fixed reservations in a benchmark-only method. The second uses the ordinary first-bind behavior and the public hint. The separate release driver uses the [same source, warmups and iteration counts](NEST.md#reproduce-the-allocation-comparison) in all three release builds.

Prepare `build/group-1` with the earlier release sources using [the previous instructions](NEST.md#reproduce-the-allocation-comparison). The following commands copy those sources into four benchmark directories. The final candidate differs in two direct Pulse files. The intermediate release build applies just its `matching_field` change. The binding workspaces also receive their respective drivers and test-only storage probes.

```sh
set -eu
python3 bench/raw.py fetch
python3 - <<'PY'
import hashlib, json, shutil, subprocess
from pathlib import Path
data = json.loads(Path("bench/replay/list-storage.json").read_text())
for trial in ("baseline", "candidate", "render", "borrow"):
    dest = Path("build") / ("lists-" + trial)
    shutil.copytree("build/group-1", dest, ignore=shutil.ignore_patterns("build", ".blood", "toolbar-*"))
    if trial == "borrow":
        code = dest / "pkg/pulse/keyed_rows.blood"
        previous = code.read_text()
        blob = data["changes"]["keyed_rows.blood"]["git_blob"]
        current = subprocess.check_output(["git", "cat-file", "blob", blob], text=True)
        start, end = "priv fn matching_field(", "/// A generous caller hint"
        body = previous[:previous.index(start)] + current[current.index(start):current.index(end)] + previous[previous.index(end):]
        assert hashlib.sha256(body.encode()).hexdigest() == data["borrow"]["keyed_rows_sha256"]
        code.write_text(body)
    elif trial != "baseline":
        for name, change in data["changes"].items():
            blob = subprocess.check_output(["git", "cat-file", "blob", change["git_blob"]])
            assert hashlib.sha256(blob).hexdigest() == change["sha256"]
            (dest / "pkg/pulse" / name).write_bytes(blob)
    if trial in ("baseline", "candidate"):
        for name, source in data["bind"][trial]["sources"].items():
            (dest / name).write_text(source)
PY
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
for trial in baseline candidate borrow render
do
  (
    cd "build/lists-$trial"
    profile=--dev
    if [ "$trial" = render ] || [ "$trial" = borrow ]
    then
      profile=--release
    fi
    taskset -c 0 nice -n 8 blood build formrun.main "$profile" --frozen --all-errors -o run
    taskset -c 0 nice -n 8 ./run > samples.ndjson
  )
done
```
