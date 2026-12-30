# Applying two edits to a displayed stream

A native test can now simulate a [viewport callback](../../pkg/pulse/phoenix/TESTING.md#scroll-a-paged-stream) after moving, removing or restoring rows. The client keeps the opening tag of a paged stream so it can read the event names and target from the response. Ordinary streams need no extra stored markup.

This work exposed a second copy of every displayed row during [replay](../../pkg/pulse/phoenix/test_rows.blood). The client stages a copy of the updated component so a malformed response leaves the old display intact. The stream can take ownership of those staged rows. The [failure test](../../pkg/pulse/phoenix/viewport_tests.blood) deletes one row, rejects a bad insertion and verifies that the original edge is still active.

For matching and submitting [forms in forty rows](FORMS.md), compare a scoped lookup with finding the control by ID.

For work that should leave a page free to handle edits, compare [immediate and deferred pushes](COMPLETION.md).

For server-side file selection, see [the three-file admission comparison](ADMISSION.md). To compare early processing with a group transaction, see [peak retention and allocation costs](CONSUME.md).

For the cost of validating and borrowing the current stream row ID, see [the fixed replay comparison](ROW_IDS.md).

## Measurements

The [fixture](stream.blood) mounts a paged weather list and applies two decoded edits to its third row. It changes the reading to **Clear**, then **Sunny**. It reads the current component ID and checks the final length and reading. Only the two edits and ID lookup run inside the timed loop. Rendering, JSON decoding, transport, scrolling and final assertions are outside the loop.

Each cell shows [before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/before.json) → [after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/after.json) per pair of edits. The new path includes viewport metadata. Heap bytes include temporary allocations. Times are medians on a shared host with concurrent builds. Use the allocation counts to compare these native test costs. Neither run measures server latency or a browser.

| Rows | Blood benchmark | Allocations | Heap bytes | Buffer copies | Median µs |
| ---: | --- | ---: | ---: | ---: | ---: |
| 6 | `replay.bench_client_stream_six` | 54 → 36 | 6,608 → 5,296 | 24 → 12 | 4.05 → 3.49 |
| 40 | `replay.bench_client_stream_forty` | 190 → 104 | 28,176 → 16,080 | 24 → 12 | 7.65 → 5.49 |

The 40-row run’s slowest sample rose from 9.63 µs to 36.56 µs. With nine samples on a shared machine that outlier also sets the reported p95. These timings do not establish a tail-latency improvement.

## Reproduce

Run the package on its own to keep the native benchmark driver small.

```sh
blood test bench/replay --engine native
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood bench bench/replay --frozen -k client_stream --samples 9 --warmup-ms 20 --min-ms 50 --json > replay.json
```

The saved runs used Blood 0.0.25, store vintage `#e480e909`, on Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C. The Blood executable SHA-256 was `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de`.

| Input | Measured Git commit | Git blob of `pkg/pulse/phoenix/test_rows.blood` |
| --- | --- | --- |
| Before | `f78350dbd8a107d4a0054dffedae288d18ba2dea` | `dcbd92eece3fdbc452e4d4dc942989e4c2d3bcd6` |
| After | `dd903b553f8affbeda48830f3eedc088c7e4bf5f` | `8b4304f3808ae93994b9ad1f0151b7712b8c99b0` |

The measured commits predate integration into the main branch. Both runs used this package’s [manifest](package.blood) and [source](stream.blood), Git blobs `cf9df870c7c7487443432ccaaf4d1f94a7e164ce` and `ea9a8d0bae2e03c8ca29df6f3ecac089d33dcf81`.

To reconstruct the two workspaces from the integrated commits, copy the direct `*.blood` files in each named directory, including each package manifest. Preserve the directory layout.

1. Use `pkg/pulse` and `pkg/pulse/phoenix` at `7eed0932c0be36a5e9430d13ea69af2ae3bc19dd` for **before** or `39692e0256796a3182378f1d25bb15adfb65f9b9` for **after**. Exclude `pages.blood` and `pages_tests.blood` from `pkg/pulse/phoenix`. The measured branch omitted that separate feature.
2. For both runs, take `pkg/pubsub`, `pkg/presence` and `pkg/channels` from `a323a2f1aabdadfe2afa203f228caba13e6d115a`. The integrated branch included independent changes to presence and channel delivery.
3. Add `bench/replay` from `2916b5a6f6aa69a84a91141cbcf87a2150e2e11f` and retain the `html` entry from `package.lock` at `427981f4d5a53da52eaa1f70b75170bd23c2de46`.

All 334 framework file paths and Git blobs before the change and 335 after it matched the corresponding measured workspace. The runs used this workspace definition.

```blood
Workspace { toolchain: "0.0.25", members: ["pkg/pulse", "pkg/pulse/phoenix", "pkg/pubsub", "pkg/presence", "pkg/channels", "bench/replay"] }
```

See also [read-only hook replies](QUERY.md) for the cost of answering a connected page without rendering a patch.
