# Reading the current native LiveView render

The [fixture](snapshots.blood) joins one stream with forty forms. The [form lookup cases](FORMS.md) use the same inputs. Setup, server-side rendering and message decoding stay outside the timed loop. These measurements describe the native test client. Production requests and stock browsers never run these helpers.

| Read | What the caller gets | Allocations | Heap bytes | Buffer copies | Median µs | p95 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_snapshot_borrow` | Borrowed row body | 0 | 0 | 0 | 0.033 | 0.119 |
| `replay.bench_snapshot_one` | Owned form source | 14 | 2,384 | 0 | 7.025 | 25.736 |
| `replay.bench_snapshot_forty` | Owned page source | 1 | 16,392 | 0 | 2.840 | 14.927 |

Use `client.row` when an assertion needs only one row's contents. It borrows the current body from the stream. `client.render_element` returns an owned string. It parses the tags in the selected row to identify the complete form and confirm a unique match. `client.render` instead traverses the displayed components and rows to assemble one string. The test can compare that string with a fresh server render. The client retains no additional combined document.

## Effects on existing operations

This section measures the first implementation. The [follow-up](#returning-the-tag-position-separately) checks the revised tag reader.

[Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/snapshot-before.json) and [after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/snapshot-after.json) use the same inputs for the existing benchmarks. Each stream iteration applies two edits to one row. The other cases count buttons, inspect one, return a file picker with 16 or 32 attributes, or prepare an HTTP form submission with edited values and a named submitter. The raw results also include [selection policy](ADMISSION.md) cases.

| Benchmark | Allocations before → after | Heap bytes before → after | Copies before → after | Median µs before → after |
| --- | ---: | ---: | ---: | ---: |
| `replay.bench_client_stream_forty` | 104 → 104 | 16,080 → 16,080 | 12 → 12 | 5.98 → 5.87 |
| `replay.bench_client_stream_six` | 36 → 36 | 5,296 → 5,296 | 12 → 12 | 3.35 → 3.72 |
| `replay.bench_forms_attributes` | 10 → 10 | 2,656 → 2,656 | 0 → 0 | 4.43 → 4.30 |
| `replay.bench_forms_attributes_extra` | 17 → 17 | 7,664 → 7,664 | 0 → 0 | 8.47 → 8.44 |
| `replay.bench_forms_count_forty` | 280 → 280 | 43,840 → 43,840 | 0 → 0 | 155.03 → 180.96 |
| `replay.bench_forms_id_forty` | 316 → 316 | 80,096 → 80,096 | 0 → 0 | 166.83 → 171.10 |
| `replay.bench_forms_observe_forty` | 12 → 12 | 1,392 → 1,392 | 0 → 0 | 4.67 → 4.66 |
| `replay.bench_forms_row_forty` | 323 → 323 | 81,192 → 81,192 | 0 → 0 | 184.87 → 176.06 |

All eleven shared cases kept their allocation counts, allocated bytes and buffer-copy counts. The stream captures the container kind on reply. The form reader records the offset of each opening tag while scanning. It takes an owned copy of a selected element only when the caller requests its source. Shared builds were active. With nine samples the p95 is the slowest sample. Compare the memory counters first.

## Fixed-work follow-up

The button count took 155.03 µs before and 180.96 µs after in the first comparison. We tested that difference with the [fixed-work form driver](FORMS.md#reproduce-the-fixed-work-runs), keeping the same number of iterations for both versions. Each executable warmed up for three batches and measured eleven. The [paired runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/snapshot-form-pairs.json) alternate order across twelve pairs. The [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/snapshot-form-repeat.json) reverses the first pair's order for a further twelve pairs. The table shows the median of per-process medians. Each ratio is after time divided by before time within a pair. The final three columns give the median ratio per run and across all pairs.

| Benchmark | Before µs | After µs | After faster | First ratio | Repeat ratio | Overall ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_forms_count_forty` | 122.576 | 127.354 | 8/24 | 1.014 | 1.030 | 1.020 |
| `replay.bench_forms_observe_forty` | 4.006 | 4.186 | 4/24 | 1.036 | 1.051 | 1.046 |
| `replay.bench_forms_id_forty` | 143.564 | 140.567 | 14/24 | 0.987 | 0.953 | 0.969 |
| `replay.bench_forms_row_forty` | 144.888 | 143.118 | 12/24 | 0.980 | 1.031 | 1.009 |
| `replay.bench_forms_attributes` | 3.730 | 3.757 | 12/24 | 0.945 | 1.017 | 0.988 |
| `replay.bench_forms_attributes_extra` | 7.656 | 7.223 | 15/24 | 0.883 | 0.970 | 0.946 |

The first run's 16.7% increase in count time shrank to 2.0% across paired runs. Looking up a single button by row took 4.6% longer by the same measure and was slower in 20 of 24 pairs. The medians differed by 0.18 µs for that lookup. Changes in the form submission cases were smaller than the timing variation between processes. The snapshot reader keeps the original tag positions for source queries. The fixed-work runs include that tracking even for ordinary queries.

## Reproduce

These runs used the [stream replay workspace](README.md#reproduce), Blood 0.0.25 (executable SHA-256 `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de`), Linux x86-64 and Intel Xeon Platinum 8573C.

| Input | Measured local revision | Corresponding integrated revision | Matched Blood sources |
| --- | --- | --- | ---: |
| Before | `8ec907e49b77d93764e10a017a06ce4bb41bd392` | `ad1bf7ce44d38cc65ad142cd6ab825f93ca57ea1` | 371 |
| After | `1aa94b9e158902f28c2060355c967dd5f41c7235` | `60fec194f1277d58da436920a676d0657f4a71e2` | 375 |

Copy the direct `*.blood` files, including manifests, from each named directory into the workspace. Keep `pkg/pulse` and `pkg/pulse/phoenix` from the relevant integrated revision. Omit `pages.blood`, `pages_tests.blood`, `pages_query_tests.blood`, `query.blood`, `completion.blood` and `completion_tests.blood` where present in `pkg/pulse/phoenix`. Those files were developed separately. Use `pkg/channels`, `pkg/presence` and `pkg/pubsub` from `a323a2f1aabdadfe2afa203f228caba13e6d115a`. Keep the `html` lock entry for Blood commit `427981f4d5a53da52eaa1f70b75170bd23c2de46`.

For `bench/replay`, use that same integrated revision, omitting `query.blood` and `completion.blood`. Use the package manifest from `1229645a0519f74f6013eb6bd8298834542ce276` (blob `cf9df870c7c7487443432ccaaf4d1f94a7e164ce`). The source files in the measured workspaces matched this selection by Git blob.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood bench bench/replay --frozen --samples 9 --warmup-ms 20 --min-ms 50 --json > replay.json
```

For fixed work, add `driver` to each workspace and copy [the driver and manifest](FORMS.md#reproduce-the-fixed-work-runs) unchanged. Build `formrun.main` using `--frozen --opt 3` with the same environment and CPU settings. Use the same Python command from that document, replacing `wider` with `before`, `small` with `after`, `build/form-` with `build/snapshot-form-` and the five repetitions of the two orders with six. For the repeat, reverse the order of both tuples and change the output file to `build/snapshot-form-repeat.json`.

| Fixed-work executable | SHA-256 |
| --- | --- |
| `snapshot-form-before` | `d425deb1b50d11392571383216954f27096bc9354d3e957a2dcd5a3d7c577905` |
| `snapshot-form-after` | `542778f47abf31f66d2eb4bd383c2d2e4b8f55fe0718b3763a5efd2b0b695b1b` |

## Returning the tag position separately

Reading an element's source requires the opening tag offset, even when a comment precedes the actual tag. The original reader returned the parsed tag and this position in a tuple. The [current reader](../../pkg/pulse/phoenix/test_form_tags.blood) returns just the tag and updates a caller-owned index alongside the position after the tag. This keeps the returned value small for every tag, including those outside the requested element.

The [three-build run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/snapshot-form-triples.json) and [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/snapshot-form-again.json) use the same fixed-work driver. **Before** has no element-source support. **Tuple** is the initial implementation called `after` in the previous runs. **Cursor** is the revised reader. Every ordering of the three executables ran three times in each experiment. The repeat reversed the starting order.

The time columns are medians of the 36 per-process medians for each build. For each group of three, we divided the cursor median by the tuple median and also by the original baseline median. The ratio columns report the median of the per-group ratios. The final column counts how often the cursor was faster than the tuple.

| Benchmark | Before µs | Tuple µs | Cursor µs | Cursor/tuple first | Cursor/tuple repeat | Cursor/tuple overall | Cursor/before overall | Cursor faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_forms_count_forty` | 117.980 | 120.202 | 117.026 | 1.002 | 0.946 | 0.995 | 1.007 | 20/36 |
| `replay.bench_forms_observe_forty` | 3.807 | 4.052 | 3.856 | 0.964 | 0.949 | 0.959 | 1.011 | 26/36 |
| `replay.bench_forms_id_forty` | 134.188 | 138.888 | 133.152 | 0.981 | 0.947 | 0.972 | 0.993 | 24/36 |
| `replay.bench_forms_row_forty` | 135.606 | 141.845 | 136.317 | 0.966 | 0.970 | 0.967 | 0.998 | 27/36 |
| `replay.bench_forms_attributes` | 3.406 | 3.562 | 3.576 | 0.995 | 0.994 | 0.994 | 0.992 | 18/36 |
| `replay.bench_forms_attributes_extra` | 7.048 | 7.051 | 7.137 | 0.997 | 0.993 | 0.995 | 1.004 | 20/36 |

On these inputs the cursor reduced single-button lookup time by 4.1% compared with the tuple and was faster in 26 of 36 groups. The two submission paths improved by 2.8% and 3.3%. Counting buttons and reading 16- and 32-attribute pickers changed by less than 1% relative to the tuple. All six median ratios relative to the pre-snapshot reader were within 1.1% of one, rounded to three decimals. Checksums, allocations, allocated bytes and buffer copies matched in every group. We kept the cursor for the improvements on ordinary lookups and submissions.

### Repeat the three-build run

Use the two workspaces and fixed-work driver above. For the third executable start from the tuple version, then replace only these files in `pkg/pulse/phoenix` from `65c4b571f15c62567e607e6f6dcee673498dcdac` (integrated as `809ee76167f233a5447572857a82be53cdfd5505`).

| Source | Git blob |
| --- | --- |
| `test_form_tags.blood` | `70fcaa75193e4e46aa8455b67ca0abfaa87c1425` |
| `test_form_controls.blood` | `23cfd8116fb4e412568d190e561da744698a8dfd` |

Build `snapshot-form-cursor` the same way. Its SHA-256 is `078279f2a6589841e9c62198f512c7841a58d9d87af55ba452ec12e562026c0c`. Add `cursor` to the list of executables and Python's `itertools` to the imports. Run the loop with `for order in list(itertools.permutations(["before", "after", "cursor"])) * 3:`. For the repeat, use `["cursor", "after", "before"]`. Save the two JSON outputs separately.
