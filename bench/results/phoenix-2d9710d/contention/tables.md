# Contention study tables

[Findings](README.md) · [All metrics](summary.csv) · [Reproduce](../../../compare/postgres/contention/README.md)

Each rate and percentile is the median of the per-run values. Rate ratios divide the listed build’s rate by original Eagle in the same round before taking the median. Above 1 favors the listed build. Ranges and wins cover every round. The cap4 build limits updates per book. The book4 build limits reads and updates together. Pool counts PostgreSQL connections. Read and update percentiles within mixed batches are separate rows in the CSV.

The 50/50 hot mix is mixed50, the 80/20 hot mix is mixed80, spread gives each client a separate key, and bump increments one shared book. The web cases include a scheduled clock for paced requests and a breakdown of the two simultaneous workloads in isolation. RSS is end-of-run app memory or the joined snapshot for idle sockets.

## Selecting a write limit

4 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/pilot.jsonl)

| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mixed50 | 64 | 8 | eagle | 4,600 | — | — | 22.718 | 41.809 | 133.0 | 8.2 |
| mixed50 | 64 | 8 | cap1 | 3,639 | 0.82 (0.74–1.07) | 1/4 | 45.370 | 73.353 | 157.3 | 9.1 |
| mixed50 | 64 | 8 | cap2 | 4,801 | 1.11 (0.91–1.14) | 3/4 | 38.562 | 62.553 | 158.5 | 9.2 |
| mixed50 | 64 | 8 | cap4 | 4,997 | 1.09 (0.77–1.14) | 3/4 | 31.729 | 57.087 | 161.2 | 9.1 |
| bump | 16 | 8 | eagle | 1,962 | — | — | 16.890 | 38.794 | 214.2 | 7.4 |
| bump | 16 | 8 | cap1 | 1,515 | 0.70 (0.56–0.84) | 0/4 | 17.921 | 40.946 | 218.0 | 8.1 |
| bump | 16 | 8 | cap2 | 2,398 | 1.19 (0.86–1.57) | 3/4 | 11.135 | 16.124 | 226.5 | 8.1 |
| bump | 16 | 8 | cap4 | 2,873 | 1.27 (0.73–1.72) | 3/4 | 8.383 | 12.503 | 173.8 | 8.2 |

### Latency by operation in mixed batches

Ratios compare the indicated p99 to original Eagle in the same round. Below 1 favors the listed build.

| Work | Clients | Pool | Build | Op | p50 ms | p95 ms | p99 ms | p99 ratio | Lower p99 |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| mixed50 | 64 | 8 | eagle | read | 11.303 | 19.124 | 40.067 | — | — |
| mixed50 | 64 | 8 | cap1 | read | 0.230 | 0.555 | 2.068 | 0.05 | 4/4 |
| mixed50 | 64 | 8 | cap2 | read | 0.276 | 0.749 | 1.958 | 0.04 | 4/4 |
| mixed50 | 64 | 8 | cap4 | read | 0.279 | 0.692 | 1.990 | 0.05 | 4/4 |
| mixed50 | 64 | 8 | eagle | bump | 14.036 | 25.253 | 43.629 | — | — |
| mixed50 | 64 | 8 | cap1 | bump | 30.633 | 56.392 | 127.613 | 2.79 | 1/4 |
| mixed50 | 64 | 8 | cap2 | bump | 23.511 | 45.009 | 71.019 | 1.63 | 1/4 |
| mixed50 | 64 | 8 | cap4 | bump | 22.819 | 42.505 | 62.905 | 1.35 | 0/4 |

## Instrumented builds

3 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/profile.jsonl)

Median across runs of mean stage duration per operation, in milliseconds. The worker column includes time parked before dispatch. The queue and service boundaries differ between runtimes. Lock and WAL I/O are percentages of PostgreSQL session samples.

| Work | Build | Op | Worker | Queue | Service | PostgreSQL execution | Lock % | WAL I/O % |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| mixed50 | eagle | read | 11.080 | 8.482 | 0.253 | 0.030 | 69.3 | 11.0 |
| mixed50 | phoenix | read | — | 23.834 | 0.381 | 0.029 | 67.2 | 11.0 |
| mixed50 | cap4 | read | 0.037 | 0.044 | 0.249 | 0.021 | 28.9 | 11.0 |
| mixed50 | eagle | bump | 11.075 | 8.429 | 5.406 | 4.383 | 69.3 | 11.0 |
| mixed50 | phoenix | bump | — | 23.767 | 6.305 | 4.973 | 67.2 | 11.0 |
| mixed50 | cap4 | bump | 35.490 | 0.030 | 2.288 | 1.451 | 28.9 | 11.0 |
| spread | eagle | read | 4.360 | 3.666 | 0.409 | 0.025 | 0.0 | 11.8 |
| spread | phoenix | read | — | 8.165 | 0.404 | 0.017 | 0.0 | 10.8 |
| spread | cap4 | read | 4.468 | 3.339 | 0.404 | 0.024 | 0.0 | 11.9 |
| spread | eagle | bump | 4.374 | 3.541 | 2.002 | 0.047 | 0.0 | 11.8 |
| spread | phoenix | bump | — | 8.222 | 1.589 | 0.033 | 0.0 | 10.8 |
| spread | cap4 | bump | 4.299 | 3.726 | 1.979 | 0.044 | 0.0 | 11.9 |
| bump | eagle | bump | 0.054 | 4.764 | 5.144 | 4.223 | 69.3 | 10.6 |
| bump | phoenix | bump | — | 4.475 | 4.719 | 3.628 | 67.6 | 10.8 |
| bump | cap4 | bump | 8.868 | 0.052 | 2.863 | 1.735 | 28.5 | 10.8 |

## Three-way comparison

6 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/focus.jsonl)

| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mixed50 | 64 | 8 | eagle | 3,326 | — | — | 37.079 | 63.462 | 168.4 | 8.2 |
| mixed50 | 64 | 8 | phoenix | 2,594 | 0.64 (0.44–1.34) | 1/6 | 49.960 | 75.728 | 480.3 | 158.8 |
| mixed50 | 64 | 8 | cap4 | 2,359 | 0.96 (0.45–1.56) | 3/6 | 82.683 | 116.488 | 297.5 | 9.1 |
| spread | 64 | 8 | eagle | 8,040 | — | — | 13.805 | 24.982 | 136.5 | 8.6 |
| spread | 64 | 8 | phoenix | 7,085 | 0.81 (0.58–1.12) | 2/6 | 16.556 | 27.980 | 249.2 | 163.0 |
| spread | 64 | 8 | cap4 | 8,169 | 0.96 (0.67–1.59) | 2/6 | 13.644 | 19.927 | 141.4 | 8.7 |
| bump | 16 | 8 | eagle | 1,534 | — | — | 23.124 | 39.019 | 261.7 | 7.4 |
| bump | 16 | 8 | phoenix | 1,261 | 0.80 (0.61–1.14) | 1/6 | 28.222 | 42.753 | 807.4 | 159.6 |
| bump | 16 | 8 | cap4 | 1,959 | 1.03 (0.83–2.04) | 3/6 | 16.124 | 28.686 | 255.2 | 8.2 |

### Latency by operation in mixed batches

Ratios compare the indicated p99 to original Eagle in the same round. Below 1 favors the listed build.

| Work | Clients | Pool | Build | Op | p50 ms | p95 ms | p99 ms | p99 ratio | Lower p99 |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| mixed50 | 64 | 8 | eagle | read | 15.290 | 32.406 | 53.116 | — | — |
| mixed50 | 64 | 8 | phoenix | read | 19.532 | 43.812 | 67.438 | 1.50 | 2/6 |
| mixed50 | 64 | 8 | cap4 | read | 0.470 | 2.293 | 4.131 | 0.06 | 6/6 |
| mixed50 | 64 | 8 | eagle | bump | 18.953 | 40.552 | 69.902 | — | — |
| mixed50 | 64 | 8 | phoenix | bump | 24.024 | 54.333 | 80.960 | 1.45 | 2/6 |
| mixed50 | 64 | 8 | cap4 | bump | 42.866 | 98.792 | 146.623 | 1.64 | 2/6 |
| spread | 64 | 8 | eagle | read | 6.042 | 12.244 | 24.371 | — | — |
| spread | 64 | 8 | phoenix | read | 7.501 | 15.541 | 24.557 | 0.90 | 3/6 |
| spread | 64 | 8 | cap4 | read | 6.603 | 12.472 | 18.557 | 0.91 | 3/6 |
| spread | 64 | 8 | eagle | bump | 7.291 | 14.624 | 25.717 | — | — |
| spread | 64 | 8 | phoenix | bump | 8.381 | 17.766 | 30.810 | 1.04 | 3/6 |
| spread | 64 | 8 | cap4 | bump | 7.821 | 14.263 | 20.916 | 0.99 | 3/6 |

## PostgreSQL regression checks

4 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/matrix.jsonl)

| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| read | 1 | 1 | eagle | 4,424 | — | — | 0.575 | 1.585 | 132.7 | 6.9 |
| read | 1 | 1 | cap4 | 4,389 | 1.36 (0.58–1.43) | 3/4 | 0.542 | 1.398 | 142.5 | 7.0 |
| bump | 1 | 1 | eagle | 1,072 | — | — | 2.278 | 4.012 | 255.9 | 6.5 |
| bump | 1 | 1 | cap4 | 1,261 | 1.16 (0.91–1.49) | 3/4 | 1.553 | 3.397 | 210.9 | 6.6 |
| read | 16 | 1 | eagle | 9,007 | — | — | 3.470 | 6.329 | 117.3 | 7.1 |
| read | 16 | 1 | cap4 | 9,341 | 1.15 (0.66–1.62) | 2/4 | 3.676 | 5.934 | 118.2 | 7.2 |
| read | 16 | 4 | eagle | 16,887 | — | — | 1.692 | 2.331 | 89.7 | 7.8 |
| read | 16 | 4 | cap4 | 21,909 | 1.15 (0.98–1.31) | 3/4 | 1.103 | 1.370 | 83.0 | 7.9 |
| read | 16 | 8 | eagle | 16,920 | — | — | 1.881 | 3.254 | 103.4 | 8.7 |
| read | 16 | 8 | cap4 | 18,031 | 1.08 (1.03–1.14) | 4/4 | 1.561 | 2.342 | 94.2 | 8.8 |
| bump | 16 | 1 | eagle | 1,798 | — | — | 19.759 | 31.364 | 213.6 | 6.5 |
| bump | 16 | 1 | cap4 | 1,858 | 0.98 (0.86–1.41) | 1/4 | 17.432 | 27.361 | 197.1 | 6.7 |
| bump | 16 | 4 | eagle | 1,455 | — | — | 24.495 | 66.799 | 277.9 | 6.9 |
| bump | 16 | 4 | cap4 | 1,846 | 1.02 (0.89–1.52) | 2/4 | 17.289 | 32.870 | 321.1 | 7.1 |
| bump | 16 | 8 | eagle | 1,889 | — | — | 17.837 | 25.045 | 244.7 | 7.4 |
| bump | 16 | 8 | cap4 | 1,893 | 1.12 (0.83–1.30) | 3/4 | 14.316 | 20.419 | 253.3 | 8.1 |
| mixed80 | 16 | 1 | eagle | 2,933 | — | — | 11.331 | 16.673 | 195.7 | 7.0 |
| mixed80 | 16 | 1 | cap4 | 4,060 | 1.41 (1.27–1.57) | 4/4 | 7.464 | 12.103 | 139.5 | 7.1 |
| mixed80 | 16 | 4 | eagle | 7,612 | — | — | 4.941 | 6.985 | 155.5 | 7.4 |
| mixed80 | 16 | 4 | cap4 | 5,877 | 0.83 (0.68–0.91) | 0/4 | 8.983 | 16.798 | 189.0 | 7.6 |
| mixed80 | 16 | 8 | eagle | 6,997 | — | — | 7.088 | 14.346 | 131.2 | 7.9 |
| mixed80 | 16 | 8 | cap4 | 8,349 | 1.11 (1.03–1.45) | 4/4 | 8.434 | 10.754 | 140.8 | 8.4 |
| mixed50 | 16 | 1 | eagle | 2,636 | — | — | 10.883 | 17.292 | 168.2 | 6.8 |
| mixed50 | 16 | 1 | cap4 | 2,539 | 0.89 (0.58–1.72) | 2/4 | 14.856 | 27.995 | 206.1 | 7.1 |
| mixed50 | 16 | 4 | eagle | 4,009 | — | — | 8.032 | 16.116 | 152.3 | 7.2 |
| mixed50 | 16 | 4 | cap4 | 3,749 | 0.89 (0.86–1.37) | 1/4 | 11.808 | 22.202 | 167.8 | 7.4 |
| mixed50 | 16 | 8 | eagle | 3,524 | — | — | 11.239 | 20.506 | 172.6 | 7.7 |
| mixed50 | 16 | 8 | cap4 | 3,804 | 1.20 (1.03–1.60) | 4/4 | 11.541 | 17.706 | 180.9 | 8.4 |
| spread | 16 | 1 | eagle | 2,069 | — | — | 14.072 | 32.818 | 227.2 | 7.0 |
| spread | 16 | 1 | cap4 | 2,315 | 1.17 (0.61–2.32) | 2/4 | 15.873 | 22.995 | 201.8 | 7.0 |
| spread | 16 | 4 | eagle | 5,388 | — | — | 6.094 | 9.359 | 163.6 | 7.5 |
| spread | 16 | 4 | cap4 | 4,552 | 0.84 (0.65–1.00) | 1/4 | 8.687 | 19.133 | 199.5 | 7.7 |
| spread | 16 | 8 | eagle | 8,582 | — | — | 4.299 | 6.485 | 137.8 | 8.2 |
| spread | 16 | 8 | cap4 | 7,925 | 0.89 (0.73–0.96) | 0/4 | 5.316 | 10.414 | 152.3 | 8.4 |
| mixed80 | 64 | 8 | eagle | 6,019 | — | — | 20.019 | 34.440 | 152.8 | 8.2 |
| mixed80 | 64 | 8 | cap4 | 5,346 | 1.02 (0.79–1.27) | 2/4 | 58.696 | 80.079 | 181.1 | 8.8 |
| mixed50 | 64 | 8 | eagle | 2,207 | — | — | 61.204 | 77.186 | 234.9 | 7.9 |
| mixed50 | 64 | 8 | cap4 | 2,864 | 1.26 (0.79–2.11) | 3/4 | 55.571 | 77.816 | 232.3 | 8.6 |
| spread | 64 | 8 | eagle | 6,153 | — | — | 20.794 | 43.608 | 181.3 | 8.3 |
| spread | 64 | 8 | cap4 | 7,031 | 0.94 (0.51–5.19) | 2/4 | 19.401 | 34.915 | 196.7 | 8.5 |

### Latency by operation in mixed batches

Ratios compare the indicated p99 to original Eagle in the same round. Below 1 favors the listed build.

| Work | Clients | Pool | Build | Op | p50 ms | p95 ms | p99 ms | p99 ratio | Lower p99 |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| mixed80 | 16 | 1 | eagle | read | 4.227 | 11.268 | 16.367 | — | — |
| mixed80 | 16 | 1 | cap4 | read | 3.163 | 7.321 | 11.934 | 0.62 | 4/4 |
| mixed80 | 16 | 1 | eagle | bump | 4.759 | 11.918 | 17.696 | — | — |
| mixed80 | 16 | 1 | cap4 | bump | 3.521 | 7.959 | 14.140 | 0.76 | 4/4 |
| mixed80 | 16 | 4 | eagle | read | 1.719 | 4.002 | 5.885 | — | — |
| mixed80 | 16 | 4 | cap4 | read | 1.343 | 4.788 | 9.332 | 1.46 | 1/4 |
| mixed80 | 16 | 4 | eagle | bump | 3.122 | 6.538 | 8.719 | — | — |
| mixed80 | 16 | 4 | cap4 | bump | 5.495 | 16.228 | 24.522 | 2.35 | 0/4 |
| mixed80 | 16 | 8 | eagle | read | 1.086 | 2.614 | 4.258 | — | — |
| mixed80 | 16 | 8 | cap4 | read | 0.467 | 1.038 | 1.585 | 0.44 | 4/4 |
| mixed80 | 16 | 8 | eagle | bump | 4.459 | 12.562 | 23.992 | — | — |
| mixed80 | 16 | 8 | cap4 | bump | 7.210 | 10.754 | 12.237 | 0.73 | 4/4 |
| mixed50 | 16 | 1 | eagle | read | 5.109 | 10.548 | 17.292 | — | — |
| mixed50 | 16 | 1 | cap4 | read | 2.950 | 6.863 | 14.122 | 1.15 | 2/4 |
| mixed50 | 16 | 1 | eagle | bump | 5.540 | 11.137 | 17.610 | — | — |
| mixed50 | 16 | 1 | cap4 | bump | 8.642 | 17.850 | 40.694 | 2.97 | 1/4 |
| mixed50 | 16 | 4 | eagle | read | 2.620 | 6.452 | 12.571 | — | — |
| mixed50 | 16 | 4 | cap4 | read | 0.552 | 1.629 | 3.411 | 0.31 | 4/4 |
| mixed50 | 16 | 4 | eagle | bump | 3.944 | 9.124 | 22.278 | — | — |
| mixed50 | 16 | 4 | cap4 | bump | 6.301 | 15.854 | 25.406 | 1.23 | 1/4 |
| mixed50 | 16 | 8 | eagle | read | 2.057 | 5.561 | 9.095 | — | — |
| mixed50 | 16 | 8 | cap4 | read | 0.311 | 0.902 | 1.845 | 0.19 | 4/4 |
| mixed50 | 16 | 8 | eagle | bump | 5.250 | 13.995 | 28.382 | — | — |
| mixed50 | 16 | 8 | cap4 | bump | 6.836 | 15.322 | 21.586 | 0.80 | 2/4 |
| spread | 16 | 1 | eagle | read | 6.641 | 13.640 | 31.632 | — | — |
| spread | 16 | 1 | cap4 | read | 5.363 | 15.320 | 21.216 | 0.82 | 3/4 |
| spread | 16 | 1 | eagle | bump | 7.068 | 14.668 | 36.114 | — | — |
| spread | 16 | 1 | cap4 | bump | 5.793 | 16.658 | 25.436 | 0.63 | 3/4 |
| spread | 16 | 4 | eagle | read | 2.083 | 5.220 | 7.982 | — | — |
| spread | 16 | 4 | cap4 | read | 2.180 | 7.243 | 16.055 | 1.67 | 2/4 |
| spread | 16 | 4 | eagle | bump | 2.914 | 6.898 | 10.347 | — | — |
| spread | 16 | 4 | cap4 | bump | 3.165 | 10.002 | 19.755 | 1.92 | 2/4 |
| spread | 16 | 8 | eagle | read | 1.128 | 2.824 | 4.191 | — | — |
| spread | 16 | 8 | cap4 | read | 1.147 | 3.442 | 7.000 | 1.67 | 0/4 |
| spread | 16 | 8 | eagle | bump | 2.248 | 5.096 | 7.772 | — | — |
| spread | 16 | 8 | cap4 | bump | 2.315 | 6.421 | 11.915 | 1.37 | 0/4 |
| mixed80 | 64 | 8 | eagle | read | 8.695 | 16.445 | 30.385 | — | — |
| mixed80 | 64 | 8 | cap4 | read | 0.485 | 3.284 | 6.632 | 0.21 | 4/4 |
| mixed80 | 64 | 8 | eagle | bump | 13.156 | 26.073 | 47.689 | — | — |
| mixed80 | 64 | 8 | cap4 | bump | 45.031 | 80.079 | 84.553 | 2.36 | 0/4 |
| mixed50 | 64 | 8 | eagle | read | 20.779 | 52.903 | 70.199 | — | — |
| mixed50 | 64 | 8 | cap4 | read | 0.446 | 1.994 | 4.000 | 0.06 | 4/4 |
| mixed50 | 64 | 8 | eagle | bump | 26.658 | 64.894 | 81.092 | — | — |
| mixed50 | 64 | 8 | cap4 | bump | 43.435 | 73.257 | 79.097 | 1.27 | 2/4 |
| spread | 64 | 8 | eagle | read | 8.449 | 18.740 | 40.293 | — | — |
| spread | 64 | 8 | cap4 | read | 9.059 | 17.183 | 29.169 | 1.38 | 2/4 |
| spread | 64 | 8 | eagle | bump | 9.975 | 22.150 | 45.114 | — | — |
| spread | 64 | 8 | cap4 | bump | 10.545 | 21.379 | 41.230 | 1.46 | 2/4 |

## HTTP, SQLite and WebSocket regression checks

4 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/web.jsonl)

| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| health | 1 | — | eagle | 32,790 | — | — | 0.050 | 0.101 | 15.0 | 8.5 |
| health | 1 | — | cap4 | 32,488 | 0.99 (0.86–1.10) | 1/4 | 0.046 | 0.081 | 15.4 | 8.6 |
| health | 16 | — | eagle | 164,212 | — | — | 0.184 | 0.362 | 5.3 | 8.5 |
| health | 16 | — | cap4 | 164,214 | 0.96 (0.95–1.10) | 1/4 | 0.185 | 0.402 | 5.6 | 8.7 |
| lookup | 1 | — | eagle | 13,229 | — | — | 0.140 | 0.435 | 44.7 | 10.2 |
| lookup | 1 | — | cap4 | 14,011 | 1.20 (0.55–2.00) | 3/4 | 0.147 | 0.448 | 43.3 | 10.4 |
| lookup | 4 | — | eagle | 34,470 | — | — | 0.308 | 0.590 | 26.9 | 10.6 |
| lookup | 4 | — | cap4 | 37,826 | 1.14 (0.73–1.46) | 3/4 | 0.196 | 0.461 | 24.7 | 10.7 |
| lookup | 16 | — | eagle | 72,511 | — | — | 0.365 | 0.664 | 19.6 | 10.8 |
| lookup | 16 | — | cap4 | 67,864 | 0.92 (0.86–1.00) | 1/4 | 0.321 | 0.742 | 20.3 | 11.0 |
| lookup | 64 | — | eagle | 79,496 | — | — | 1.278 | 1.857 | 16.7 | 11.1 |
| lookup | 64 | — | cap4 | 74,107 | 0.95 (0.72–1.04) | 2/4 | 1.414 | 2.535 | 17.9 | 11.1 |
| missing | 16 | — | eagle | 81,740 | — | — | 0.262 | 0.378 | 17.4 | 9.7 |
| missing | 16 | — | cap4 | 76,643 | 0.95 (0.81–2.03) | 2/4 | 0.282 | 0.415 | 18.6 | 9.8 |
| html | 1 | — | eagle | 12,479 | — | — | 0.154 | 0.459 | 50.9 | 9.7 |
| html | 1 | — | cap4 | 12,995 | 1.06 (0.76–1.15) | 3/4 | 0.134 | 0.366 | 47.5 | 9.8 |
| html | 16 | — | eagle | 66,147 | — | — | 0.387 | 0.672 | 24.3 | 10.4 |
| html | 16 | — | cap4 | 56,674 | 0.94 (0.62–1.03) | 2/4 | 0.456 | 0.786 | 24.7 | 10.5 |
| quote | 1 | — | eagle | 15,942 | — | — | 0.111 | 0.265 | 38.6 | 10.1 |
| quote | 1 | — | cap4 | 14,261 | 0.89 (0.62–1.32) | 2/4 | 0.132 | 0.389 | 43.0 | 10.3 |
| quote | 16 | — | eagle | 69,039 | — | — | 0.376 | 0.651 | 19.5 | 10.7 |
| quote | 16 | — | cap4 | 64,560 | 0.96 (0.79–1.02) | 1/4 | 0.409 | 0.906 | 21.1 | 10.9 |
| echo | 1 | — | eagle | 6,411 | — | — | 0.299 | 1.103 | 115.2 | 10.6 |
| echo | 1 | — | cap4 | 6,431 | 1.04 (0.81–1.29) | 2/4 | 0.292 | 0.654 | 105.3 | 10.8 |
| echo | 16 | — | eagle | 16,710 | — | — | 1.639 | 3.925 | 75.2 | 26.8 |
| echo | 16 | — | cap4 | 18,015 | 1.06 (0.87–1.35) | 3/4 | 1.360 | 2.481 | 73.7 | 27.5 |
| read | 1 | — | eagle | 9,668 | — | — | 0.220 | 0.584 | 70.4 | 10.7 |
| read | 1 | — | cap4 | 8,927 | 0.88 (0.56–1.20) | 1/4 | 0.265 | 0.479 | 80.7 | 10.9 |
| read | 16 | — | eagle | 31,654 | — | — | 1.000 | 2.150 | 50.6 | 11.0 |
| read | 16 | — | cap4 | 29,686 | 0.98 (0.79–1.13) | 2/4 | 1.072 | 2.175 | 50.3 | 11.0 |
| bump | 1 | — | eagle | 6,291 | — | — | 0.332 | 0.884 | 121.3 | 10.0 |
| bump | 1 | — | cap4 | 4,752 | 0.85 (0.44–1.30) | 1/4 | 0.441 | 1.464 | 152.6 | 10.3 |
| bump | 16 | — | eagle | 21,680 | — | — | 1.249 | 2.023 | 83.6 | 10.2 |
| bump | 16 | — | cap4 | 15,062 | 0.76 (0.57–1.12) | 1/4 | 2.024 | 3.350 | 104.8 | 10.4 |
| wait | 1 | — | eagle | 173 | — | — | 6.767 | 9.397 | 385.6 | 9.4 |
| wait | 1 | — | cap4 | 170 | 0.98 (0.96–1.01) | 1/4 | 7.114 | 9.112 | 498.2 | 9.6 |
| wait | 16 | — | eagle | 2,804 | — | — | 7.190 | 11.980 | 66.3 | 10.1 |
| wait | 16 | — | cap4 | 2,874 | 1.01 (1.00–1.05) | 3/4 | 6.421 | 8.152 | 63.8 | 10.2 |
| wait | 64 | — | eagle | 6,074 | — | — | 11.559 | 15.079 | 48.6 | 10.4 |
| wait | 64 | — | cap4 | 6,122 | 1.01 (0.99–1.01) | 3/4 | 11.754 | 13.004 | 47.2 | 10.7 |
| isolation | 33 | — | eagle | 29,648 | — | — | 5.424 | 6.312 | 22.6 | 10.3 |
| isolation | 33 | — | cap4 | 31,378 | 1.06 (0.90–1.22) | 2/4 | 5.510 | 6.201 | 21.6 | 10.4 |
| isolation / health | 33 | — | eagle | 23,826 | — | — | 0.098 | 0.264 | — | — |
| isolation / health | 33 | — | cap4 | 25,522 | 1.07 (0.88–1.26) | 2/4 | 0.081 | 0.211 | — | — |
| isolation / wait | 33 | — | eagle | 5,875 | — | — | 6.320 | 8.186 | — | — |
| isolation / wait | 33 | — | cap4 | 5,870 | 0.99 (0.96–1.06) | 2/4 | 6.183 | 7.544 | — | — |
| paced | 16 | — | eagle | 8,005 | — | — | 1.268 | 2.773 | 29.0 | 10.2 |
| paced | 16 | — | cap4 | 8,012 | 1.00 (1.00–1.00) | 2/4 | 1.514 | 3.510 | 30.5 | 10.5 |
| paced / scheduled | 16 | — | eagle | 8,005 | — | — | 2.732 | 5.236 | — | — |
| paced / scheduled | 16 | — | cap4 | 8,012 | 1.00 (1.00–1.00) | 2/4 | 3.179 | 6.248 | — | — |
| heartbeat | 1 | — | eagle | 25,823 | — | — | 0.065 | 0.143 | 16.9 | 8.5 |
| heartbeat | 1 | — | cap4 | 27,956 | 1.07 (0.94–1.19) | 3/4 | 0.060 | 0.111 | 15.8 | 8.7 |
| heartbeat | 16 | — | eagle | 142,984 | — | — | 0.217 | 0.663 | 5.9 | 8.7 |
| heartbeat | 16 | — | cap4 | 127,629 | 0.99 (0.69–1.09) | 2/4 | 0.329 | 0.956 | 6.6 | 8.7 |
| fanout | 1 | — | eagle | 24,500 | — | — | 0.074 | 0.194 | 17.8 | 8.7 |
| fanout | 1 | — | cap4 | 25,867 | 1.06 (1.00–3.64) | 3/4 | 0.063 | 0.132 | 17.3 | 8.7 |
| fanout | 16 | — | eagle | 5,640 | — | — | 0.238 | 0.488 | 105.0 | 8.7 |
| fanout | 16 | — | cap4 | 5,745 | 1.03 (0.96–1.11) | 3/4 | 0.238 | 0.439 | 105.3 | 8.8 |
| fanout | 64 | — | eagle | 1,612 | — | — | 0.780 | 1.397 | 385.5 | 9.0 |
| fanout | 64 | — | cap4 | 1,707 | 1.06 (1.02–1.13) | 4/4 | 0.755 | 1.599 | 353.6 | 9.1 |
| idle | 512 | — | eagle | — | — | — | — | — | — | 11.9 |
| idle | 512 | — | cap4 | — | — | — | — | — | — | 12.1 |

## Follow-up · limit both operations or updates alone

6 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/bookwide.jsonl)

| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mixed50 | 64 | 8 | eagle | 3,525 | — | — | 37.007 | 67.960 | 148.9 | 8.3 |
| mixed50 | 64 | 8 | cap4 | 3,853 | 0.96 (0.64–1.23) | 3/6 | 46.838 | 69.987 | 178.8 | 9.1 |
| mixed50 | 64 | 8 | book4 | 4,086 | 1.16 (0.76–1.41) | 3/6 | 33.654 | 59.295 | 177.7 | 8.9 |
| mixed80 | 64 | 8 | eagle | 9,378 | — | — | 12.302 | 19.497 | 108.3 | 8.6 |
| mixed80 | 64 | 8 | cap4 | 10,296 | 1.10 (0.82–2.00) | 4/6 | 31.111 | 41.995 | 121.5 | 9.1 |
| mixed80 | 64 | 8 | book4 | 6,226 | 0.65 (0.14–1.40) | 2/6 | 21.396 | 39.889 | 158.1 | 9.0 |
| spread | 64 | 8 | eagle | 12,566 | — | — | 9.485 | 14.192 | 97.2 | 8.7 |
| spread | 64 | 8 | cap4 | 11,730 | 0.97 (0.80–1.38) | 3/6 | 9.748 | 14.790 | 101.5 | 8.8 |
| spread | 64 | 8 | book4 | 11,842 | 1.11 (0.70–1.28) | 4/6 | 9.744 | 13.618 | 97.6 | 8.8 |
| read | 16 | 8 | eagle | 16,799 | — | — | 1.995 | 3.959 | 100.3 | 8.9 |
| read | 16 | 8 | cap4 | 17,492 | 1.01 (0.50–1.74) | 3/6 | 1.728 | 3.445 | 98.9 | 9.0 |
| read | 16 | 8 | book4 | 14,577 | 0.79 (0.70–1.43) | 1/6 | 1.531 | 3.460 | 106.2 | 8.9 |
| mixed80 | 16 | 4 | eagle | 9,227 | — | — | 3.949 | 7.072 | 114.1 | 7.6 |
| mixed80 | 16 | 4 | cap4 | 8,103 | 0.84 (0.73–1.52) | 1/6 | 6.005 | 10.693 | 135.3 | 7.8 |
| mixed80 | 16 | 4 | book4 | 8,531 | 0.95 (0.62–1.33) | 2/6 | 3.734 | 6.236 | 131.7 | 7.8 |
| spread | 16 | 8 | eagle | 11,881 | — | — | 2.820 | 5.581 | 106.6 | 8.5 |
| spread | 16 | 8 | cap4 | 9,750 | 0.89 (0.54–1.14) | 2/6 | 3.782 | 6.244 | 123.5 | 8.6 |
| spread | 16 | 8 | book4 | 11,497 | 0.94 (0.54–1.06) | 2/6 | 3.141 | 5.731 | 113.6 | 8.5 |

### Latency by operation in mixed batches

Ratios compare the indicated p99 to original Eagle in the same round. Below 1 favors the listed build.

| Work | Clients | Pool | Build | Op | p50 ms | p95 ms | p99 ms | p99 ratio | Lower p99 |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| mixed50 | 64 | 8 | eagle | read | 13.345 | 31.804 | 61.425 | — | — |
| mixed50 | 64 | 8 | cap4 | read | 0.337 | 1.524 | 3.213 | 0.07 | 6/6 |
| mixed50 | 64 | 8 | book4 | read | 12.464 | 32.360 | 57.917 | 0.77 | 5/6 |
| mixed50 | 64 | 8 | eagle | bump | 16.723 | 40.480 | 77.763 | — | — |
| mixed50 | 64 | 8 | cap4 | bump | 28.485 | 60.080 | 108.243 | 1.16 | 2/6 |
| mixed50 | 64 | 8 | book4 | bump | 13.717 | 34.840 | 60.723 | 0.61 | 5/6 |
| mixed80 | 64 | 8 | eagle | read | 5.441 | 10.208 | 14.466 | — | — |
| mixed80 | 64 | 8 | cap4 | read | 0.395 | 1.261 | 3.095 | 0.24 | 6/6 |
| mixed80 | 64 | 8 | book4 | read | 7.721 | 21.113 | 39.178 | 3.36 | 1/6 |
| mixed80 | 64 | 8 | eagle | bump | 8.088 | 16.266 | 30.813 | — | — |
| mixed80 | 64 | 8 | cap4 | bump | 27.751 | 41.995 | 49.389 | 2.05 | 2/6 |
| mixed80 | 64 | 8 | book4 | bump | 8.781 | 23.001 | 45.818 | 2.59 | 1/6 |
| spread | 64 | 8 | eagle | read | 4.053 | 8.462 | 13.134 | — | — |
| spread | 64 | 8 | cap4 | read | 4.396 | 8.932 | 13.492 | 1.00 | 3/6 |
| spread | 64 | 8 | book4 | read | 4.553 | 9.141 | 13.057 | 0.90 | 4/6 |
| spread | 64 | 8 | eagle | bump | 4.786 | 10.159 | 15.418 | — | — |
| spread | 64 | 8 | cap4 | bump | 5.219 | 10.352 | 15.841 | 1.01 | 3/6 |
| spread | 64 | 8 | book4 | bump | 5.268 | 10.316 | 14.306 | 0.82 | 4/6 |
| mixed80 | 16 | 4 | eagle | read | 1.186 | 3.140 | 5.841 | — | — |
| mixed80 | 16 | 4 | cap4 | read | 0.949 | 2.611 | 4.566 | 0.96 | 3/6 |
| mixed80 | 16 | 4 | book4 | read | 1.382 | 3.109 | 5.454 | 1.09 | 3/6 |
| mixed80 | 16 | 4 | eagle | bump | 2.168 | 5.673 | 10.147 | — | — |
| mixed80 | 16 | 4 | cap4 | bump | 3.730 | 10.634 | 14.439 | 2.02 | 1/6 |
| mixed80 | 16 | 4 | book4 | bump | 2.177 | 5.225 | 8.098 | 0.86 | 4/6 |
| spread | 16 | 8 | eagle | read | 0.793 | 1.700 | 3.569 | — | — |
| spread | 16 | 8 | cap4 | read | 0.820 | 2.392 | 4.158 | 1.02 | 3/6 |
| spread | 16 | 8 | book4 | read | 0.781 | 1.820 | 4.047 | 0.91 | 3/6 |
| spread | 16 | 8 | eagle | bump | 1.465 | 3.418 | 6.541 | — | — |
| spread | 16 | 8 | cap4 | bump | 1.656 | 4.358 | 7.357 | 0.98 | 4/6 |
| spread | 16 | 8 | book4 | bump | 1.504 | 3.845 | 6.532 | 0.91 | 4/6 |

## Longer SQLite and HTTP checks

6 rounds per configuration. [Samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/webcheck.jsonl)

| Work | Clients | Pool | Build | Ops/s | Rate ratio (range) | Rate wins | p95 ms | p99 ms | App µs/op | RSS MiB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| read | 1 | — | eagle | 9,881 | — | — | 0.198 | 0.569 | 72.0 | 10.8 |
| read | 1 | — | cap4 | 12,149 | 1.30 (0.88–1.91) | 5/6 | 0.118 | 0.244 | 61.5 | 10.9 |
| bump | 1 | — | eagle | 7,943 | — | — | 0.190 | 0.487 | 98.9 | 10.2 |
| bump | 1 | — | cap4 | 6,876 | 0.92 (0.76–1.04) | 2/6 | 0.223 | 0.548 | 114.1 | 10.2 |
| bump | 16 | — | eagle | 22,613 | — | — | 1.103 | 2.632 | 78.4 | 10.3 |
| bump | 16 | — | cap4 | 19,545 | 0.84 (0.72–1.08) | 1/6 | 1.178 | 2.679 | 86.4 | 10.4 |
| quote | 1 | — | eagle | 15,281 | — | — | 0.113 | 0.308 | 41.0 | 10.0 |
| quote | 1 | — | cap4 | 16,600 | 1.18 (0.78–2.54) | 4/6 | 0.094 | 0.190 | 37.1 | 10.3 |
| lookup | 16 | — | eagle | 76,242 | — | — | 0.280 | 0.483 | 19.2 | 10.8 |
| lookup | 16 | — | cap4 | 77,802 | 1.00 (0.91–1.21) | 3/6 | 0.285 | 0.434 | 18.1 | 11.0 |
| paced | 16 | — | eagle | 8,004 | — | — | 0.912 | 2.298 | 26.4 | 10.5 |
| paced | 16 | — | cap4 | 8,005 | 1.00 (1.00–1.00) | 3/6 | 0.665 | 1.896 | 23.9 | 10.6 |
| paced / scheduled | 16 | — | eagle | 8,004 | — | — | 1.995 | 3.163 | — | — |
| paced / scheduled | 16 | — | cap4 | 8,005 | 1.00 (1.00–1.00) | 3/6 | 1.542 | 2.990 | — | — |
