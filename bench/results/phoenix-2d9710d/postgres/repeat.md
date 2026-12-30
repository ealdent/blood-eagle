# PostgreSQL longer 64-client repeat

[Report](../README.md) · [Reproduction](../../../compare/postgres/README.md) · [Medians CSV](repeat.csv) · [Raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/postgres/repeat.jsonl)

24 runs, 92,160 reads and 92,160 updates, excluding 30,720 warm-up requests. Both apps completed the same request counts. Each reported value is the median of 6 samples per app unless marked otherwise. E means Blood Eagle and P means Phoenix. In every column with two numbers, Blood Eagle comes first.

Mixes give the percentage of reads followed by updates. Reads, updates and hot mixes target book 42. Separate gives each client its own book. Pool is the number of PostgreSQL connections per app. Clients are concurrent HTTP connections.

## Throughput

The ratio is the median of within-round rate ratios, which can differ from dividing the two rate columns. Below 1× favors Phoenix. The range covers all pairs. A Phoenix lead counts one round with strictly higher throughput.

| Mix | Clients | Pool | Ops per app, total | E/s | P/s | E / P | Range | Phoenix leads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50/50 hot | 64 | 8 | 46,080 | 3,098 | 3,230 | 0.93× | 0.70–1.11× | 4/6 |
| 50/50 separate | 64 | 8 | 46,080 | 11,009 | 6,916 | 1.50× | 1.09–1.94× | 0/6 |

## End-to-end latency

Milliseconds from send through response validation. Each percentile is a nearest rank within a run. Lead counts use unrounded p95 and p99 times.

| Mix | Clients | Pool | E / P p50 | E / P p95 | E / P p99 | Phoenix lower p95 | Phoenix lower p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50/50 hot | 64 | 8 | 18.846 / 18.215 | 33.046 / 33.992 | 51.966 / 45.330 | 3/6 | 4/6 |
| 50/50 separate | 64 | 8 | 5.200 / 8.526 | 9.904 / 14.815 | 20.250 / 23.219 | 0/6 | 2/6 |

## Reads and updates separately

Request latencies in ms. PostgreSQL execution time is the mean per statement in each run, then the median across runs, in µs. It includes time waiting for row locks. It excludes application queuing, network transit and the implicit commit after the statement. Concurrent statements can overlap. Use the end-to-end time for a user-facing comparison.

| Mix | Clients | Pool | Operation | E / P p50 | E / P p95 | E / P p99 | Phoenix lower p95 | E / P SQL µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50/50 hot | 64 | 8 | Read | 16.990 / 16.476 | 28.150 / 29.727 | 44.538 / 39.042 | 3/6 | 28.1 / 24.5 |
| 50/50 hot | 64 | 8 | Update | 21.050 / 20.260 | 36.046 / 37.094 | 57.168 / 49.784 | 3/6 | 4,000.2 / 3,607.8 |
| 50/50 separate | 64 | 8 | Read | 4.787 / 8.024 | 9.040 / 13.814 | 18.832 / 21.719 | 0/6 | 15.1 / 17.0 |
| 50/50 separate | 64 | 8 | Update | 5.677 / 9.052 | 10.856 / 15.896 | 21.628 / 24.905 | 0/6 | 31.4 / 34.3 |

## Resource cost

CPU is process time in µs per completed request, separately for app, PostgreSQL sessions and client. PostgreSQL background work is excluded. Memory is app-only resident set size (RSS) in MiB with HTTP connections open. Peak is the process high-water mark including startup.

| Mix | Clients | Pool | E / P app CPU | E / P DB CPU | E / P client CPU | E / P RSS | E / P peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50/50 hot | 64 | 8 | 176.6 / 400.0 | 235.2 / 214.8 | 57.5 / 52.9 | 8.3 / 160.2 | 8.3 / 165.3 |
| 50/50 separate | 64 | 8 | 108.4 / 252.2 | 84.4 / 108.2 | 25.4 / 37.2 | 8.6 / 162.4 | 8.6 / 165.9 |

## Traffic and logging

Bytes per request. The HTTP columns count the client’s TCP payload including headers. The separate write-ahead log (WAL) column counts records attributed to the two SQL statements, excluding commit records. It measures neither network bytes nor physical disk I/O.

| Mix | Clients | Pool | HTTP request, both | E / P HTTP response | E / P statement WAL |
| --- | ---: | ---: | ---: | ---: | ---: |
| 50/50 hot | 64 | 8 | 64.5 | 156.0 / 239.0 | 63.3 / 63.2 |
| 50/50 separate | 64 | 8 | 66.5 | 156.0 / 239.0 | 39.3 / 39.3 |

## Sensitivity to host scheduling

CPU steal is time the virtual CPUs were unavailable to the guest, expressed as a percentage of elapsed time across each assigned set. Short samples make these tick counters coarse. The sensitivity check keeps a round only when all three sets lost at most 10% in both runs. No rounds are dropped from the main figures. The final column shows the median paired rate ratio for the retained subset.

| Mix | Clients | Pool | E / P app steal % | E / P DB steal % | E / P driver steal % | Retained | E / P subset |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50/50 hot | 64 | 8 | 9.0 / 10.9 | 10.1 / 9.2 | 7.4 / 6.8 | 3/6 | 0.94× |
| 50/50 separate | 64 | 8 | 9.0 / 12.8 | 8.1 / 11.3 | 8.8 / 9.1 | 2/6 | 1.46× |
