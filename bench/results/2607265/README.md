# A bounded queue for one HTTP reactor

**Keep the general worker pool as the default.** The [compact lane](../../../pkg/endpoint/dispatch/) can help with mixed traffic, but it has fewer features and the throughput advantage reversed in several cases. The two implementations share the same catalog handlers, routing, worker counts, admission limit and software version.

An initial run stopped on a 504 for a delayed lookup. The timeout was 200 ms for a 10 ms simulated wait. The original driver recorded the path without the mode, so the cause is unknown. The driver now identifies the mode, workload, client and worker counts, round and elapsed time on a status mismatch. The deadline stayed at 200 ms for the rerun. Both comparisons below finished with **1,507,383 checked responses** and no further errors.

## Eight workers and 32 admission slots

[Medians of five interleaved rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2607265/variants.json), 1,050,559 responses. Each pair shows the standard pool followed by compact. The isolation test assigns four connections to book 42 with a 10 ms lookup and four to book 7 with no wait. The p95 column uses **only the fast path** on that row. Requests/s and server CPU include both paths. Clients check the previous response before sending the next request.

| Workload | Connections | Requests/s | p95 ms | Server CPU µs/reply |
| --- | ---: | ---: | ---: | ---: |
| Cheap JSON | 1 | 2,808 → 2,932 | 1.31 → 1.42 | 142 → 133 |
| Cheap JSON | 8 | 12,515 → 13,670 | 2.30 → 2.07 | 66 → 61 |
| Mixed waits | 8 | 8,330 → 9,963 | 1.90 → 1.64 | 89 → 74 |
| All delayed | 8 | 730 → 734 | 12.40 → 12.19 | 321 → 305 |
| Inline health | 8 | 48,288 → 50,224 | 0.82 → 0.72 | 11 → 11 |

There was substantial run-to-run variation. Even the health route, which skips the worker queue, ranged from 28,574 to 56,989 requests/s under compact. Timings include the client, scheduler and localhost networking. The [earlier synchronous comparison](../a990435/) isolates the cost of leaving the HTTP loop in the first place.

## Changing the number of workers

[Three rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2607265/workers.json), 456,824 checked responses, eight connections requesting cheap JSON. The eight-worker point repeats the earlier configuration with shorter samples, and the ranking flips. A single worker had the best median throughput for this short operation. A worker tied up in a slow operation cannot serve another request, so that result is a poor sizing rule for applications with blocking I/O.

| Workers | Pool requests/s | Compact requests/s | Pool p95 ms | Compact p95 ms |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 20,110 | 16,197 | 1.61 | 2.00 |
| 2 | 16,087 | 10,627 | 2.04 | 2.51 |
| 4 | 10,407 | 13,037 | 2.82 | 2.44 |
| 8 | 12,393 | 11,379 | 2.59 | 2.41 |
| 16 | 10,225 | 12,185 | 2.53 | 2.27 |

## Reproduce

Use Blood 0.0.23, Linux and Python 3.12. The recorded binary was built in a focused workspace at db645e9 with the new catalog mode and lane under development. The reports include its SHA-256 and mark the tree dirty. The directory names the integrated implementation. The integration also adds a diagnostic when a user combines compact mode with reservations. Compilers were paused during measurement. The host had a four-CPU quota. CPU estimates use process ticks at 100 Hz, including all server threads.

```sh
mkdir -p build
blood build catalog.main -o build/catalog
BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py --compare-dispatch \
  --clients 1 8 --scenarios json isolation slow health --duration-ms 1350 \
  --warmup-ms 200 --rounds 5 > build/variants.json
BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py --compare-dispatch --clients 8 \
  --sweep-workers 1 2 4 8 16 --scenarios json --duration-ms 1200 --rounds 3 > build/workers.json
```
