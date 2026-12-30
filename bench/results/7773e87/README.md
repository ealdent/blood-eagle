# Bounded HTTP workers

At 7773e87, eight clients waiting for 10 ms lookups completed **7.1 times as many requests per second** with the pool. In a separate run mixing slow lookups and invalid IDs, the latter skipped storage. Their 95th percentile latency dropped from **34.29 ms to 4.67 ms**. Both modes reached the same middleware, handler and observer.

There is a cost for short work. The in-memory JSON mix lost 35% throughput in this run. Sending a request to a worker and returning its result costs more than directly answering a cheap request. The listener offers an explicit inline option for small, nonblocking work. The catalog uses it for health checks. A route with potentially blocking dependencies should stay pooled.

## Eight simultaneous clients

Values are the medians of the three per-round measurements, rounded. Throughput is requests per second. Latency is the 95th percentile in milliseconds over each whole workload. The fast-path figure above uses only the invalid-ID observations within the isolation workload.

| Workload | Serial requests/s | Pooled requests/s | Serial p95 ms | Pooled p95 ms |
| --- | ---: | ---: | ---: | ---: |
| JSON mix | 3,075 | 1,985 | 6.42 | 9.60 |
| Slow lookups | 95 | 679 | 145.38 | 13.38 |
| Isolation | 191 | 667 | 63.37 | 13.14 |
| JSON with job load | 2,618 | 2,179 | 6.73 | 7.63 |
| HTML | 2,521 | 2,065 | 7.39 | 8.71 |
| HTML fragment | 2,888 | 2,191 | 7.24 | 7.76 |

## Reproduce

Follow the [benchmark setup](../../README.md) at this revision. Use `python3 bench/requests.py --rounds 3 --requests 300` for [the measured run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7773e87/requests.json). The host was a Linux x86-64 cloud workspace with a four-CPU quota. The same release binary ran plain Blood, synchronous Blood Eagle and bounded Blood Eagle. Each round used one and eight persistent clients. Eight workers shared an admission limit of 32. All 28,800 measured requests passed response checks.

[The first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7773e87/requests-during-builds.json) used the default two rounds of 150 requests while other packages were compiling, with no errors over 9,600 requests. For the longer run we paused other local builds. Client and server shared the machine. Short-request rates varied considerably between rounds. These samples show end-to-end behavior with this driver, including client overhead, and do not establish server throughput limits.

[Layer measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7773e87/layers.json) and [compiler feedback](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/7773e87/feedback.json) include concurrent compiler activity. A clean build took 68.67 s. The first catalog test took 20.07 s and the one-file retest took 3.44 s. Use the raw files to inspect checksums, allocation counts and test totals.
