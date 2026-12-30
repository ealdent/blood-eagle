# LiveView updates and Presence snapshots

In a 40-row review, sharing repeated markup cut the join message by **71%** and an edit by **37%**. A user saw the same initial HTML. The 95th percentile wait for an edit increased by 1.35 ms on the larger page. The smaller wire messages also took extra allocations to build. A subsequent allocator change recovered most of the additional heap traffic on the edit.

## Editing a row with a running total

We built the plain rows and shared rows from clean checkouts on Blood 0.0.24. Both used Linux on a Xeon Platinum 8573C with a four CPU quota, four runtime threads, Node 24.22.3, Chromium 156.0.8078.79 and the example's pinned Phoenix 1.8.19 and LiveView 1.2.0 client. We paused other builds. The browser and server shared the host. Each of four paired trials reversed the previous order. A trial started a new server for each build, then a new browser context for each page size.

The [browser driver](../../../tests/pulse/phoenix-bench.mjs) clicks the first row's star and waits for its state and the summary count to change together, with the pending indication cleared. It checks one join and one patch per click. This is a synthetic click to observed DOM change on loopback. It excludes painting. There were ten warmups and 100 timed clicks per page for **1,600 timed edits**. The table uses the median of four run medians, median of their nearest-rank p95s and the largest single wait. Raw samples are in the [eight `summary-*.json` files](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4985ca2).

| Rows | Revision | HTML bytes | Join bytes | Mean edit bytes | Median / p95 / max ms |
| ---: | --- | ---: | ---: | ---: | ---: |
| 3 | Plain | 7,085 | 7,214 | 2,402.18 | 2.65 / 5.15 / 9.3 |
| 3 | Shared | 7,085 | 5,414 | 1,515.18 | 2.45 / 4.10 / 6.7 |
| 40 | Plain | 49,391 | 55,170 | 2,403.18 | 4.70 / 6.60 / 72.5 |
| 40 | Shared | 49,391 | 15,815 | 1,515.18 | 4.45 / 7.95 / 213.5 |

The [encoder](../../../pkg/pulse/phoenix/STREAMS.md#share-repeated-row-markup) emits the literals once per batch. A stream still sends a complete replacement row on edit. The [summary component](../../../examples/pulse/phoenix/summary.blood) keeps field state and sends just the changed total. The experiment changes both together. It does not isolate their individual savings. Message bytes exclude WebSocket framing. The initial HTML excludes three separate, unchanged JavaScript resources of 3,663, 59,290 and 238,928 bytes. Four pairs with long outliers are insufficient to attribute a change in scheduling or tail latency to the encoder.

## Server allocations

Separate [native joins](../../../examples/pulse/phoenix/review_bench.blood) and [edit benchmarks](../../../examples/pulse/phoenix/review_mark_bench.blood) count allocation calls and cumulative heap bytes per operation, including freed storage. They ran alongside compilation in workspaces limited to the relevant packages. Treat the timings in these files as diagnostic only. These measurements use the corresponding example before sharing ([plain](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4985ca2/phx-motion-work-review.json), source at `2231a6f`), [shared](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4985ca2/phx-row-work-review.json) and [shared with bounded scratch](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4985ca2/phx-scratch-work-review.json) on top of the same shared example. The scratch version uses the interpolation change. The browser results above precede that change.

| Operation | Plain calls / bytes | Shared calls / bytes | With scratch calls / bytes |
| --- | ---: | ---: | ---: |
| 40-row join | 297 / 203,812 | 641 / 284,385 | 561 / 245,345 |
| Construct 40-row join payload directly | 67 / 104,364 | 187 / 119,825 | 107 / 80,785 |
| Construct 40-row reset payload directly | 57 / 99,510 | 177 / 114,883 | 97 / 75,843 |
| Save star and refresh total | 50 / 19,854 | 69 / 22,727 | 63 / 19,935 |

A short row can now use a fixed temporary buffer for up to 1,024 literal bytes and 64 cuts. Larger inputs spill to owned storage. This brings direct payload construction below the original byte count. The full join still allocates about 20% more bytes than plain rows.

## Presence snapshots

[Presence](../../../pkg/presence/) groups devices by key before sending JSON. Writing adjacent records directly and reserving extra buffers for keys that reappear changed costs even for the same public result. The [fixture](../../../bench/layers/presence_writer.blood) uses a 1 MiB output ceiling. These samples compare the [original writer](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4985ca2/presence-matched.json) at `76e31d4` to the [new writer](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4985ca2/presence-final.json) at `3e8a89b`.

| Occupancy | Earlier calls / bytes | Direct calls / bytes |
| --- | ---: | ---: |
| 512 keys with one device each | 538 / 197,395 | 21 / 104,296 |
| 16 keys with four adjacent devices each | 43 / 8,448 | 12 / 5,896 |
| Same devices in round-robin order | 43 / 8,448 | 30 / 8,376 |
| 64 keys with 900-byte notes | 80 / 138,774 | 20 / 88,264 |
| 64 keys, only the first has a 1,800-byte note | 80 / 22,384 | 19 / 22,720 |

The outlier still needs 336 more heap bytes despite fewer calls. Interleaving devices also erodes most of the byte savings. A single average would conceal those cases.

## Reproduce

Run the relevant commands from each checkout. The release binaries had SHA-256 digests `a0014b6be116cef0cbc033e6054dc4dc377bdc2cd9a03d0e69541d5cb033b0c6` (plain) and `64b2c8fa7693a0aa7e373361e7c50291aba892f08e224f93f073ba6ae378f131` (shared). Keep output outside versioned paths so the driver can report checkout cleanliness.

```sh
mkdir -p build
blood pkg fetch --frozen
npm ci --prefix examples/pulse/phoenix --ignore-scripts --no-audit --no-fund
BLOOD_THREADS=3 blood build phxboard.main --all-errors -o build/phxboard
BLOOD_THREADS=4 node tests/pulse/phoenix-bench.mjs build/phxboard 100 --summary > build/summary.json
blood bench examples/pulse/phoenix -k review_ --samples 15 --min-ms 100 --json
BLOOD_RT_LOCKDEP=strict blood bench bench/layers -k presence_ --samples 3 --warmup-ms 1 --min-ms 1 --json
```

From the repository root, run `python3 bench/raw.py fetch` to restore the archived samples.
Then run `python3 bench/results/4985ca2/summarize.py` to verify the browser samples and print all three comparisons. Run `python3 tests/cluster/presence_allocations.py bench/results/4985ca2/presence-final.json` to check the Presence budgets.
