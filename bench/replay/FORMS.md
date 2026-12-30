# Looking up a form in forty rendered rows

The [fixture](forms.blood) mounts one stream with forty text editors. Every row has a hidden station number and revision, a note and a **Save** button. Mounting, JSON decoding and the field edits are prepared outside the timed loop.

- `replay.bench_forms_count_forty` counts all forty **Save** buttons by their tag and `name` attribute.
- `replay.bench_forms_observe_forty` inspects one button by component and row. It checks the text, value and row key.
- `replay.bench_forms_id_forty` prepares an HTTP request for one form by its HTML ID. It replaces the note, chooses **Save** by its current text and checks the method, action and four field values.
- [`replay.bench_forms_row_forty`](form_rows.blood) prepares the same request by component and row, using the `native_form_element` helper.
- [`replay.bench_forms_attributes`](form_attributes.blood) reads one ordinary HTML file picker with 16 attributes. It checks the current upload references and the number of attributes returned in the public snapshot. The second case, `replay.bench_forms_attributes_extra`, adds 16 application data attributes. Both include conversion to an owned map.

All measurements are for native Blood tests. Rendering, HTTP and browser activity are outside this measurement. The runs used a shared host under concurrent builds. Timing varied between processes, so use the allocation counters to compare costs. With nine samples, p95 is the slowest sample.

The labels identify three implementations. `before` uses the original element queries and ID-based form reader. `after` adds selection by form and row. `buffered` stores small tags in one temporary buffer and directly builds the returned element. We collected both file picker cases separately for `after`, using the same source with `form_attributes.blood` added.

| Run | Blood benchmark | Allocations | Heap bytes | Buffer copies | Median µs | p95 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-before.json) | `replay.bench_forms_count_forty` | 1,180 | 229,752 | 0 | 196.80 | 8635.79 |
| [Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-before.json) | `replay.bench_forms_observe_forty` | 1,185 | 230,016 | 5 | 920.71 | 38179.86 |
| [Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-before.json) | `replay.bench_forms_id_forty` | 1,194 | 232,640 | 0 | 191.78 | 53020.20 |
| [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-after.json) | `replay.bench_forms_count_forty` | 1,080 | 192,640 | 0 | 191.88 | 981.24 |
| [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-after.json) | `replay.bench_forms_observe_forty` | 32 | 5,080 | 5 | 5.63 | 6.68 |
| [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-after.json) | `replay.bench_forms_id_forty` | 1,116 | 228,896 | 0 | 232.25 | 726.66 |
| [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-after.json) | `replay.bench_forms_row_forty` | 1,143 | 233,712 | 0 | 266.66 | 1000.42 |
| [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-wider.json) | `replay.bench_forms_attributes` | 17 | 3,992 | 5 | 4.33 | 6.78 |
| [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-wider.json) | `replay.bench_forms_attributes_extra` | 22 | 12,616 | 5 | 11.48 | 13.30 |
| [Buffered](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-small.json) | `replay.bench_forms_count_forty` | 280 | 43,840 | 0 | 242.53 | 451.95 |
| [Buffered](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-small.json) | `replay.bench_forms_observe_forty` | 12 | 1,392 | 0 | 6.59 | 91.33 |
| [Buffered](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-small.json) | `replay.bench_forms_id_forty` | 316 | 80,096 | 0 | 233.79 | 282.16 |
| [Buffered](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-small.json) | `replay.bench_forms_row_forty` | 323 | 81,192 | 0 | 201.56 | 299.47 |
| [Buffered](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-small.json) | `replay.bench_forms_attributes` | 10 | 2,656 | 0 | 5.27 | 7.55 |
| [Buffered](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-small.json) | `replay.bench_forms_attributes_extra` | 17 | 7,664 | 0 | 16.17 | 32.80 |

A [small tag](../../pkg/pulse/phoenix/test_form_tags.blood) stores its attributes in one ordered buffer. Up to sixteen attributes the reader checks names with a short scan. On the seventeenth it builds an index to keep duplicate checks from growing quadratically on a long tag. [Tests](../../pkg/pulse/phoenix/test_attribute_tests.blood) include repeated names on both sides of that boundary, flag attributes and mixed-case duplicates.

An earlier version created an index at nine attributes and cloned that index when returning a snapshot. It needed more memory than the original map on the ordinary file picker. Moving the boundary to sixteen and [building the snapshot directly](../../pkg/pulse/phoenix/test_elements.blood) removed the five buffer copies on both file inputs. The 16-attribute picker uses 10 allocations and 2,656 heap bytes. The 32-attribute picker still allocates an index and uses 17 allocations and 7,664 bytes. The returned map and text belong to the caller.

Counting the forty buttons drops from 1,080 allocations to 280 in the last step. Preparing the HTTP submission by row costs seven allocations and 1,096 bytes more than using the form ID. Inspecting a single button by row costs 12 allocations and 1,392 bytes. These counters describe allocations made during a test, including temporary memory.

[Form selection](../../pkg/pulse/phoenix/test_form_query.blood) happens in two passes over one immutable render. A scoped lookup reads only the selected stream row. The subsequent submission still walks the page to find external controls, check for duplicate IDs and resolve targets. Choosing the same form by ID needs only this second pass. Reading one button requires no submission, so it skips the full traversal. The client retains no element index between events. [Reader tests](../../pkg/pulse/phoenix/test_form_query_tests.blood) cover forms without IDs, duplicate IDs, replaced rows and controls that precede the form.

## Reproduce

| Run | Local Pulse source | Integrated Pulse source | Framework files matched |
| --- | --- | --- | ---: |
| Before | `d218fd59c1938aa39d0b590b326fd39ba5c6c773` | `cf4ad0e4aebb5e087632a48d2d7a8d5428340412` | 355 |
| After | `5eb326a7d6a73e42450f74e35eff093f5580faf8` | `441fafd1a624b41511c67e5be04d957d092f7e60` | 357 |
| Buffered | `b653a7c93f518396575c3a8822f4ce1042231730` | `50ecdd861fdc95960d5139e40dde2fee613d6e42` | 358 |

The workspaces used Blood 0.0.25, executable SHA-256 `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de` on the stream replay host. The integrated files matched the measured Pulse files by Git blob after applying the exclusions below.

The new benchmarks use `forms.blood` (blob `81babb9d22fb0bc5f6fe4482ad67c85aab826606`), `form_rows.blood` (blob `e71bcefa95641414a39d8bd4fd16f127038b6152`) and `form_attributes.blood` (blob `de9363e98c2c7ad980745b304df9ec5d0c411be0`).

Use the [stream replay workspace](README.md#reproduce) and substitute the corresponding Pulse revision for step 1. Use `pkg/pubsub`, `pkg/presence` and `pkg/channels` from step 2, then skip the `bench/replay` version in step 3. Exclude `pages.blood`, `pages_tests.blood`, `query.blood` and `pages_query_tests.blood` if present. The measured branch did not include that separate feature. For the benchmark package, use the files from the [admission benchmark](ADMISSION.md) at `1229645a0519f74f6013eb6bd8298834542ce276`, with `forms.blood` for all inputs and `form_rows.blood` for the last two runs. Add `form_attributes.blood` in the `buffered` run and when repeating `after` for the file picker alone. To repeat just the picker cases, change `-k forms_` to `-k forms_attributes`. All benchmark sources reside in `bench/replay`.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood bench bench/replay --frozen -k forms_ --samples 9 --warmup-ms 20 --min-ms 50 --json > query.json
```

## Fixed-work comparison

The nine-sample runs used different batch sizes and the machine was particularly busy during the first run. To compare the last two implementations, a [fixed-work experiment](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/form-pairs.json) and [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/form-repeat.json) ran release executables with identical work per case. Both included the two file picker cases. The map reader is `wider` and the buffered reader is `small`.

Each pair ran once per executable, alternating the order across ten pairs per run. The repeat reversed which reader went first. Each executable warmed up for three batches and recorded eleven more. The times below are medians of the twenty per-process medians. The ratio is the median of buffered time divided by map time within each pair. A ratio below one favors the buffered reader.

| Blood benchmark | After µs | Buffered µs | First ratio | Repeat ratio | Pooled ratio | Buffered faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_forms_count_forty` | 155.490 | 115.656 | 0.708 | 0.745 | 0.742 | 18/20 |
| `replay.bench_forms_observe_forty` | 4.851 | 4.249 | 0.826 | 0.851 | 0.838 | 16/20 |
| `replay.bench_forms_id_forty` | 182.004 | 136.230 | 0.776 | 0.756 | 0.756 | 18/20 |
| `replay.bench_forms_row_forty` | 182.482 | 140.811 | 0.883 | 0.757 | 0.785 | 18/20 |
| `replay.bench_forms_attributes` | 3.990 | 3.582 | 0.881 | 0.889 | 0.889 | 16/20 |
| `replay.bench_forms_attributes_extra` | 6.776 | 7.492 | 1.165 | 1.118 | 1.134 | 4/20 |

The buffered reader took less time in 18 of 20 pairs for counting and for each submission path. Across pairs, the median time ratios were 0.742 for the count, 0.756 for submission by ID and 0.785 for submission by row. Inspecting one control by row and reading the 16-attribute picker also took less time in 16 pairs each.

The 32-attribute picker took longer in 16 of 20 pairs, with a median increase of 13.4%. The reader builds an index while parsing a long tag, then creates an owned map for the caller. That case uses 4,952 fewer heap bytes and five fewer allocations. These results favor small forms and ordinary controls at the cost of extra work on wide tags. Absolute times varied across runs. These native test results do not measure application rendering or server throughput.

### Reproduce the fixed-work runs

| Run | Executable SHA-256 |
| --- | --- |
| `wider` | `84d69ecfc1354c3d46e57fa4a8bd96f54ba2bd6d61dc248aaec5852d63f9017a` |
| `small` | `d425deb1b50d11392571383216954f27096bc9354d3e957a2dcd5a3d7c577905` |

Use the same measured workspaces as above for the `after` file picker run and the `buffered` run. Add `driver` as a workspace member, with this `driver/package.blood`.

```blood
Package { name: "formrun", entry: "formrun.main", deps: [Dep { name: "replay", caps: [] }] }
```

Save the following as `driver/main.blood`.

```blood
namespace formrun

pub fn main() -> u8 fails { std.sys.IoError } {
    for (name, width) in [
        ("count_forty", 64u64), ("observe_forty", 2048u64),
        ("id_forty", 64u64), ("row_forty", 64u64),
        ("attributes", 2048u64), ("attributes_extra", 1024u64),
    ] {
        let config = std.perf.BenchConfig { samples: 11, warmup_batches: 3, fixed_batch_iters: .Some(width) }
        let cursor = std.perf.Bencher.with_config("replay.bench_forms_$name", config)
        let checksum = match name {
            "count_forty" => replay.bench_forms_count_forty(mut cursor),
            "observe_forty" => replay.bench_forms_observe_forty(mut cursor),
            "id_forty" => replay.bench_forms_id_forty(mut cursor),
            "row_forty" => replay.bench_forms_row_forty(mut cursor),
            "attributes" => replay.bench_forms_attributes(mut cursor),
            "attributes_extra" => replay.bench_forms_attributes_extra(mut cursor),
            _ => return 1,
        }
        if checksum == 0 { return 1 }
        let report = cursor.finish()
        report.checksum = checksum.black_box()
        provide { std.sys.Host } {
            std.sys.Stdio.write_out("${report.to_json()}\n")?
        }
    }
    0
}
```

Build each executable with `blood build formrun.main --frozen --opt 3 -o build/form-wider`, substituting `form-small` for the buffered reader. Place both executables in one `build` directory. Use the same environment variables as above.

```sh
taskset -c 0 nice -n 8 python3 - <<'FORM_PAIRS'
import hashlib,json,statistics,subprocess
from pathlib import Path
paths={name:Path("build/form-"+name) for name in ("wider","small")}
record={"sha256":{key:hashlib.sha256(p.read_bytes()).hexdigest() for key,p in paths.items()},"pairs":[]}
stats={}
for order in [("wider","small"),("small","wider")]*5:
    pair={}
    for role in order:
        lines=subprocess.check_output([str(paths[role])],text=True).splitlines()
        cases=[json.loads(row) for row in lines]
        assert len(cases)==6
        for report in cases:
            assert report["checksum"]>0 and len(report["batch_ns"])==11
            counters=(report["checksum"],report["stats"]["iters_per_sample"])
            assert stats.setdefault(report["name"],counters)==counters
        pair[role]=cases
    record["pairs"].append(pair)
Path("build/form-pairs.json").write_text(json.dumps(record,separators=(",",":"))+"\n")
print(record["sha256"])
for index,key in enumerate(stats):
    def median(pair,role):
        sample=pair[role][index]
        assert sample["name"]==key
        return sample["stats"]["median_ns_per_iter"]/1000
    before=[median(pair,"wider") for pair in record["pairs"]]
    after=[median(pair,"small") for pair in record["pairs"]]
    ratios=[y/x for x,y in zip(before,after)]
    print(key,round(statistics.median(before),3),round(statistics.median(after),3),
          round(statistics.median(ratios),3),sum(1 for ratio in ratios if ratio<1))
FORM_PAIRS
```

For the repeat, reverse the two tuples in the loop over `order` and change the output path to `build/form-repeat.json`.
