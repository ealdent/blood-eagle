# When to use HTTP workers

With eight clients, a 10 ms book lookup and eight workers, the bounded listener sustained **743 successful lookups per second**, compared with **96** on the same synchronous application. In a mixed run, four connections repeatedly looked up a slow book and four looked up another book without delay. The second book's 95th percentile latency fell from **63.29 ms to 1.58 ms**. Both IDs reached the same route, middleware, lookup service and JSON encoder.

Worker handoff has a large cost for trivial work. A mix of in-memory JSON requests ran at 28% of the synchronous rate when every request went through the pool. Allowing only the nonblocking JSON routes to run inline recovered 99% of the synchronous rate. Keep blocking routes pooled. Even one slow operation on the listener can delay every connection. The catalog refuses inline JSON with simulated delays or tracing enabled.

## Sustained requests

[The event-loop client](../../traffic.py) kept one request outstanding per connection for 1.2 seconds following a 150 ms warmup. Each number below is the median of three rounds. All 1,251,079 measured responses passed status, body marker and length checks. [Raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a990435/traffic.json) include per-path timings. The machine ran no concurrent builds.

| Workload, eight clients | Synchronous requests/s | Worker requests/s | Synchronous p95 ms | Worker p95 ms |
| --- | ---: | ---: | ---: | ---: |
| All 10 ms lookups | 96 | 743 | 145.13 | 11.99 |
| Mixed delay, book 7 only | — | — | 63.29 | 1.58 |
| Mixed delay, book 42 only | — | — | 62.25 | 13.47 |
| JSON, zero delay | 54,622 | 15,225 | 0.50 | 2.06 |
| Inline health check | 51,282 | 63,055 | 0.66 | 0.26 |

Throughput across mixed delays depends on how often fast clients can send another request. Reporting only an aggregate percentile would hide the experience of readers waiting for the slower book. At one client, 10 ms lookups delivered 94 requests/s synchronous and 93 with workers. Parallelism benefits independent clients.

| In-memory JSON, eight clients | Requests/s | p95 ms | Server CPU µs per response |
| --- | ---: | ---: | ---: |
| Plain Blood | 54,906 | 0.46 | 8.3 |
| Synchronous Blood Eagle | 54,622 | 0.50 | 9.2 |
| Bounded with inline JSON | 54,146 | 0.64 | 9.7 |
| Bounded with pooled JSON | 15,225 | 2.06 | 42.3 |

CPU figures divide process user and kernel time by completed requests. This includes queueing machinery, reactor work and handler execution. The client and server share a host. The driver used 0.48 to 0.70 CPU cores at the median for these four cases. Scheduling varied between rounds. Treat the values as workload-specific comparisons.

## Comparison with the earlier experiment

[The original threaded driver](../../requests.py) completed another 28,800 checked requests with zero errors, including HTML and a competing background job. [Raw data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a990435/requests.json) covers one and eight clients. Its rate for tiny responses is much lower than the selector client's. The drivers do different work and coordinate clients differently. Compare within each driver. The same two modes, eight clients and a 10 ms wait again show the benefit seen in [the first worker experiment](../7773e87/README.md).

| Workload, eight clients | Synchronous requests/s | Worker requests/s | Synchronous p95 ms | Worker p95 ms |
| --- | ---: | ---: | ---: | ---: |
| JSON mix | 2,770 | 2,400 | 7.31 | 7.33 |
| Slow lookups | 95 | 685 | 145.60 | 13.24 |
| Slow and invalid ID | 190 | 695 | 63.31 | 12.37 |
| JSON with job load | 2,701 | 2,246 | 7.77 | 8.72 |
| Full HTML | 3,040 | 2,434 | 6.56 | 7.48 |
| HTML fragment | 3,246 | 2,447 | 6.80 | 7.44 |

## Reproduce

Use a clean checkout of a990435 and [build the two release binaries](../../README.md). This run used Blood 0.0.23 on Linux x86-64 with a four-CPU quota, eight HTTP workers, admission limit 32 and tracing off. Both reports include the executable checksum and revision.

```sh
python3 bench/traffic.py --duration-ms 1200 --rounds 3 > build/traffic.json
python3 bench/requests.py --rounds 3 --requests 300 > build/requests.json
```
