# Concurrent HTTP/2 uploads, page edits and socket admission

Blood 0.0.24, Linux on a Xeon Platinum 8573C with a four CPU quota. The client and server shared the host. We kept other Blood builds off the host for the network runs. The LiveView microbenchmarks ran separately with competing builds. [summarize.py](summarize.py) reads the [archived results](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087) after you fetch them.

## A single HTTP/2 connection

Two loops request worker health replies. A third stream is absent, stalled after sending 16 MiB to disk without END_STREAM, or uploading a series of 8 MiB files of unknown length. The [driver](../../../tests/intake/load.mjs) waits for the staged size before timing the stall, checks the active writer count on every stalled reply and finishes the held request after timing. It checks file receipts, health responses and cleanup. The server has two writer slots. Each case starts a fresh server, warms up with 40 requests and rotates through the three scenarios across rounds.

Medians of five 1.5 s runs per case from [long-http2.json](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/long-http2.json). Latencies are medians of per-run percentiles. The last upload may finish after the health loop. Its time is included in the file rate and server CPU calculation. CPU comes from Linux scheduler counters for the server threads. RSS is the process resident set size. The paused delta compares the warmed process to the same process immediately after staging, before releasing the body.

| Connection | Upload | Health/s | Health median / p95 / p99 µs | File MiB/s | CPU cores | Peak RSS KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Clear | Idle | 9,594 | 145 / 421 / 962 | — | 0.414 | 3,644 |
| Clear | Paused | 9,985 | 144 / 378 / 678 | — | 0.433 | 4,008 |
| Clear | Active | 9,121 | 153 / 426 / 1,314 | 175.3 | 0.942 | 4,080 |
| TLS | Idle | 10,355 | 148 / 391 / 663 | — | 0.429 | 4,192 |
| TLS | Paused | 10,278 | 149 / 367 / 668 | — | 0.459 | 4,480 |
| TLS | Active | 7,122 | 213 / 517 / 919 | 154.5 | 0.870 | 4,548 |

The 16 MiB pause added a median 460 KiB of resident memory in cleartext and 272 KiB over TLS. Temporary storage and the kernel page cache are outside that figure. Both health loops kept making progress. Sharing the encrypted connection with active file traffic cost about 31% of health throughput in this run. Compare the [first three 1.2 s runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/http2.json), where encrypted health throughput went from 8,023/s to 7,091/s and cleartext p95 varied more. Across both runs the client checked 592,815 timed health responses, 434 active transfers and 16 held uploads. The shared CPU, Node client, file system and short measurement intervals limit comparisons of small differences.

## A page of versioned edits

The [library driver](../../../tests/library/batch_bench.py) saves the same titles and authors with updated years. It alternates between one JSON POST and sequential conditional PUTs on one persistent connection. Both paths update each version. A batch validates all edits, orders locks by ID and runs one transaction. A successful batch replies with a count. Each PUT commits independently, checks the HTTP precondition and returns the full row. Use PUTs when independently visible results and individual retries are the desired behavior.

Each cell shows the median / nearest-rank p95 of 60 complete page saves in milliseconds. One warmup of each operation, setup and the subsequent GET comparing all returned rows and versions are outside the timed samples. Each size starts with a fresh database and one repository owner. The PostgreSQL 17.12 server runs locally. These are end-to-end measurements, including client serialization and response checks, with different numbers of requests, transactions and response bytes.

| Database | Rows | Atomic ms | Sequential ms | Sequential / atomic median |
| --- | ---: | ---: | ---: | ---: |
| [SQLite](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/sqlite.json) | 1 | 0.40 / 0.74 | 0.45 / 0.80 | 1.12× |
| SQLite | 8 | 0.53 / 0.96 | 4.01 / 5.96 | 7.52× |
| SQLite | 32 | 0.82 / 1.14 | 14.99 / 21.09 | 18.37× |
| [PostgreSQL](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/pg.json) | 1 | 1.14 / 1.81 | 1.24 / 1.74 | 1.08× |
| PostgreSQL | 8 | 1.64 / 8.63 | 9.72 / 24.47 | 5.93× |
| PostgreSQL | 32 | 3.13 / 5.22 | 39.48 / 56.56 | 12.63× |

The occasional slower PostgreSQL result with eight rows is visible in the p95. Keep the timings separate from [the contention test](../../../tests/library/postgres.py), which holds a row lock and forces two application processes to submit overlapping edits in opposite orders.

## Named WebSocket and long-poll mounts

The [socket driver](../../../tests/chat/mount_bench.py) compares one fixed path to a compiled table with both literal and parameterized paths. Each executable ran three times with the table disabled, enabled, enabled and disabled per run. Each phase took 12 warmups followed by 1,500 timed operations per scenario. Values are medians of six phase results. WebSocket includes upgrade and close. Long polling includes POST and GET on a persistent connection. CPU measures only the main listener thread. The table summarizes 144,000 checked operations across the `long-*` socket files. We also kept the first pass at 300 samples per phase, another 28,800 operations.

| Operation | Older median / p95 µs | Revised median / p95 µs | Older / revised listener CPU µs |
| --- | ---: | ---: | ---: |
| HTTP health, fixed | 122 / 242 | 137 / 298 | 31.0 / 38.0 |
| HTTP health, table enabled | 133 / 281 | 129 / 274 | 34.1 / 31.7 |
| Upgrade, fixed | 139 / 288 | 146 / 342 | 48.8 / 51.8 |
| Upgrade, table literal | 146 / 328 | 145 / 308 | 56.0 / 49.3 |
| Upgrade, table capture | 147 / 326 | 148 / 343 | 53.4 / 58.7 |
| Poll, fixed | 176 / 341 | 173 / 356 | 36.5 / 35.3 |
| Poll, table literal | 176 / 347 | 173 / 361 | 39.0 / 36.6 |
| Poll, table capture | 171 / 327 | 175 / 349 | 36.1 / 35.5 |

Reusing matched spans and borrowed headers gives mixed results. On the revised build the listener took 50–147 µs per captured upgrade across phases. The matching code shares work, but we cannot infer a consistent latency improvement from these runs. Other changes landed between these builds, including worker admission and Presence updates. A table buys multiple configured mount points, named captures and exact paths on resumed polls. Keep the fixed default when the application uses a single path.

## LiveView allocations

These [Field log](../../../examples/pulse/phoenix/) Blood benchmarks used 15 samples per case. Timings include scheduler noise from separate builds. Compare allocations and total heap bytes per iteration. The values measure allocation traffic, independent of how long memory stays live.

| Work | Allocations | Heap bytes |
| --- | ---: | ---: |
| [Reset twelve rows](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/phx-window-repeat.json) | 19 | 4,626 |
| Slide six rows | 13 | 3,234 |
| [Tally round trip before typed async state](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/phx-async-before.json) | 204 | 58,372 |
| [Tally round trip with retry and retained pages](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/phx-async-tally.json) | 167 | 61,784 |
| Species calculation alone, both builds | 8 | 6,072 |
| [Three channel entries](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/phx-external-compare.json) | 49 | 3,948 |
| Three entries staged through an application uploader | 94 | 9,694 |

The tally state saves allocation calls and uses more bytes. The external path adds app-supplied destinations, an independent writer and verified completion receipts. The upload fixtures include admission, preflight, reverse-order delivery and final validation. No browser, network or external storage service was timed.

## Reproduce

The HTTP/2 binary was built in the upload working copy integrated at 39fc52c. The library changes landed at b7b17a0. The socket builds correspond to the separate chat changes integrated at 7a3a1f3 and 1613457. The precise executables differ from a combined rebuild. The two socket SHA-256 values were `d0be9733d096ca16999793e0a22c5b19885136ebd32fcf0ce4d923148d97f373` and `fea9c06be0dcb37d44ffca7559807211fa35415144243cbacb2bc4bfa70baab2`. The HTTP/2 and database JSON files carry their own binary hashes.

Run the matching client driver against each build. Set `PG_BINDIR` to the PostgreSQL server and client binary directory if `pg_config` is unavailable. The window and tally snapshots correspond to the Field log changes at `2cf56af` and `016dfc9`. The application uploader comparison corresponds to `6284087`.

```sh
mkdir -p build
blood build intake_demo.main -o build/receive
blood build library.main -o build/library
blood build chat.main -o build/chat
export BLOOD_THREADS=4
node tests/intake/load.mjs build/receive 1500 5
python3 tests/chat/mount_bench.py build/chat --samples 1500
python3 tests/library/batch_bench.py build/library --rounds 60
python3 tests/library/batch_bench.py build/library --rounds 60 --postgres
for name in window_ tally_ upload_
do
    blood bench examples/pulse/phoenix -k "$name" --samples 15 --min-ms 100 --json
done

# Analyze the archived samples
python3 bench/raw.py fetch
python3 bench/results/6284087/summarize.py
```
