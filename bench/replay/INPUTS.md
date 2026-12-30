# Selecting a field by its current control

The native [input reader](../../pkg/pulse/phoenix/test_input.blood) can distinguish controls with the same name. This matters when they have different `phx-change` bindings. The browser sends a change to the handler on the edited input, including successful values from **all** inputs with that name. The [tests](../../pkg/pulse/phoenix/test_input_tests.blood) also cover a file picker whose change goes to its own component and whose preflight goes to the editor.

The [benchmark](inputs.blood) renders an editor with a hidden token. A separate component displays one or forty inputs in stream rows associated with that form. Each row names a different handler. A lookup by name chooses the first input. A query selects the last row. With forty rows these methods exercise different handlers, but the encoded fields and destination are identical. The timed operations build the change request and read its encoded length. They exclude rendering, applying a reply and running the handler.

## Results

The [initial run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/source-input-results.json) used fifteen samples on a shared machine. The query and name lookup have identical allocation costs for the same number of rows.

| Benchmark | Allocations | Heap bytes | Buffer copies | Median µs | p95 µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_input_name_one` | 26 | 5,552 | 2 | 6.139 | 11.095 |
| `replay.bench_input_query_one` | 26 | 5,552 | 2 | 6.264 | 37.670 |
| `replay.bench_input_name_forty` | 131 | 66,160 | 2 | 61.633 | 96.456 |
| `replay.bench_input_query_forty` | 131 | 66,160 | 2 | 78.933 | 231.687 |

The query took 28% longer with forty inputs in this run. The driver chose different iteration counts for the two methods and the p95 for the query was nearly three times its median. We [repeated the comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/input-replay.json) with identical work for the two methods and alternated their order within each process. The first two time columns are medians of per-run medians. Each ratio is the query time divided by the name time for the same size in one pair. The table reports the median ratio for each order and overall.

| Inputs | Iterations per batch | Name µs | Query µs | Name first | Query first | Overall | Query faster |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1024 | 3.287 | 3.303 | 0.998 | 1.016 | 1.007 | 10/24 |
| 40 | 128 | 34.936 | 35.824 | 1.022 | 1.030 | 1.026 | 9/24 |

In the paired comparison the query cost 0.7% more with one input and 2.6% more with forty. Both methods must still read every associated control to produce the request. The query checks which input originated that request. The extra work made no additional allocations. Use the exact query for behavior that depends on the source.

## Cost for existing forms

We also ran the six [fixed form workloads](FORMS.md#reproduce-the-fixed-work-runs) on the prior and revised readers. Every pair had matching checksums, allocated bytes, allocation counts and buffer copies. The [first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/source-fixed-pairs.json) alternated the order for twelve pairs. The [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/source-fixed-repeat.json) reversed the initial order for another twelve. Each time column is the median of 24 per-process medians. Each ratio column is the median of after divided by before within a pair. The two submission paths took 1.2% and 1.7% longer by this measure.

| Benchmark | Before µs | After µs | First ratio | Repeat ratio | Overall | After faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_forms_count_forty` | 68.990 | 66.800 | 0.998 | 0.995 | 0.997 | 12/24 |
| `replay.bench_forms_observe_forty` | 2.239 | 2.204 | 0.992 | 1.000 | 0.992 | 14/24 |
| `replay.bench_forms_id_forty` | 78.318 | 79.076 | 1.011 | 1.013 | 1.012 | 9/24 |
| `replay.bench_forms_row_forty` | 80.113 | 79.868 | 1.009 | 1.026 | 1.017 | 9/24 |
| `replay.bench_forms_attributes` | 1.997 | 2.025 | 1.024 | 1.004 | 1.012 | 8/24 |
| `replay.bench_forms_attributes_extra` | 4.113 | 4.132 | 1.020 | 1.005 | 1.013 | 7/24 |

These costs apply to the native test client. HTTP requests and LiveSocket never run this scanner. Shared compilation and host scheduling varied during the experiments. Compare the methods within each experiment. The before executable also appears in the [tag position comparison](SNAPSHOTS.md#returning-the-tag-position-separately) with the same hash and different absolute timings.

## Reproduce

Use the [snapshot benchmark workspace](SNAPSHOTS.md#reproduce) and the [fixed form driver](FORMS.md#reproduce-the-fixed-work-runs) including its manifest. Keep the same lock, CPU and environment settings. The following table identifies every measured revision.

| Version | Measured revision | Corresponding integrated revision | Direct Blood source files |
| --- | --- | --- | ---: |
| Before | `f277b32b56b3c98e4dd90a0e5113586e7af5f112` | `db6a36ef5a90fda482b10a9bb65ddecfe1b5dbd4` | 377 |
| After | `5a8ef313f3cbce84fbc59b69ac14301397e79204` | `89c6a86d0189a8a5442dc4e6720175594413dbc2` | 379 |
| Input benchmark | `74c19c55b717f6e848a9747bf3c3a8f47692971c` | `ace24f12efc1912f37ebb5f12f01a173d2945c0e` | 380 |

The counts include package manifests and exclude the workspace file and driver. All direct file paths and Git blobs matched the integrated revisions using the snapshot instructions with these additional exclusions for concurrent changes.

- Omit `form_files.blood`, `form_files_tests.blood`, `page_files.blood` and `page_files_tests.blood` from `pkg/pulse/phoenix`.
- Use `pkg/pulse/uploads.blood` and `pkg/pulse/uploads_tests.blood` from `60fec194f1277d58da436920a676d0657f4a71e2`.
- Omit `bench/replay/file_form.blood`. The input benchmark adds only `inputs.blood`, blob `6d451fff4e79e450dc8544c35918675c7f66327f`.

Build the before and after executables as in the fixed form run. Run the same Python script with `wider` replaced by `pre`, `small` by `post`, `build/form-` by `build/source-fixed-` and six repetitions of the two orders. Then reverse the tuple order and replace `-pairs.json` with `-repeat.json`.

| Executable | SHA-256 |
| --- | --- |
| `source-fixed-pre` | `078279f2a6589841e9c62198f512c7841a58d9d87af55ba452ec12e562026c0c` |
| `source-fixed-post` | `2d14ec25af60d060fad3bab66dbf1f5751880384b6d196659fb3bcda43b13b32` |
| `input-replay` | `bc726074ccb9235faee3dce07dbf72f83bcd308d29f2aacab063d70ea74ccf47` |

For the last workspace, run the initial comparison.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood bench bench/replay -k bench_input_ --samples 15 --warmup-ms 25 --min-ms 100 --frozen --json > source-input-results.json
```

Then replace just `driver/main.blood` with the following source.

```blood
namespace formrun

pub fn main() -> u8 fails { std.sys.IoError } {
    for reverse in [false, true] {
        for one in [true, false] {
            for second in [false, true] {
                let query = reverse != second
                let kind = if query { "query" } else { "name" }
                let size = if one { "one" } else { "forty" }
                let width = if one { 1024u64 } else { 128u64 }
                let config = std.perf.BenchConfig {
                    samples: 11, warmup_batches: 3, fixed_batch_iters: .Some(width),
                }
                let cursor = std.perf.Bencher.with_config("replay.bench_input_${kind}_$size", config)
                let checksum = if one {
                    if query { replay.bench_input_query_one(mut cursor) }
                    else { replay.bench_input_name_one(mut cursor) }
                } else {
                    if query { replay.bench_input_query_forty(mut cursor) }
                    else { replay.bench_input_name_forty(mut cursor) }
                }
                if checksum == 0 { return 1 }
                let report = cursor.finish()
                report.checksum = checksum.black_box()
                provide { std.sys.Host } {
                    std.sys.Stdio.write_out("${report.to_json()}\n")?
                }
            }
        }
    }
    0
}
```

Build the driver once. Each invocation measures both orders after three warmup batches per case.

```sh
taskset -c 0 nice -n 8 blood build formrun.main --frozen --opt 3 -o build/input-replay
taskset -c 0 nice -n 8 python3 - <<'INPUT_PAIRS'
import hashlib,json,subprocess
from pathlib import Path
app=Path("build/input-replay")
out={"sha256":hashlib.sha256(app.read_bytes()).hexdigest(),"runs":[]}
for i in range(12):
 reports=[json.loads(row) for row in subprocess.check_output([str(app)],text=True).splitlines()]
 assert len(reports)==8
 out["runs"].append(reports)
Path("build/input-replay.json").write_text(json.dumps(out,separators=(",",":"))+"\n")
print(out["sha256"])
INPUT_PAIRS
```

## Form resets

The native [reset helper](../../pkg/pulse/phoenix/test_reset.blood) must find the first reset input or button associated with the current form. Existing submissions use the same reader. We checked those paths on the same six workloads as above. Every checksum, allocation count, allocated byte count and buffer copy count remained identical. The two submission ratios were within 1.5% of parity across 24 pairs. Other timings on the shared host varied even for code paths where no behavior changed. We see no sustained slowdown and would avoid inferring a speedup.

| Benchmark | Before µs | After µs | First ratio | Repeat ratio | Overall | After faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_forms_count_forty` | 124.717 | 121.615 | 0.959 | 0.952 | 0.959 | 16/24 |
| `replay.bench_forms_observe_forty` | 4.125 | 3.880 | 0.952 | 0.981 | 0.960 | 14/24 |
| `replay.bench_forms_id_forty` | 140.555 | 142.275 | 0.996 | 1.014 | 0.996 | 13/24 |
| `replay.bench_forms_row_forty` | 147.560 | 141.808 | 1.000 | 0.963 | 0.986 | 14/24 |
| `replay.bench_forms_attributes` | 3.733 | 3.585 | 0.977 | 0.993 | 0.977 | 13/24 |
| `replay.bench_forms_attributes_extra` | 7.439 | 7.297 | 1.021 | 0.955 | 0.966 | 16/24 |

Repeat the [first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/reset-fixed-pairs.json) and [reverse-order run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/reset-fixed-repeat.json) using the same instructions, replacing the labels `pre` and `post` with `post` and `reset` respectively. The before executable is the same `source-fixed-post` identified above. The after executable, `source-fixed-reset`, has SHA-256 `c3eca0e568794fa1c7ff534c48f350373525d30159e36f1fe1c35c5c31cb1a3c`. Its 381 direct Blood files came from `e5bf5b804f7c2824f3f3ef681fd0d182cdd372aa` and match the integrated `d4a91f524ecbce6107316d0a61d7d8a77ec2eb96` with the same exclusions, leaving out `bench/replay/inputs.blood` so the benchmark source matches the before build.
