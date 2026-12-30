# Isolation across HTTP versions, SQLite contention and LiveView updates

Every fast request in **480 pairs** completed before its delayed partner. For SQLite-backed requests, limiting write admission as well as separating readers kept the median GET at **1.66 ms** during a 450 ms write lock. The same GET on the shared HTTP pool took **461.71 ms**.

## Repeating the original HTTP benchmark

[The fixed-count driver](../../requests.py) checked [14,400 responses](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/requests.json) with zero errors. It starts a fresh process, warms each connection with three requests and distributes 150 measured requests across the clients. Each client waits for its last reply before sending the next. Rows are medians of three runs at eight clients. All adapters used the same optimized catalog image. The bounded adapter allows eight workers and 32 admitted requests.

| Workload | Synchronous requests/s | Pooled requests/s | Synchronous p95 ms | Pooled p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Present, missing and invalid IDs | 2,538 | 2,867 | 9.03 | 5.17 |
| All lookups delayed by 10 ms | 94 | 682 | 146.29 | 12.68 |
| Delayed and invalid IDs | 190 | 624 | 64.14 | 12.95 |
| HTML | 2,237 | 2,071 | 8.50 | 7.16 |
| Fragment | 2,820 | 2,475 | 8.24 | 6.93 |
| Mixed IDs while a worker process runs | 2,469 | 2,365 | 7.02 | 7.88 |

In the third row the invalid ID bypasses storage. Looking at just those requests, p95 fell from **62.86 to 3.95 ms**. The [sustained benchmark](../2de0a0b/) uses a valid fast lookup and different client pacing. Keep the two comparisons separate. The pool has a cost with little concurrent work. At one client the first row fell from 3,990 to 1,567 requests/s. The raw file also includes the reference handler and per-path measurements.

## Stream and connection isolation

[The protocol driver](../../../tests/http2/bench.mjs) launched a 20 ms lookup and a fast request in each pair. Both clocks start at submission of the slow request. Each [case](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/protocols.json) ran 120 pairs with two server workers. For HTTP/2 alone the clients used two streams on one connection. The last two rows used separate connections to one TLS port with a shared worker budget.

| Delayed request | Fast request | Fast first | Fast p95 ms | Delayed p95 ms |
| --- | --- | ---: | ---: | ---: |
| HTTP/2 cleartext | HTTP/2 cleartext | 120 | 3.27 | 23.10 |
| HTTP/2 over TLS | HTTP/2 over TLS | 120 | 2.88 | 23.44 |
| HTTP/1.1 over TLS | HTTP/2 over TLS | 120 | 3.47 | 23.85 |
| HTTP/2 over TLS | HTTP/1.1 over TLS | 120 | 2.99 | 23.09 |

A shared budget still fills if both workers wait. These cases test overlap with one free worker. HTTP/1.1 replies on a single connection remain ordered.

## A stalled writer

Use one optimized Common Shelf executable throughout. A second SQLite connection holds a lock while a PATCH attempts to change book 1. A GET starts after the PATCH and the lock stays held for another 450 ms. Both drivers verify the version during the read, the final database row and the result of the mutation.

- [One write](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/locks.json). With one database owner all five reads finished after release. Median latency was 459.49 ms. With one, two and four independent readers every lookup returned version 1 before release, at median latencies of 1.31, 2.23 and 2.35 ms respectively. Every post-commit read returned version 2.
- [Twelve competing writes](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/saturation.json). With two readers and a shared HTTP pool, the lookup still waited a median of 461.71 ms. Giving writes eight admission slots and two workers kept six HTTP workers available for reads. All five GETs finished before release, with a median of **1.66 ms** and a maximum of 9.71 ms. Four writes were refused immediately, seven conflicted and one committed in each reserved run. Shared admission committed one and rejected eleven stale versions.

## A fixed mix without an external lock

[Shared admission](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/database.json) and [application defaults](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/split.json) each handled 28,800 checked requests. Each sample created 16 records, then eight warmed connections each issued 180 requests. Six read details, one read the first page and one repeatedly updated the same book using a fresh entity tag. Timing covers the slowest connection. Rows show median throughput and the median of the per-sample 95th percentile for each operation over five rounds. Reader order alternates by round. The two runs are sequential.

| HTTP pool | SQLite readers | Requests/s | Detail p95 ms | Page p95 ms | Update p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shared | 0 | 1,459 | 10.32 | 9.58 | 13.78 |
| Shared | 1 | 1,427 | 10.50 | 10.80 | 13.23 |
| Shared | 2 | 1,448 | 10.63 | 10.69 | 13.87 |
| Shared | 4 | 1,412 | 11.03 | 11.59 | 13.04 |
| Default, shared | 0 | 1,501 | 10.09 | 10.53 | 12.22 |
| Reserved | 1 | 1,292 | 11.31 | 11.43 | 13.46 |
| Reserved | 2 | 1,439 | 11.08 | 10.77 | 12.72 |
| Reserved | 4 | 1,346 | 11.95 | 10.96 | 14.90 |

**Keep two readers and the HTTP split for this application.** Two readers preserve a second lookup slot when a read stalls. The external lock test shows the cost of sharing every worker. The no-lock throughput ranges overlap. At two readers the reserved run varied from 1,085 to 1,583/s, compared with 1,262 to 1,812/s with a shared queue. Setting `BLOOD_LIBRARY_READERS=0` uses the original single-owner path. Setting `BLOOD_LIBRARY_SPLIT=false` shares HTTP admission without removing database readers.

## Updating one LiveView row

The [Field log](../../../examples/pulse/phoenix/) now prepares only the changed row or control for these events. [The native benchmark](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/projection.json) compares that path with the previous full render using the same page, operation and output format. At 40 rows a toggle fell from **82 allocations and 64,543 bytes to 18 allocations and 7,095 bytes**, matching the three-row case. A direct Blood patch took five allocations and 3,796 bytes. Form validation fell from 77 allocations and 62,503 bytes to 13 and 4,799. The native run shared CPU with builds. Use allocation counts only.

[The browser run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/stock.json) measured 100 toggles after ten warmups, using Chromium and the published Phoenix and LiveView clients. Timing starts at a synthetic click and ends at the patched DOM, excluding paint. Response length excludes framing. The initial page now includes file import controls, so the [earlier run](../2de0a0b/) has a different initial payload. These small local samples cannot establish a browser latency improvement.

| Rows | Initial document bytes | Join bytes | Mean reply bytes | Click to DOM p50 / p95 ms |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 6,586 | 6,946 | 1,272 | 4.0 / 12.0 |
| 40 | 46,396 | 51,486 | 1,272 | 3.7 / 7.7 |

## Reproduction

Integration checkout and [local executable hashes](SHA256SUMS). Linux on a four-CPU quota, Blood 0.0.23, Python 3.12.14, Node 24.22.3, Chromium 156.0.8078.79. The service measurements ran sequentially with project builds paused. Use the [benchmark guide](../../README.md) for prerequisites.

The release executables came from separate builds. The relevant source checkpoints are catalog-next, pool-release, dual-release and phxboard-2. The background worker reused an existing build. Its exact build revision was not recorded. The checkout fields in the raw files identify the driver workspace, including the separate Field log checkout before integration.

```sh
mkdir -p build
blood pkg fetch
blood build catalog.main -o build/catalog
blood build worker.main -o build/worker
blood build library.main -o build/library
blood build multiplex.main -o build/multiplex
blood build phxboard.main -o build/phxboard
npm ci --prefix examples/pulse/phoenix --ignore-scripts
unset BLOOD_THREADS BLOOD_WORKERS BLOOD_MAX_IN_FLIGHT BLOOD_LIBRARY_SPLIT
BLOOD_LIBRARY_SPLIT=false python3 tests/library/readers.py build/library --hold-ms 450 --readers 0 1 2 4 --rounds 5
python3 tests/library/saturation.py build/library --hold-ms 450 --rounds 5 --compare
BLOOD_LIBRARY_SPLIT=false python3 tests/library/bench.py build/library --requests 180 --rounds 5
python3 tests/library/bench.py build/library --readers 0 1 2 4 --requests 180 --rounds 5
python3 bench/requests.py --rounds 3 --requests 150
node tests/http2/bench.mjs build/multiplex 120 --negotiate
CHROMIUM_PATH=/usr/bin/chromium node tests/pulse/phoenix-bench.mjs build/phxboard 100
blood bench examples/pulse/phoenix --samples 7 --min-ms 25 --json
```

## Build and edit feedback

[The feedback driver](../../feedback.py) ran separately after builds resumed. Its [clean clone](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b50f424/feedback.json) reused package downloads with an empty compiler cache. Building the optimized catalog took 222.91 seconds. Running its 14 tests for the first time took 124.89 seconds. After an equivalent edit to the ID parser, the second run took 25.13 seconds, with 11 tests executed and three cached. Both passed. These wall times include contention from unrelated compiles, so they describe developer wait times on this busy workspace. Repeat with `python3 bench/feedback.py` on a quiet machine for a compiler comparison.
