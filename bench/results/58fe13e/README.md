# Sharing a pool and reserving workers

When four delayed JSON clients competed with a fifth client for four workers, reserving one worker for HTML cut the page's 95th percentile latency from **19.04 to 2.48 ms**. The delayed requests paid for that improvement. Their throughput fell by **24%**, and their 95th percentile rose from 22.51 to 39.30 ms. Keep a shared pool for interchangeable work. Reserve capacity when one class must remain responsive even while another is overloaded.

## One worker reserved for HTML

Four persistent connections requested `/api/books/42` with a 20 ms storage delay. A fifth requested `/books/7`, an HTML page with no delay. Both modes had four workers and eight admission slots. In the reserved case, HTML had one worker and two slots, leaving JSON three workers and six slots. Each connection sent its next request after reading and checking the previous reply.

| Execution | Route | Requests/s | p50 ms | p95 ms | p99 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| Shared | JSON | 190.7 | 20.57 | 22.51 | 24.01 |
| Reserved | JSON | 144.1 | 25.75 | 39.30 | 41.88 |
| Shared | HTML | 162.3 | 3.15 | 19.04 | 21.19 |
| Reserved | HTML | 1,286.8 | 0.32 | 2.48 | 3.99 |

[All 8,877 measured responses](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/58fe13e/reservation.json) passed. Numbers are medians of three rounds per mode. Throughput is per path. These clients self-pace, so the number of HTML requests changes with latency. See [the admission and shutdown contract](../../../pkg/endpoint/README.md) and [the listener test](../../../tests/listener.py) for the behavior when each class exhausts all its slots.

## Reproduce

Use 58fe13e and the [release build instructions](../../README.md). The measured catalog was built at b67c19a before the driver gained worker-count selection. The catalog, HTTP adapter, router, middleware and dependency lock stayed unchanged. The executable digest is in each report. The host had four CPUs of Linux quota and no concurrent builds. The client used a single selector thread on the same host as the listener. Tracing was off.

```sh
BLOOD_WORKERS=4 BLOOD_MAX_IN_FLIGHT=8 python3 bench/traffic.py \
  --clients 5 --scenarios reservation --rounds 3 --duration-ms 1600 --delay-ms 20 > build/reservation.json
BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py --clients 8 --scenarios json slow \
  --sweep-workers 1 2 4 8 16 --rounds 3 --duration-ms 1500 > build/workers.json
BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py --clients 8 --scenarios isolation \
  --rounds 3 --duration-ms 1600 > build/isolation.json
```

## Worker count

[The pool size experiment](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/58fe13e/workers.json) checked 290,675 responses at eight clients, 32 admission slots and 10 ms simulated storage latency for the delayed workload. The JSON mix has no storage delay. Every route in this comparison used a worker.

| Workers | Delayed requests/s | Delayed p95 ms | JSON requests/s | JSON server CPU µs per response |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 90 | 125.12 | 15,904 | 33.9 |
| 2 | 192 | 43.48 | 11,040 | 59.6 |
| 4 | 379 | 22.56 | 11,701 | 67.5 |
| 8 | 717 | 12.61 | 10,649 | 67.9 |
| 16 | 724 | 12.83 | 11,778 | 60.5 |

Throughput under delay grew with available workers until each client could run simultaneously. Going from eight workers to 16 gained about 1% in this run and did not improve delayed p95. This supports keeping the catalog's default of up to eight for the demonstrated workload. Tune it to the capacity of your own downstream service.

With no delay, the single-worker process used considerably less CPU than the multi-worker processes. Multiple workers still have to coordinate dispatch and completion with the same reactor. These measurements do not isolate individual scheduler, queue or allocation costs. Compare the [inline and pooled measurements](../a990435/README.md) when choosing a policy for cheap routes.

## Independent requests in the default pool

[The repeat isolation test](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/58fe13e/isolation.json) checked 39,191 responses from four clients repeatedly requesting book 42 with 10 ms added latency and four clients requesting book 7 with no delay on the same JSON route. The 95th percentile for book 7 measured 73.80 ms with the plain Blood handler, 72.27 ms with the synchronous adapter and 2.14 ms with the default bounded adapter. The slow path's p95 was 64.84, 64.07 and 14.08 ms respectively. This run used no reservations.
