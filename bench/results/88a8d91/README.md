# When a client leaves a slow HTTP lookup

A single worker served the next book in **0.63 ms after a reset**
and **1.43 ms after a normal close**, median. With ordinary dispatch
it finished the abandoned 200 ms lookup first. The [linked adapter](../../../pkg/endpoint/LINKS.md)
remains opt-in. A running operation needs a safe cancellation point.

## Departures

[The driver](../../disconnect.py) waits for a lifecycle event showing
the worker is busy, submits a second request on an already open connection,
then times from closing the first socket to reading the second body. It
checks that body, both event IDs and the status and stage of each event.
Both modes use one worker, two admissions and the same binary. The order
alternates across 16 pairs per close type.

| Close | Ordinary median | Linked median | Linked cancellations |
| --- | ---: | ---: | ---: |
| TCP reset | 203.42 ms | 0.63 ms | 16/16 |
| Normal close | 200.57 ms | 1.43 ms | 16/16 |

Every ordinary lookup completed with status 200. Every linked lookup
reported 499 internally. Neither case requires a response to the departed
client. Blood's HTTP/1 listener also treats a TCP half-close as departure.
Applications expecting clients to half-close their writes should account
for that behavior.

## Connected requests

[The traffic driver](../../traffic.py) checked 1,830,207 replies in 84 runs.
Each row is the median of six runs per mode with eight clients, eight
workers and a 32-admission limit. Percentiles are medians of the six
per-run percentiles. In the mixed case four clients wait 10 ms for book
42 and four request book 7 with no artificial delay.

| Case | Ordinary replies/s | Linked replies/s | Ordinary p95 | Linked p95 |
| --- | ---: | ---: | ---: | ---: |
| JSON success, missing, invalid | 15,935 | 14,889 | 1.333 ms | 1.067 ms |
| All delayed | 626 | 597 | 23.254 ms | 24.236 ms |
| Mixed, fast requests | 15,241 | 15,332 | 0.688 ms | 0.558 ms |
| Mixed, delayed requests | 305 | 323 | 24.692 ms | 22.094 ms |
| Inline health check | 26,711 | 37,340 | 0.854 ms | 0.535 ms |

The linked adapter adds shared table operations to admission and
completion. The JSON case took 30.16 vs 33.80 µs of server CPU per
reply. The inline health path bypasses tracking and varied by more
than this gap. These short runs on a shared host do not establish
a stable throughput penalty. The delayed path also changes how the
application waits, so its timing includes both effects.

[Native fixtures](../../layers/linked.blood) warmed the table with 31
other registered clients. Registering, checking and retiring a request
without a watcher made zero allocations. Watching added one allocation
of 216 bytes. These counts exclude initial table growth, HTTP parsing
and the cost of a waiting task.

## Reproduce

Use Blood 0.0.25 on Linux at `88a8d91`. The optimized catalog
was built in a reduced workspace containing the catalog, endpoint,
dispatch, keyed, routes and flow packages plus the two allocation
fixtures. It is the same binary in all four network reports. The main
run pinned the driver and server to CPUs 3 and 4 while moving our
concurrent compiler jobs to 0 and 1. Adapt the affinity to the host.

```sh
mkdir -p build
export BLOOD_THREADS=2
blood pkg fetch --frozen
blood build catalog.main -o build/catalog --frozen
taskset -c 3,4 python3 bench/disconnect.py --catalog build/catalog --pairs 16 --delay-ms 200 > build/disconnect.json
taskset -c 3,4 python3 bench/traffic.py --catalog build/catalog --compare-linked --clients 1 8 \
  --scenarios json health isolation slow --duration-ms 1500 --warmup-ms 180 --rounds 6 > build/traffic.json
blood bench bench/layers -k linked_ --samples 12 --min-ms 75 --json > build/allocations.json
python3 bench/disconnect.py --check build/disconnect.json
```

From the repository root, run `python3 bench/raw.py fetch`, then
`python3 bench/results/88a8d91/summarize.py` to validate the archived [disconnect](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/88a8d91/disconnect.json),
[traffic](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/88a8d91/traffic.json) and [allocation](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/88a8d91/allocations.json) samples.
The earlier [disconnect](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/88a8d91/busy-disconnect.json) and [traffic](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/88a8d91/busy-traffic.json)
trials ran while compilers shared the benchmark CPUs. Their metadata
identifies the pre-commit tree. The executable digest matches the clean
run. Under that load the corresponding reset and close medians were
212.84 vs 5.41 ms and 214.45 vs 2.36 ms. Those 318,771 traffic replies
are excluded from the table.
