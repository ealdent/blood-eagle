# HTTP reads with two databases and the cost of channel join work

At 16 clients, four dedicated PostgreSQL readers more than doubled throughput for the same HTTP request. Reads on the writer reached 10,460/s and four readers reached 21,590/s. Fast lookup p95 fell from 2.394 to 1.238 ms. The same SQLite comparison went from 40,710 to 34,158/s. Keep the number of readers configurable. A small read-only workload and the need to keep reads available during a blocked write can favor different choices.

Source · [Binary checksums](sha256.txt) · [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24)

## Read one book over HTTP

The [72 trials](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b018a0e/storage.json) returned 1,413,355 verified records. One [Blood application](../../../examples/library/) ran with the default HTTP worker count (up to eight), a single admission queue, request tracing and four runtime threads. The HTTP reservation for writes was disabled to keep the same number of workers available to reads in every trial. With zero readers the writer handles reads. With dedicated readers only those tasks handle reads. An idle writer adds no read capacity. A local PostgreSQL 17.12 cluster ran over loopback TCP without TLS. SQLite used a local file.

The [driver](../../storage.py) starts a fresh application process for each combination, warms the connections for 200 ms and times 1,100 ms of closed-loop GETs to `/api/books/1`. It checks status, response framing and the JSON body. One request per connection is outstanding at a time. The same seeded row remains in each store across restarts. Both database and reader order reverse on alternate rounds. Each row shows the median of four trials, including the median of each trial's percentiles. The range is the slowest to fastest trial.

CPU measurements use Linux counters with a 10 ms tick. App CPU includes SQLite, application logging and all HTTP and database tasks. PostgreSQL CPU includes the application's database backend processes, measured separately. The backend set was stable during every timed sample. These costs exclude the load driver and other database services. A single hot row does not measure large working sets, writes or remote database latency. [Holding a row lock](../../../tests/library/postgres.py) tests the separate question of read availability during a write.

| Clients | Store | Readers | Replies/s | Range | p50 ms | p95 ms | p99 ms | App µs/reply | PG µs/reply |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | postgres | 0 | 3,943 | 3,121–4,803 | 0.202 | 0.461 | 1.153 | 141.03 | 32.26 |
| 1 | postgres | 2 | 3,449 | 3,064–3,719 | 0.217 | 0.589 | 1.674 | 153.29 | 38.92 |
| 1 | postgres | 4 | 3,299 | 3,128–3,899 | 0.236 | 0.504 | 1.165 | 168.06 | 42.78 |
| 1 | sqlite | 0 | 6,085 | 5,760–7,588 | 0.123 | 0.320 | 0.765 | 97.86 | — |
| 1 | sqlite | 2 | 5,830 | 5,161–6,326 | 0.132 | 0.310 | 0.632 | 102.10 | — |
| 1 | sqlite | 4 | 5,755 | 4,043–6,249 | 0.138 | 0.325 | 0.706 | 112.66 | — |
| 8 | postgres | 0 | 11,478 | 10,241–11,938 | 0.629 | 1.153 | 2.180 | 110.18 | 30.33 |
| 8 | postgres | 2 | 14,229 | 12,984–16,068 | 0.455 | 1.171 | 2.071 | 120.96 | 38.90 |
| 8 | postgres | 4 | 15,058 | 13,558–16,801 | 0.442 | 0.956 | 1.657 | 134.80 | 47.74 |
| 8 | sqlite | 0 | 28,747 | 20,386–37,906 | 0.231 | 0.504 | 0.870 | 66.16 | — |
| 8 | sqlite | 2 | 31,836 | 28,566–33,901 | 0.217 | 0.461 | 0.746 | 73.24 | — |
| 8 | sqlite | 4 | 27,446 | 24,665–29,712 | 0.234 | 0.558 | 1.296 | 83.79 | — |
| 16 | postgres | 0 | 10,460 | 8,530–11,628 | 1.353 | 2.394 | 4.568 | 106.33 | 30.51 |
| 16 | postgres | 2 | 17,831 | 15,731–18,447 | 0.817 | 1.417 | 2.399 | 94.83 | 33.89 |
| 16 | postgres | 4 | 21,590 | 20,838–22,559 | 0.672 | 1.238 | 1.924 | 104.90 | 41.03 |
| 16 | sqlite | 0 | 40,710 | 38,904–41,679 | 0.322 | 0.745 | 1.564 | 57.34 | — |
| 16 | sqlite | 2 | 39,748 | 39,451–40,616 | 0.346 | 0.735 | 1.303 | 65.95 | — |
| 16 | sqlite | 4 | 34,158 | 31,728–36,402 | 0.405 | 0.851 | 1.466 | 74.05 | — |

## Optional channel join work

The [WebSocket driver](../../../tests/chat/worker_bench.py) measures one sequential client with two channel workers. It checks the reply and the Presence or close messages for each join and leave. Both routes return the same profile. The slow variant uses the worker for the preliminary lookup with no artificial delay in the timed operation. A complete cycle includes both the join and the leave. Each run uses 12 warmups per case and 250 measured operations, with direct and worker cases in alternating order.

The extra handoff has a measurable cost. The median join-and-leave cycle rose from 93.92 µs to 229.83 µs. With a different join deliberately pending, heartbeat p95 was 115.31 µs. A lookup on an unrelated channel still completed at 6,299/s while an event worker was blocked. Keep short in-memory decisions on the owner. Reserve the bounded worker path for joins or events that could block it.

[Run 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b018a0e/worker-1.json) · [Run 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b018a0e/worker-2.json) · [Run 3](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b018a0e/worker-3.json) · [Run 4](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b018a0e/worker-4.json)

| Operation | Background wait | Samples | Operations/s | Median µs | p95 µs | Main thread µs/op | Process µs/op |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| direct | — | 2,000 | 18,093 | 43.91 | 126.48 | 15.95 | 15.99 |
| lookup | — | 2,000 | 6,349 | 134.91 | 260.44 | 42.52 | 100.44 |
| heartbeat | event | 1,000 | 19,293 | 39.44 | 122.46 | 16.07 | 16.07 |
| lookup | event | 1,000 | 6,299 | 123.48 | 315.64 | 39.27 | 97.93 |
| join_leave_fast | — | 2,000 | 7,907 | 93.92 | 237.81 | 40.99 | 40.99 |
| join_leave_slow | — | 2,000 | 3,888 | 229.83 | 426.37 | 66.58 | 159.29 |
| heartbeat | pending_join | 1,000 | 19,151 | 40.86 | 115.31 | 16.41 | 16.41 |

The WebSocket tables report medians across the individual timed loops, using the Linux scheduler counters for each thread. The 11,000 measured operations include 4,000 join and leave cycles. Each timed case has a single outstanding operation. The 40-second artificial waits in background cases remain pending until the driver disconnects. These measurements capture the effect on unrelated work. The [transport tests](../../../tests/chat/workers.py) cover rejection, disconnect and cancellation.

## Reproduce

The optimized binaries were built with the relevant workspace dependencies on Linux x86-64. The clients, servers and databases shared a machine limited to four CPU cores and 16 GiB. Other builds paused during the samples. The physical host is shared. Treat overlapping ranges cautiously.

```sh
blood pkg fetch --frozen
mkdir -p build
blood build library.main -o build/library
blood build worker_chat.main -o build/worker-chat
export BLOOD_THREADS=4
for run in 1 2 3 4; do
    python3 tests/chat/worker_bench.py build/worker-chat --samples 250 --join-samples 250 > "worker-$run.json"
done
python3 bench/storage.py build/library --rounds 4 --duration-ms 1100 --warmup-ms 200 \
    --clients 1 8 16 --readers 0 2 4 > storage.json
```

Run as a regular user with [PostgreSQL server and client tools](../../../examples/library/README.md#verify) installed. The benchmark creates and removes its own databases.
