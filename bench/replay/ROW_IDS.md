# Reading row IDs during stream replay

The [native client](../../pkg/pulse/phoenix/test_rows.blood) checks that a stream entry's descriptor and HTML wrapper name the same row. The [public ID helpers](../../pkg/pulse/phoenix/stream_id.blood) use the same container and key validation. A button can send the actual rendered ID and an application can check its own collection before scheduling a deletion.

The previous client built a prefix string, read the descriptor and wrapper into owned strings and copied the key. The revised client borrows each ID and key from the decoded message. Only the update handed to the underlying stream takes an owned key. A key or an ID short enough for inline storage can avoid a heap allocation in either version.

## Measurements

One iteration of the [fixture](stream.blood) applies two updates to row three of a six-row or forty-row stream. The short key is `id-2`. The long key is `field-observation-north-2026-042`. The other keys and updated markup are the same. Setup, the final row and length assertions, JSON parsing, server rendering, networking and browser updates all lie outside the timed loop.

| Rows | Key | Allocations before → after | Heap bytes before → after | Buffer copies before → after |
| ---: | --- | ---: | ---: | ---: |
| 6 | Short | 36 → 36 | 5,296 → 5,296 | 12 → 12 |
| 40 | Short | 104 → 104 | 16,080 → 16,080 | 12 → 12 |
| 6 | Long | 46 → 42 | 5,936 → 5,680 | 12 → 12 |
| 40 | Long | 114 → 110 | 16,720 → 16,464 | 12 → 12 |

The [first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/row-fixed-pairs.json) alternated execution order for eight pairs. The [second run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/row-fixed-repeat.json) reversed the starting order for eight more. Each process measured eleven batches of 1,024 iterations per case after three warmup batches. Median time columns summarize sixteen process medians. Ratios are medians of per-pair after divided by before on a shared build host.

| Benchmark | Before µs | After µs | First ratio | Repeat ratio | Overall | After faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_client_stream_six` | 8.010 | 7.354 | 0.906 | 0.911 | 0.911 | 12/16 |
| `replay.bench_client_stream_forty` | 12.521 | 12.139 | 1.033 | 0.954 | 1.004 | 8/16 |
| `replay.bench_client_stream_long_six` | 9.412 | 8.785 | 0.942 | 0.913 | 0.928 | 12/16 |
| `replay.bench_client_stream_long_forty` | 14.328 | 13.222 | 0.963 | 0.888 | 0.938 | 13/16 |

A long key saved four allocations and 256 heap bytes per pair of edits at both sizes. Counts for short keys stayed identical. Median paired time fell by 7.2% and 6.2% for the long-key cases and by 8.9% for a short key in six rows. For a short key in forty rows, the two runs differed in direction, with the revised client faster in eight of sixteen pairs and a median ratio of 1.004. These are local test costs. They say little about browser latency.

## Reproduce

Use the [input benchmark workspace](INPUTS.md#reproduce), including `inputs.blood` and `paths.blood`. Keep the same CPU, toolchain, manifests and exclusions, including the pre-existing versions of the core upload files. Both executables use the same benchmark source, Git blob `06bf75a798ef8ed333904814954243588aced1c0`.

| Executable | Local revision | Integrated revision | Direct Blood files | Executable SHA-256 |
| --- | --- | --- | ---: | --- |
| `row-fixed-before` | `fdad7a9d616c0f09ea8ec7b7fffae065f8f7e110` | `79712005bd708aeda4383528d9685afda2c1bd64` | 385 | `94bb46e01d890997affd68a03a33baa497756e47c19d38d56857006ad4182dd2` |
| `row-fixed-after` | `f9c131ae3f5bc6cb7ee6da39b904ddf481eda620` | `59cdd75115f375b8b11d13f35eee15b6f267ba12` | 387 | `a452f07de8ec278582fd9632fe270d0b4dc128e9cfb823791122d60e3dccd79e` |

Replace `driver/main.blood` with this file.

```blood
namespace formrun

pub fn main() -> u8 fails { std.sys.IoError } {
    for name in ["six", "forty", "long_six", "long_forty"] {
        let config = std.perf.BenchConfig { samples: 11, warmup_batches: 3, fixed_batch_iters: .Some(1024) }
        let cursor = std.perf.Bencher.with_config("replay.bench_client_stream_$name", config)
        let checksum = match name {
            "six" => replay.bench_client_stream_six(mut cursor),
            "forty" => replay.bench_client_stream_forty(mut cursor),
            "long_six" => replay.bench_client_stream_long_six(mut cursor),
            "long_forty" => replay.bench_client_stream_long_forty(mut cursor),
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

Build each executable with `taskset -c 0 nice -n 8 blood build formrun.main --frozen --opt 3 -o <path>`. Use the [paired runner](FORMS.md#reproduce-the-fixed-work-runs) with labels `before` and `after` in place of `wider` and `small`, prefix `build/row-fixed-` in place of `build/form-`, four cases and four repetitions of the two orders. Reverse the initial order and write the second run to `row-fixed-repeat.json`.
