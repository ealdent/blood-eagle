# Cost of recognizing a form field

The [benchmark](paths.blood) starts with a decoded form event, verifies its binding and phase, identifies the survey site and reads the body length. It leaves parsing that body to the application. These timings exclude transport, JSON decoding, template rendering and storage.

[The flat reader](../../pkg/pulse/phoenix/form_post.blood) borrows the raw name. [The nested reader](../../pkg/pulse/phoenix/FORM_PATHS.md) returns owned keys for a string or a literal list. For this two-key example the flat reader made zero allocations. Every path case used one 104-byte allocation for the vector. None made buffer copies. Longer keys or more than four keys can require additional storage.

## Why change the parser

On a shared build host the first [fifteen-sample run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/path-cost.json) put the nested case at 736 ns, with a 2,710 ns p95. Different cases also measured very different amounts of work per sample. We repeated the measurement with equal batch sizes and both execution orders. The original nested case checked for four punctuation characters in separate string searches. The revised parser checks for all four in one pass. Both reject multiple fields and decode escapes once.

The [first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/path-fixed-pairs.json) alternated the order for eight pairs. The [second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/path-fixed-repeat.json) started in the opposite order for another eight. Each process measured eleven batches of 65,536 reads per case after three warmup batches. The time columns report the median of sixteen process medians. Ratios use the median of per-pair after divided by before.

| Benchmark | Before ns | After ns | First ratio | Repeat ratio | Overall | After faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_path_flat` | 105.693 | 103.399 | 1.004 | 0.941 | 0.985 | 10/16 |
| `replay.bench_path_nested` | 236.488 | 198.560 | 0.850 | 0.841 | 0.844 | 16/16 |
| `replay.bench_path_encoded` | 272.630 | 273.486 | 1.007 | 1.014 | 1.007 | 7/16 |
| `replay.bench_path_literal` | 155.555 | 157.873 | 1.019 | 0.984 | 1.006 | 7/16 |

The usual nested name `survey[site]` improved in all sixteen pairs, by 15.6% at the median ratio. Encoded names and literal lists cost 0.7% and 0.6% more by that measure, within the variation between runs. The flat and literal paths skip the modified scan. The counters and checksums matched across all pairs for each case. Prefer the flat reader when an exact field name is sufficient.

## Reproduce

The first run used local revision `41221dea7d4683f2e804e5a1940b0223dc4a3062`, integrated as `f39b9d42eafaa34e92e1531ff99c9e4aea9f55eb`.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood bench bench/replay --frozen -k bench_path_ --samples 15 --warmup-ms 25 --min-ms 100 --json > build/path-cost.json
```

For fixed work use the [input benchmark workspace](INPUTS.md#reproduce), including `inputs.blood` and `paths.blood`. Use the same dependencies, exclusions, Blood 0.0.25 toolchain, CPU, workspace and driver manifests. All 385 direct Blood files in each build matched the corresponding integrated source under those instructions. The only source change was [form_path.blood](../../pkg/pulse/phoenix/form_path.blood) from `ff07b5390498112c1f06db0b96725d854326e39a`, integrated as `9b9307afb01d624bc4ff65a244df82e666fd0538`.

| Executable | Parser Git blob | Executable SHA-256 |
| --- | --- | --- |
| `path-fixed-before` | `160ef8a9c363a91be2ba6f4b691f33d97885626f` | `d8edbbd7fa104cf0ca6601f51d1687093b5c855d3f6bbbff30b8c29a3103b633` |
| `path-fixed-scan` | `354732d51a155577feb76144d914a8b6afafea3f` | `6ae4382fa80f9521c45e34f185e80347df2670636d9dc2eb73422499c8648fc6` |

Replace `driver/main.blood` with this file.

```blood
namespace formrun

pub fn main() -> u8 fails { std.sys.IoError } {
    for name in ["flat", "nested", "encoded", "literal"] {
        let config = std.perf.BenchConfig { samples: 11, warmup_batches: 3, fixed_batch_iters: .Some(65536) }
        let cursor = std.perf.Bencher.with_config("replay.bench_path_$name", config)
        let checksum = match name {
            "flat" => replay.bench_path_flat(mut cursor),
            "nested" => replay.bench_path_nested(mut cursor),
            "encoded" => replay.bench_path_encoded(mut cursor),
            "literal" => replay.bench_path_literal(mut cursor),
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

Build each executable with `taskset -c 0 nice -n 8 blood build formrun.main --frozen --opt 3 -o <path>`. Run the [fixed-work script](FORMS.md#reproduce-the-fixed-work-runs), replacing the labels `wider` and `small` with `before` and `scan`, `build/form-` with `build/path-fixed-`, the case count with four and the order repetitions with four. Reverse the initial order and write the second sample to `path-fixed-repeat.json`.
