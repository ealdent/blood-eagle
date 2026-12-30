# Component targets in the Field log

The [summary](../../examples/pulse/phoenix/summary.blood) asks its projection for the numeric ID of the review list. The [row markup](../../examples/pulse/phoenix/review.blood) uses that ID three times in `phx-target` and once in the command behind **Hide**. It used to repeat the same CSS selector four times. A component ID belongs to one projection, so the page rebuilds these controls on each mount. A stable selector still works for addressing elements by ID or class.

The [stock client benchmark](../../tests/pulse/phoenix-bench.mjs) saves a star and waits until that button and the summary count have both changed. The saved-star form still targets the list through the same CSS selector. The rewritten row, including its four review actions, travels in the response. This measures the effect of carrying shorter targets in rendered markup. The [browser tests](../../tests/pulse/phoenix.test.mjs) separately exercise clicks on the numeric targets.

## Bytes

| Rows | Target | Initial HTML | Join replies | Mean saved-star reply |
| ---: | --- | ---: | ---: | ---: |
| 3 | CSS selector | 7,297 | 5,688 | 1,515 |
| 3 | Component ID | 6,745 | 5,504 | 1,331 |
| 40 | CSS selector | 49,603 | 16,305 | 1,515 |
| 40 | Component ID | 42,243 | 16,121 | 1,331 |

The first document saved 184 bytes per sighting. LiveView already shares static markup across the list, so the join saved just 184 bytes at either size. Each star reply was 184 bytes smaller on average. These sizes exclude transport framing. The driver checks for two changed components on every edit. The [before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/target-before.json), [after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/target-after.json) and [eight alternating pairs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/target-pairs.json) agreed on all twelve sizes.

## Timing

Each invocation measured 20 clicks after ten warmups at each size. The first two invocations on this shared host showed a slowdown. The 40-row median rose from 6.9 to 14.5 ms and the three-row median rose from 9.0 to 18.3 ms. We repeated the two builds as adjacent pairs and reversed their order each time.

| Rows | Target | Median of eight run medians, ms | Pooled p50, ms | Pooled p95, ms | Pooled p99, ms |
| ---: | --- | ---: | ---: | ---: | ---: |
| 3 | CSS selector | 8.95 | 10.3 | 30.1 | 94.1 |
| 3 | Component ID | 8.45 | 8.5 | 16.1 | 17.3 |
| 40 | CSS selector | 7.90 | 8.3 | 32.0 | 156.5 |
| 40 | Component ID | 7.35 | 8.4 | 30.2 | 94.0 |

The pooled columns combine 160 measured clicks per build and size, using nearest ranks. Dividing the numeric-target median by the selector median for each pair gave a median ratio of 0.851 at 3 rows (5 of 8 pairs faster) and 0.885 at 40 rows (6 of 8 pairs faster). The original slowdown did not recur consistently. Individual timings varied widely. At 40 rows the pooled medians are within 0.1 ms. The repeatable benefit here is smaller markup.

## Native allocation counters

These [before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/target-before-bench.json) and [after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/target-after-bench.json) Blood runs executed all 153 Field log cases. Each used three short samples to check memory costs. Concurrent work makes their timing unsuitable for speed comparisons. Counts are per iteration.

| Blood benchmark | Allocations, both | Heap bytes with CSS selector | Heap bytes with component ID | Buffer copies, both |
| --- | ---: | ---: | ---: | ---: |
| `phxboard.bench_review_join_forty` | 562 | 245,869 | 245,613 | 0 |
| `phxboard.bench_review_join_forty_payload` | 107 | 81,245 | 81,181 | 0 |
| `phxboard.bench_review_mark_one` | 43 | 9,950 | 9,886 | 0 |
| `phxboard.bench_review_saved_star` | 47 | 17,319 | 17,255 | 22 |
| `phxboard.bench_review_reset_forty` | 513 | 227,451 | 227,195 | 0 |

## Reproduce

The runs used an Intel Xeon Platinum 8573C, Chromium 156.0.8078.79, the application lockfile with Phoenix 1.8.19 and LiveView 1.2.0, and Blood 0.0.25 (executable SHA-256 `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de`). The server used a development build. The driver, browser and server shared CPU 0 at nice level 8. Other builds ran on this machine.

| Binding | Measured local revision | Integrated Pulse and Field log revision |
| --- | --- | --- |
| CSS selector | `a3882f85c7d4d45240375aa82674daa9a247d1a8` | `c20867713ea42e619ba75fd80b7b5182f83ee904` |
| Component ID | `8ec907e49b77d93764e10a017a06ce4bb41bd392` | `ad1bf7ce44d38cc65ad142cd6ab825f93ca57ea1` |

- `phxboard-cids-before` SHA-256 `e28047c1a9ba0423c610a127bc27fca0a46bdd9c3c2801dc607f63e4affce1fa`
- `phxboard-cids` SHA-256 `fac4434e8334da3ed4ac72ca9967d529f86ce5d8b37255c4d22af377f6ebb24f`

To reconstruct the measured application from published commits, start with `a323a2f1aabdadfe2afa203f228caba13e6d115a`. Take `pkg/pulse` and `examples/pulse/phoenix` from the respective integrated revision. Omit `pages.blood`, `pages_tests.blood`, `pages_query_tests.blood` and `query.blood` in `pkg/pulse/phoenix`. These belonged to separate work. All Blood, CSS and JavaScript sources under these paths and the benchmark driver matched by Git blob after those exclusions. The local branch also registered an independent `bench/replay` member in `workspace.blood`.

Use one clean checkout per build. The driver records the checkout's revision and whether it contains local changes. Run these commands with `binary` set to the corresponding name above. To repeat the comparison, run the last command in both checkouts, alternating which one goes first for all eight pairs.

```sh
mkdir -p build
npm ci --prefix examples/pulse/phoenix --ignore-scripts
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood build phxboard.main --dev --frozen -o "build/$binary"
taskset -c 0 nice -n 8 blood bench examples/pulse/phoenix --frozen --samples 3 --warmup-ms 1 --min-ms 1 --json > build/board.json
taskset -c 0 nice -n 8 node tests/pulse/phoenix-bench.mjs "build/$binary" 20 --summary
```
