# Separating client-side delay from listener latency

A [previous benchmark](../395aaa2/) measured 6.55 ms p95 for a short lookup while downloading 1 MiB at a time over HTTP/1.1. **Moving download work to a second client thread reduced lookup p95 from 6.54 ms to 0.855 ms**, with almost the same download throughput. The application and wire mode stayed the same. The large delay in the first measurement depended on the shared client event loop.

Source · [Binary checksum](sha256.txt) · [90 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fe9040e/isolate.json) · [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24)

## Controlled comparison

The listener has two workers and two admission slots. The [driver](../../../tests/http2/load.mjs) continuously verifies a long-poll heartbeat pair alongside application traffic on one HTTP/2 TLS connection. The mixed case keeps one 20 ms request in progress alongside one fast lookup. Each download client fetches one 1 MiB response at a time. The [same validation code](../../../tests/http2/transfer.mjs) compares every byte on either the main Node event loop or a worker thread with its own event loop. Paired configurations use the same number of sockets and the same protocol.

| Mixed case | TLS connections | Lookup p95 ms | Heartbeat p95 ms | Delayed p95 ms | App requests/s | Download MiB/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No download | 1 | 0.575 | 0.494 | 23.188 | 3,612 | — |
| HTTP/1.1, main thread | 2 | 6.544 | 5.854 | 31.335 | 481 | 318.9 |
| HTTP/1.1, separate thread | 2 | 0.855 | 0.706 | 27.706 | 2,275 | 312.7 |
| HTTP/2, application socket | 1 | 0.869 | 0.726 | 23.553 | 2,225 | 113.3 |
| HTTP/2, second socket on main thread | 2 | 0.795 | 0.764 | 23.496 | 2,501 | 153.5 |
| HTTP/2, second socket on separate thread | 2 | 0.623 | 0.546 | 25.228 | 3,207 | 236.4 |

The table gives medians of five runs, including medians of per-run quantiles. Mixed lookup p95 ranged from 6.15 to 8.35 ms for HTTP/1.1 on the shared thread and 0.595 to 1.10 ms on independent threads. With no download it ranged from 0.386 to 0.585 ms. Even with separate clients, traffic competes for real resources.

Throughput in the other two scenarios uses eight inline health clients or two concurrent lookup clients, plus the same continuous heartbeat traffic and download configuration.

| Download | Health/s | Lookups/s |
| --- | ---: | ---: |
| None | 19,380 | 6,191 |
| HTTP/1.1 on main thread | 2,931 | 862 |
| HTTP/1.1 on separate thread | 13,296 | 4,127 |
| HTTP/2 on application socket | 15,221 | 3,779 |
| HTTP/2 on second socket, main thread | 11,343 | 4,587 |
| HTTP/2 on second socket, separate thread | 13,335 | 5,202 |

All scenarios together verified 631,838 application replies, 212,138 heartbeat pairs and 17,668 downloads. The driver warms each fresh server for 200 ms, then measures 1,100 ms, rotating adapter order across five rounds. Timings include client waits. The workers share the same four-CPU Linux host, kernel, process and network stack. This does not isolate every source of scheduling or garbage collection delay.

## Decision

Keep the listener's bounded chunk turns. Measure independent callers with the separated client and retain the shared-loop case for applications that process downloads and short requests together. A transfer rate limit based only on the original 6.55 ms measurement would penalize unrelated clients without identifying the source of that wait.

```sh
mkdir -p build
blood pkg fetch --frozen
blood build multiplex.main -o build/isolated
BLOOD_THREADS=4 node tests/http2/load.mjs build/isolated 1100 5 200 --isolate > build/isolate.json
```
