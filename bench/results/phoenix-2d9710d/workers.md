# Paired benchmark tables

173,771 timed operations across 36 runs and 0 separate idle room tests. Values are medians of 6 runs per framework. Parentheses give the total number of connections. Each row uses persistent connections. A broadcast counts once after the acknowledgement and all recipients, including the sender, have been checked.

## Throughput

Operations per second. Multipliers divide Blood Eagle by Phoenix within each round, then take the median and full range. The last column counts rounds with higher Blood Eagle throughput. Paced JSON has a fixed target. The two mixed rows share one measurement window.

| Workload | Blood Eagle | Phoenix | Ratio | Paired range | Eagle higher / 6 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5 ms wait (1) | 161 | 151 | 1.12× | 1.01–1.17× | 6 |
| 5 ms wait (16) | 2,474 | 2,334 | 1.02× | 0.90–1.24× | 4 |
| 5 ms wait (64) | 9,312 | 9,324 | 1.00× | 0.85–1.16× | 4 |

## Client latency

Milliseconds. Each value is the median of the per-run nearest-rank percentiles. The scheduled row includes client wake-up delay and backlog. Small sample counts make the 99th percentile particularly sensitive to isolated pauses.

| Workload | Blood Eagle p50 | p95 | p99 | Phoenix p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 ms wait (1) | 5.580 | 9.413 | 14.774 | 6.145 | 7.947 | 12.183 |
| 5 ms wait (16) | 5.603 | 8.662 | 28.975 | 6.388 | 8.751 | 12.597 |
| 5 ms wait (64) | 5.884 | 11.576 | 22.654 | 6.125 | 9.143 | 14.183 |

## CPU

Server process CPU in microseconds per operation, then average logical CPUs used by each server and load generator. Two CPUs were available to each in the published run. Mixed values include both paths, weighted by completions.

| Workload | Blood Eagle µs | Phoenix µs | Eagle CPUs | Phoenix CPUs | Eagle driver | Phoenix driver |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 ms wait (1) | 698.2 | 1323.0 | 0.11 | 0.19 | 0.06 | 0.03 |
| 5 ms wait (16) | 141.7 | 319.6 | 0.35 | 0.75 | 0.14 | 0.14 |
| 5 ms wait (64) | 74.2 | 118.1 | 0.69 | 1.11 | 0.30 | 0.24 |

## Server memory and traffic

Resident set size (RSS) in MiB at the end of timing with connections open. High is the kernel process high-water mark since launch, including warm-up. Linux accounts these counters separately and they can differ slightly. Up and down are mean TCP payload bytes per operation as seen by the client, including HTTP headers or WebSocket framing, excluding setup.

| Workload | Eagle RSS | High | Phoenix RSS | High | Eagle up | Down | Phoenix up | Down |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 ms wait (1) | 11.1 | 11.1 | 156.3 | 159.2 | 48.0 | 166.8 | 48.0 | 251.0 |
| 5 ms wait (16) | 12.3 | 12.3 | 158.2 | 158.8 | 48.0 | 168.0 | 48.0 | 251.0 |
| 5 ms wait (64) | 13.2 | 13.2 | 160.7 | 162.6 | 48.0 | 168.4 | 48.0 | 251.0 |

## Start-up and host interference

Time from process launch through a valid HTTP health response and process RSS 100 ms later, across all launches. Steal is CPU time the hypervisor withheld from the server's assigned virtual CPUs during a sample, as a percentage of their total wall-clock budget.

| Server | Launches | Ready ms | RSS MiB | Median steal | Max steal | Throttled runs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Blood Eagle | 18 | 11.88 | 9.41 | 9.0% | 31.1% | 0 |
| Phoenix | 18 | 1026.76 | 158.52 | 13.4% | 27.1% | 0 |

## Sensitivity to host scheduling

Secondary check only. Keep a pair when both the server and driver CPU sets lost at most 10% of their respective wall-clock budgets to steal time in both runs. Ratios are paired Blood Eagle / Phoenix throughput. A dash means fewer than two pairs qualified. Small samples do not establish statistical significance. The primary tables include every pair.

| Workload | Pairs retained | All pairs | Retained pairs |
| --- | ---: | ---: | ---: |
| 5 ms wait (1) | 5 / 6 | 1.12× | 1.10× |
| 5 ms wait (16) | 1 / 6 | 1.02× | — |
| 5 ms wait (64) | 1 / 6 | 1.00× | — |
