# Blood 0.0.24 in the request path

On this host the clear gain from bounded dispatch is isolation. With four clients requesting a delayed book and four requesting an unrelated book, median p95 latency for the latter fell from **68.50 ms to 0.32 ms**. When all eight clients waited for the delayed book, the same pool completed **714 requests/s** compared with **95/s** on the synchronous endpoint. Moving a cheap lookup across the queue has a cost. The inline path is still useful for small, bounded work without blocking I/O.

These are local closed-loop tests, with both client and server inside a Linux x86-64 container limited to four CPU cores by quota and 16 GiB memory. The host was shared. Other project compiles and browser suites were paused during network testing. The allocation checks also include runs on a busy host. Independent clients can issue more requests when latency is lower. The traffic ratio in the mixed case therefore changes with the adapter. Read the two paths separately.

## Same catalog on two releases

The [driver](../../traffic.py) alternated [0.0.23 first](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/traffic23a.json), [0.0.24 first](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/traffic24a.json), [0.0.24 second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/traffic24b.json) and [0.0.23 second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/traffic23b.json). Each pass ran two rounds in opposite adapter order. Each sample used a fresh optimized process, eight persistent connections, 200 ms of warmup and 1,150 ms of measurement. The server used its default runtime width, eight HTTP workers and 32 admission slots. All **4,309,101** timed replies passed the status and content checks.

Each entry is the median of four rates or four per-run percentiles. CPU means server CPU time divided by replies, measured from Linux process ticks. Small totals are coarsely quantized.

| Work and path | Dispatch | 0.0.23 req/s | 0.0.24 req/s | 0.0.23 p95 ms | 0.0.24 p95 ms | 0.0.24 CPU µs/reply |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| JSON | Direct Blood reference | 81,602 | 74,510 | 0.167 | 0.214 | 7.18 |
| JSON | Synchronous endpoint | 76,148 | 76,943 | 0.192 | 0.213 | 8.09 |
| JSON | Workers | 42,243 | 31,847 | 0.357 | 0.776 | 35.01 |
| JSON | Inline on pooled listener | 81,853 | 78,370 | 0.175 | 0.190 | 8.67 |
| Inline health | Pooled listener | 93,295 | 91,502 | 0.163 | 0.161 | 7.75 |
| Mixed, fast lookup | Synchronous endpoint | 161 | 160 | 72.156 | 68.501 | 131.73 |
| Mixed, fast lookup | Workers | 28,120 | 29,522 | 0.283 | 0.319 | 36.48 |
| Mixed, 10 ms wait | Synchronous endpoint | 161 | 160 | 62.944 | 63.470 | 131.73 |
| Mixed, 10 ms wait | Workers | 28,120 | 29,522 | 12.346 | 12.337 | 36.48 |
| All requests wait 10 ms | Synchronous endpoint | 96 | 95 | 144.707 | 145.524 | 170.99 |
| All requests wait 10 ms | Workers | 704 | 714 | 12.421 | 12.413 | 265.89 |

The mixed rows repeat total throughput and CPU per reply. The p95 column is specific to each path. The fast path reads book 7. Only book 42 sleeps. The [catalog](../../../examples/catalog/) and both dispatch implementations were unchanged between the measured source revisions. The package graph and compiler changed together. The measured difference includes the runtime, scheduler and standard library.

The pooled JSON rates varied from 22,923 to 49,471/s on 0.0.23 and 28,263 to 39,128/s on 0.0.24. A single ratio of medians would overstate how well we know the upgrade cost.

## Checking the JSON result with fixed thread counts

The second comparison ran [24 A](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/width24a.json), [23 A](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/width23a.json), [23 B](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/width23b.json) and [24 B](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/width24b.json) in that order and varied only the runtime thread setting within each binary. The eight HTTP workers still shared a 32-request budget. This added 2,033,682 checked replies over 48 samples.

| Blood | Runtime threads | JSON req/s | JSON p95 ms | JSON CPU µs/reply | Mixed fast p95 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| 0.0.23 | Default | 44,329 | 0.333 | 28.48 | 0.217 |
| 0.0.24 | Default | 36,961 | 0.484 | 31.76 | 0.244 |
| 0.0.23 | 1 | 42,802 | 0.313 | 29.09 | 0.277 |
| 0.0.24 | 1 | 40,972 | 0.365 | 28.57 | 0.293 |
| 0.0.23 | 2 | 46,826 | 0.329 | 26.97 | 0.203 |
| 0.0.24 | 2 | 40,908 | 0.395 | 30.00 | 0.253 |

The default-width JSON median was 17% lower on the new release in this check, compared with 25% lower in the first run. At one runtime thread the gap shrank to 4%, with overlapping rates. The mixed workload on 0.0.24 had its lowest fast-path p95 at the default width. The difference merits tracking across releases. These short trials cannot separate scheduler changes from host noise and code generation. They give no single setting that improves all workloads.

## Repeat requests and compare the queues

The [fixed-count run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/requests.json) exercised JSON successes and errors, HTML, edition changes, simulated waiting and background work. All **14,400** measured requests across 96 samples passed. With eight clients and 150 requests per sample the all-delayed endpoint delivered 694.9/s on the pool and 94.8/s synchronously. The threaded client waits for a fixed amount of work. Its rates differ from the selector-based sustained-load driver, particularly on cheap replies.

The [second implementation](../../../pkg/endpoint/dispatch/) uses the same public request contract on a single HTTP reactor. Its [24 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/compact.json) completed 755,657 checked replies. These rows compare the two queues in one release image under alternating order. The faster result for the ordinary pool here illustrates how much the host varied between experiments.

| Eight clients | Default workers | Compact workers |
| --- | ---: | ---: |
| JSON requests/s | 50,777 | 43,588 |
| JSON server CPU µs/reply | 25.52 | 27.51 |
| Mixed fast path p95 ms | 0.193 | 0.211 |
| Mixed slow path p95 ms | 10.963 | 11.617 |
| All delayed requests/s | 720 | 732 |

The compact implementation did not consistently improve isolation or throughput. Keep it available for applications that can use that narrower contract. Leave the general worker pool as the default.

## When all the workers are waiting on storage

In the [SQLite example](../../../examples/library/) 12 concurrent edits contend with a separate writer for 450 ms. The [saturation test](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/saturation.json) reads a book through a fresh connection while those HTTP requests are outstanding. Five runs used each policy.

| Worker policy | Median read | Reads before release | Early overload replies | Committed edits |
| --- | ---: | ---: | ---: | ---: |
| Shared | 462.66 ms | 0/5 | 0 | 5 |
| Separate reader capacity | 1.18 ms | 5/5 | 20 | 5 |

Each round committed exactly one edit. Reserving capacity for reads let the server admit them while the writer was blocked. It also rejected four excess writes early per round. Choose that policy when read latency matters more than admitting a deeper write queue. An idle reserved worker cannot process the other class.

## Multiplexed HTTP and Phoenix Socket v2

The [HTTP/2 load test](../../../tests/http2/load.mjs) used one local TLS connection, two workers, two admission slots, 250 ms of warmup and 1,200 ms of measurement. Its [48 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/busy.json) completed **553,644** checked application requests and **39,733** checked Phoenix heartbeat pairs. Each pair submits a heartbeat through the long-poll endpoint and reads its reply. Each table cell is the median of four samples. Compare the last two rows to isolate the effect of an active client on the same listener.

| One delayed stream and one fast lookup | Application req/s | Fast p95 ms | Delayed p95 ms | Heartbeat pairs/s | Pair p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| HTTP/2 only | 6,098 | 0.445 | 22.473 | | |
| HTTP/1.1 and HTTP/2 enabled | 5,855 | 0.403 | 23.316 | | |
| Both versions and channels enabled | 5,186 | 0.442 | 22.743 | | |
| Also serving the long-poll client | 4,084 | 0.505 | 26.155 | 4,134 | 0.478 |

The [paired run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/pairs.json) began a 20 ms wait and an unrelated lookup together, then waited for both before repeating. The fast lookup finished first in **799 of 800 pairs** across eight transport combinations. The per-combination p95 ranged from 1.14 to 4.47 ms for the fast lookup. This experiment leaves the connection idle between pairs, unlike the sustained driver.

### What moving owned text saves

The [response benchmark](../../layers/http2_response.blood) includes constructing an owned text body and preparing a reply, excluding TLS and the wire encoder. Both versions ran on 0.0.24, with the same benchmark against the [old encoder](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/before.json) and [new encoder](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/after.json). Other builds were active during these two allocation checks. Use the allocation counters only.

| UTF-8 bytes | Old allocations | New allocations | Old heap bytes | New heap bytes |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 12 | 12 | 968 | 968 |
| 8,192 | 13 | 12 | 17,368 | 9,168 |
| 131,072 | 13 | 12 | 263,128 | 132,048 |

Moving the string's existing buffer into the HTTP/2 body saves one allocation for each larger message. The small string shows why this change does little for a health probe.

## Allocations outside the wire

The [58 layer cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/layers.json), [six project generation cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/generator.json), [17 LiveView cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/liveview.json) and [four multipart cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d8eee11/multipart.json) all returned nonzero checksums. Some runs shared CPU with other development work. Use the allocation counts here. The wall times are unsuitable for a release comparison.

| Operation | Allocations | Heap bytes |
| --- | ---: | ---: |
| Typed middleware on an already parsed request | 0 | 0 |
| Render nested layouts | 5 | 664 |
| Validate 64 generator entries | 373 | 66,376 |
| Validate 1,024 generator entries | 4,763 | 952,796 |
| Validate 4,096 generator entries | 18,622 | 3,754,952 |
| LiveView join with 40 rows, editable reply | 389 | 164,312 |
| Same join, direct encoding | 1 | 45,032 |
| Star one row of 40, editable reply | 18 | 7,095 |
| Same change, sealed payload | 5 | 3,695 |
| Invalid form with 40 rows, editable reply | 13 | 4,834 |
| Same validation, sealed payload | 4 | 2,586 |
| Copy a buffered 256 KiB multipart file | 9 | 263,560 |
| Index a buffered 256 KiB multipart file | 7 | 1,016 |

[The LiveView example](../../../examples/pulse/phoenix/bench.blood) can write a final response directly when it has no edits left to make. The editable form remains useful for composing a response. [The multipart benchmark](../../layers/multipart.blood) starts after the complete HTTP request has arrived. Indexing borrows the file payload. It does not eliminate the transport buffer or account for disk writes.

## Reproduce

- The clean HTTP/1.1 builds used 4fbf4b9 with [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and ce961ca with [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24). The fixed-count, compact, SQLite, generator and layer cases used the latter. [SHA256SUMS](SHA256SUMS) identifies the measured executables.
- The multiplex build used a separate 0.0.24 tree. The HTTP/2, socket, channel and presence sources match ce961ca plus ff71763 and d8eee11. The text allocation comparison used that benchmark with each version of `pkg/endpoint/http2/response.blood`. The two transport changes can be checked out together at d8eee11, which also contains later presence work.
- LiveView allocation checks used the ca81477 reactive UI, view and Field Log sources in an isolated 0.0.24 workspace. The controller benchmark used 9419012. These measurements predate subsequent UI changes.

Run in separate checkouts with the indicated Blood versions. Commands below are per pass. The thread sweep alternates ascending and descending order within a pass. The release binaries were built without `--dev`.

```sh
mkdir -p build
blood pkg fetch
blood build catalog.main -o build/catalog
blood build worker.main -o build/worker
unset BLOOD_THREADS
export BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32
python3 bench/traffic.py --clients 8 --scenarios json isolation slow health --rounds 2 --duration-ms 1150 --warmup-ms 200
python3 bench/traffic.py --clients 8 --scenarios json isolation --sweep-threads default 1 2 --rounds 2 --duration-ms 1150 --warmup-ms 200
python3 bench/traffic.py --clients 8 --scenarios json isolation slow --rounds 4 --duration-ms 1150 --warmup-ms 200 --compare-dispatch
unset BLOOD_WORKERS BLOOD_MAX_IN_FLIGHT
python3 bench/requests.py --rounds 3 --requests 150
blood build library.main -o build/library
python3 tests/library/saturation.py build/library --hold-ms 450 --rounds 5 --compare
blood build multiplex.main -o build/room-release
node tests/http2/load.mjs build/room-release 1200 4 250
node tests/http2/bench.mjs build/room-release 100 --compare
blood bench bench/layers -k h2_text --samples 7 --min-ms 25 --warmup-ms 25 --json
blood bench bench/layers --samples 7 --min-ms 25 --warmup-ms 25 --json
blood bench bench/generator --samples 15 --min-ms 500 --warmup-ms 50 --json
blood bench examples/pulse/phoenix --samples 15 --min-ms 90 --json
blood bench bench/layers -k multipart --samples 7 --min-ms 20 --warmup-ms 15 --json
```
