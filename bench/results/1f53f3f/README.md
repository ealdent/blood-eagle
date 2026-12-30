# Following a saved LiveView edit across four releases

A star on the summary page changes the button, the total and the authoritative record behind the page. It also affects what the user will see after leaving the summary. The client needs the visible changes immediately. The server can update a hidden page's state without preparing an HTML reply for it.

We followed this path through four checkpoints. Other features also landed between checkpoints, including HTTP form handoff support. The timings compare releases as a whole. The operation-level counters explain which allocations moved.

| Checkpoint | What changed |
| --- | --- |
| 3e8a89b | The original streamed rows repeated their markup. |
| 4985ca2 | Rows share repeated markup and the report sends only the changed total. |
| f5ae5ea | Common interpolation sizes use bounded temporary buffers. |
| 1f53f3f | A disconnected projection advances without constructing a reply to discard. |

## Waiting for both updates

The [driver](../../../tests/pulse/phoenix-bench.mjs) uses the application's released Phoenix 1.8.19 and LiveView 1.2.0 client in Chromium 156.0.8078.79 with Node 24.22.3. It checks one connection join, two component targets in each patch, and the updated button state and counter after each synthetic click. Latency ends when the DOM changes and the pending markers have cleared. Layout and screen painting can take longer.

We used a fresh server per build per round and a new browser context at three and then forty rows. Eight rounds gave each build two turns in each position and two turns immediately following each other build within a round. Each size had ten warmups and 100 timed edits per visit. This gives **6,400 validated timings** with matching client scripts across all builds. The [previous four-pair experiment](../4985ca2/) is separate.

HTML is the initial document and excludes the separately loaded scripts of 3,663, 59,290 and 238,928 bytes. Join and edit sizes count WebSocket text before framing. The latency table takes medians of eight within-run p50 and p95 values. Each p99 is the nearest rank across all 800 events in the row. Max reports the single slowest event.

| Rows | Revision | HTML B | Join B | Mean edit B | Median / p95 ms | Pooled p99 / max ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 3 | 3e8a89b | 7,085 | 7,214 | 2,402.18 | 2.90 / 4.90 | 10.1 / 89.1 |
| 3 | 4985ca2 | 7,085 | 5,414 | 1,515.18 | 2.50 / 4.25 | 6.4 / 61.2 |
| 3 | f5ae5ea | 7,085 | 5,414 | 1,515.18 | 2.55 / 6.45 | 15.1 / 42.3 |
| 3 | 1f53f3f | 7,085 | 5,414 | 1,515.18 | 2.60 / 4.60 | 9.7 / 50.4 |
| 40 | 3e8a89b | 49,391 | 55,170 | 2,403.18 | 4.10 / 6.75 | 10.8 / 23.8 |
| 40 | 4985ca2 | 49,391 | 15,815 | 1,515.18 | 3.90 / 6.50 | 13.0 / 28.2 |
| 40 | f5ae5ea | 49,391 | 15,815 | 1,515.18 | 4.65 / 10.15 | 21.2 / 54.7 |
| 40 | 1f53f3f | 49,391 | 15,815 | 1,515.18 | 4.10 / 7.60 | 15.0 / 30.0 |

With forty rows, the latest release removed 71% of the join and 37% of the edit bytes. Overall median click latency was unchanged. The p95 went up 0.85 ms and pooled p99 went up 4.2 ms. For three rows the two medians improved slightly. The small sample of runs leaves timing differences uncertain. Within each round, the forty-row p95 difference between final and original varied from −2.8 to +4.7 ms, with a median of +1.8 ms. Pairing the observations before taking the median answers a different question than subtracting the two table entries. The data supports using this path for smaller messages, with no guaranteed improvement in browser latency.

## Server heap costs

The native [saved star fixture](../../../examples/pulse/phoenix/review_mark_bench.blood) includes the hidden log, visible row and running total. The [earlier counters](../4985ca2/) and [final counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1f53f3f/phx-fused-work-all.json) report cumulative allocated bytes per iteration, including freed storage. We ran these focused workspaces concurrently with other work. The allocation counts are comparable. Timing was affected by other work.

| Per saved star | Allocation calls | Heap bytes |
| --- | ---: | ---: |
| Plain rows | 50 | 19,854 |
| Shared markup | 69 | 22,727 |
| Bounded temporary space | 63 | 19,935 |
| Advance hidden page without creating a reply | 47 | 16,479 |

This saves 17% of the original edit heap traffic. The final full join still uses 245,345 bytes compared with 203,812 originally. Use [detached updates](../../../pkg/pulse/phoenix/#update-a-page-while-it-is-inactive) only when the page will next be fully mounted. A client expecting incremental changes must receive its diffs and commands. Run `blood bench examples/pulse/phoenix -k review_ --samples 15 --min-ms 100 --json` to repeat the operation benchmark.

## Reproduce

All four clean checkouts ran on the same Linux host with a four CPU quota on a Xeon Platinum 8573C and Blood 0.0.24. Other compilations and experiments were paused. The [measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1f53f3f/boards.json) include full Git revisions, SHA-256 digests of the four executables, run order and individual event sizes and timings. Keep the output file outside the measured checkouts or under a Git-ignored build directory.

From each checkout at the corresponding revision, install the example's client dependencies, fetch the locked packages and build the release.

```sh
mkdir -p build
npm ci --prefix examples/pulse/phoenix --ignore-scripts --no-audit --no-fund
blood pkg fetch --frozen
BLOOD_THREADS=3 blood build phxboard.main --all-errors -o build/phxboard
```

Run the comparison from this checkout, substituting your four directories. The harness sets `BLOOD_THREADS=4` for each server and verifies clean revisions and executable hashes before and after testing. The second command recalculates the tables from the published data.

```sh
python3 bench/pulse_compare.py build/boards.json ../3e8a89b ../4985ca2 ../f5ae5ea ../1f53f3f

# Analyze the archived samples
python3 bench/raw.py fetch
python3 bench/pulse_compare.py bench/results/1f53f3f/boards.json
```
