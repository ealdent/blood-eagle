# HTTP workers, database admission and live updates

The bounded listener kept a fast lookup's p95 at **1.86 ms** with four other connections waiting 10 ms per request. The same handler on the synchronous adapter took **64.53 ms**. Pooling cheap JSON had a cost. Use the inline option only for bounded, nonblocking work, including all its middleware and observers.

## Request isolation

[36 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/traffic.json) produced 1,075,327 checked responses. Each sample started one fresh release process. Eight persistent clients waited for the preceding reply before sending another request. Each result below is the median across three rounds of 1,280 ms after 200 ms of warmup. The pooled server admitted up to 32 requests and ran up to eight workers. The synchronous and pooled adapters shared the same declarations and middleware. The reference used the direct Blood handler.

| Workload | Listener | Requests/s | p95 ms | p99 ms | Server CPU µs/reply |
| --- | --- | ---: | ---: | ---: | ---: |
| Mixed | Reference | 160 | 64.70 | 90.17 | 190 |
| Mixed | Synchronous | 160 | 64.51 | 72.02 | 190 |
| Mixed | Pooled | 9,963 | 2.86 | 11.64 | 70 |
| All delayed | Synchronous | 96 | 146.08 | 147.09 | 308 |
| All delayed | Pooled | 732 | 12.62 | 15.00 | 347 |
| Cheap JSON | Reference | 48,000 | 0.66 | 2.18 | 9 |
| Cheap JSON | Synchronous | 51,484 | 0.62 | 2.33 | 9 |
| Cheap JSON | Pooled | 15,704 | 2.10 | 3.10 | 53 |
| Cheap JSON | Pooled with inline JSON | 57,817 | 0.43 | 2.02 | 11 |
| Health | Synchronous | 43,682 | 0.75 | 2.14 | 8 |
| Health | Inline on pooled server | 55,925 | 0.54 | 2.24 | 10 |

The table includes **all replies**. In the mixed test, four clients repeatedly request the delayed book and four request an unrelated book. A faster client can complete many more requests, so the mix of responses changes with the listener. The headline uses only the fast path, `/api/books/7`. The server CPU measurement uses Linux process accounting with 10 ms ticks. Compare the cheap route across runs with care. Pooled JSON throughput ranged from 8,540 to 15,880/s. Variation on the inline health control also makes a small ordering difference inconclusive.

## Varying runtime parallelism

[60 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/threads.json) produced 623,121 checked replies. Four rounds rotated the width order forward and back, with 200 ms of warmup and 1,300 ms of timed requests. Keep the eight HTTP workers and 32 admission slots fixed. `BLOOD_THREADS` changes the Blood runtime's parallelism independently of those limits. It is not a cap on the number of operating system threads.

| Runtime width | Cheap JSON/s | JSON server CPU µs/reply | Mixed requests/s | Fast lookup p95 ms | All delayed/s | All delayed p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Default | 14,415 | 60.6 | 9,667 | 1.98 | 729 | 12.53 |
| 1 | 11,911 | 70.6 | 8,967 | 1.95 | 734 | 12.46 |
| 2 | 14,899 | 60.1 | 10,914 | 1.87 | 736 | 12.40 |
| 4 | 13,969 | 60.3 | 9,748 | 1.83 | 736 | 12.29 |
| 8 | 11,124 | 91.1 | 9,787 | 1.77 | 737 | 12.36 |

**Keep the runtime default.** Two threads had the highest median throughput in the mixed and cheap work. The JSON throughput ranges overlap at 11,957–16,619/s for two and 13,463–17,151/s for the default. Eight threads had the lowest fast lookup p95, with higher CPU consumption in the JSON workload. Even with a requested width of one the delayed server had a median of 18 Linux tasks at the end of each sample. These observations apply to this host and workload.

## Slow writes and independent reads

[Common Shelf](../../../examples/library/) used a **development** build here. This exercise separates two sources of blocking. These results do not predict optimized database throughput.

1. [A single PATCH](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/locks.json) waits for an independent SQLite writer. The new GET starts about 75 ms after sending the edit. The other client holds its lock another 450 ms. With one queue shared by reads and writes the GET completed after release in all three runs, with a median of 460.44 ms. With one, two and four reader connections, it completed **before** release in all nine trials at 1.65, 2.80 and 4.71 ms respectively. The GET saw the old version. After the PATCH the driver checked the new version in both SQLite and HTTP.
2. [Twelve concurrent PATCH requests](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/saturation.json) with the same entity tag can still occupy every HTTP worker even with two reader connections. With shared HTTP admission the median GET took 473.22 ms, always after release. Reserving two HTTP workers and eight of the 32 admission slots for writes kept six workers available for reads. The three GETs completed in 49.47, 3.36 and 2.30 ms, all before release. On every run the split returned four early 503s with a retry indication, one successful edit and seven 412s. With shared admission eleven edits failed their precondition and one succeeded.

Extra connections had a cost. [6,720 checked operations](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/database.json) used a shared HTTP pool and a fixed mix of six detail, one list and one update connection. Each issued 70 requests against a 16-row database. Each row reports medians across three rounds. No external write lock was held.

| Readers | Requests/s | Detail p95 ms | Page p95 ms | Update p95 ms |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 1,630 | 8.08 | 8.39 | 12.30 |
| 1 | 1,352 | 9.25 | 8.84 | 11.15 |
| 2 | 1,419 | 8.84 | 10.87 | 12.95 |
| 4 | 1,296 | 10.37 | 11.87 | 13.89 |

## Broadcasts and visible updates

[Peer delivery](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/peers.json) measured 300 messages after 100 warmups per case. The observer waited for the WebSocket message in a second local client. Times include masking, loopback, dispatch and decoding. The two-process cases differ in protection **between servers**. Session setup is outside the measured loop.

| Message body | One process p50 / p95 µs | Two processes p50 / p95 µs | Two processes with TLS 1.3 p50 / p95 µs |
| --- | ---: | ---: | ---: |
| 32 bytes | 68 / 519 | 233 / 1,610 | 173 / 1,865 |
| 1,024 bytes | 143 / 943 | 193 / 1,621 | 208 / 1,533 |

The protected and clear results changed order between message sizes. The comparison shows the cost of the extra hop on this host. It cannot isolate the cost of encryption.

[Reading list](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/search.json) used a Chromium client to alternate 100 pairs of full-form and one-card responses after ten warmup pairs. At 40 rows the full response averaged 19,099 bytes versus 662 for one card. Median request-to-body times were 5.6 and 5.7 ms respectively. Reducing the reply size produced little change in local latency. This probe excludes applying the result to the page.

[Field log](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/stock.json) measured a different path, from a synthetic click to the changed DOM using the published Phoenix 1.8.19 and LiveView 1.2.0 client over WebSocket. This includes patching the page, excluding initial load and paint. Each case measured 100 toggles after ten warmups. Client scripts totaled 299,885 decoded bytes. A smaller update does not eliminate the initial cost.

| Rows | Initial document bytes | Join bytes | Mean reply bytes | Click to DOM p50 / p95 ms |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 5,580 | 5,820 | 1,272 | 4.4 / 11.1 |
| 40 | 45,389 | 50,356 | 1,272 | 3.9 / 11.3 |

[Native measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2de0a0b/projection.json) exposed a larger cost behind the fixed reply size. Toggling one of 40 rows and producing a LiveView reply allocated 63,511 bytes in 81 allocations. A direct Blood patch allocated 60,212 bytes in 68 allocations. The three-row projected toggle allocated 12,111 bytes. Most of the extra allocation with 40 rows is present before the adapter. This separate run shared the host with builds, so use its allocation counts only.

## Reproduction

Linux on a four-CPU quota, Blood 0.0.23, Chromium 156.0.8078.79 and Python 3.12.14. The [executable hashes](SHA256SUMS) refer to local binaries. The measured services used separate workspaces containing the relevant packages. Adjacent commits below include integration and documentation changes. The checkout metadata embedded by the drivers identifies where each driver ran. It can differ from the source of the executable.

| Local executable | Source revision in this repository | Build |
| --- | --- | --- |
| `catalog-next` | 42486aa | Release |
| `pool` | 8f0699f | Development, reader counts |
| `split` | 2de0a0b | Development, HTTP reservation |
| `protected-release` | e2ca199 | Release |
| `read-search` | 32fe04f | Release |
| `phxboard-1` | 3f2238a | Release |

Use the [benchmark guide](../../README.md) for prerequisites. Run from the repository root. Use the integration revision 2de0a0b for a combined checkout. For reader-count comparisons on this revision explicitly disable the HTTP split. The peer benchmark needs temporary test certificates and the Chromium commands need a local Chromium installation.

```sh
mkdir -p build
blood pkg fetch
blood build catalog.main -o build/catalog
blood build cluster_chat.main -o build/cluster_chat
blood build reading.main -o build/reading
blood build phxboard.main -o build/phxboard
blood build library.main --dev -o build/library
npm ci --prefix examples/client
npm ci --prefix examples/pulse/phoenix --ignore-scripts
export CHROMIUM_PATH=/usr/bin/chromium
unset BLOOD_THREADS
export BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32
python3 bench/traffic.py --clients 8 --scenarios json isolation slow --sweep-threads default 1 2 4 8 --duration-ms 1300 --warmup-ms 200 --rounds 4
python3 bench/traffic.py --clients 8 --scenarios json isolation slow health --duration-ms 1280 --warmup-ms 200 --rounds 3
unset BLOOD_WORKERS BLOOD_MAX_IN_FLIGHT
python3 tests/cluster/bench.py build/cluster_chat --samples 300 --protected
node tests/pulse/bench.mjs build/reading 100 search
node tests/pulse/phoenix-bench.mjs build/phxboard 100
BLOOD_LIBRARY_SPLIT=false python3 tests/library/readers.py build/library --hold-ms 450 --readers 0 1 2 4 --rounds 3
python3 tests/library/saturation.py build/library --hold-ms 450 --rounds 3 --compare
BLOOD_LIBRARY_SPLIT=false python3 tests/library/bench.py build/library --requests 70 --rounds 3
blood bench examples/pulse/phoenix --samples 7 --min-ms 25 --json
```
