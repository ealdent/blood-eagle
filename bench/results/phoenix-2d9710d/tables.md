# Paired benchmark tables

9,285,860 timed operations across 324 runs and 12 separate idle room tests. Values are medians of 6 runs per framework. Parentheses give the total number of connections. Each row uses persistent connections. A broadcast counts once after the acknowledgement and all recipients, including the sender, have been checked.

## Throughput

Operations per second. Multipliers divide Blood Eagle by Phoenix within each round, then take the median and full range. The last column counts rounds with higher Blood Eagle throughput. Paced JSON has a fixed target. The two mixed rows share one measurement window.

| Workload | Blood Eagle | Phoenix | Ratio | Paired range | Eagle higher / 6 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Health (1) | 25,983 | 9,505 | 2.49× | 1.90–3.89× | 6 |
| Health (16) | 149,872 | 28,023 | 5.30× | 4.44–6.69× | 6 |
| JSON lookup (1) | 16,129 | 9,562 | 1.67× | 0.90–2.38× | 5 |
| JSON lookup (4) | 33,752 | 25,048 | 1.44× | 0.96–2.10× | 4 |
| JSON lookup (16) | 60,193 | 29,460 | 2.05× | 1.58–2.90× | 6 |
| JSON lookup (64) | 77,972 | 25,454 | 2.95× | 2.52–3.24× | 6 |
| 400 / 404 (16) | 71,201 | 28,601 | 2.49× | 1.71–5.74× | 6 |
| HTML list (1) | 8,383 | 6,646 | 1.57× | 0.68–4.12× | 4 |
| HTML list (16) | 61,658 | 25,167 | 2.26× | 1.10–4.49× | 6 |
| JSON quote (1) | 8,730 | 7,594 | 1.37× | 0.99–2.40× | 5 |
| JSON quote (16) | 61,250 | 23,556 | 2.46× | 1.71–3.58× | 6 |
| 64 KiB echo (1) | 3,098 | 4,685 | 0.83× | 0.46–1.02× | 1 |
| 64 KiB echo (16) | 15,676 | 15,047 | 0.92× | 0.77–1.20× | 2 |
| SQL read (1) | 7,874 | 4,441 | 1.70× | 0.80–3.98× | 5 |
| SQL read (16) | 31,939 | 8,105 | 4.89× | 3.51–5.86× | 6 |
| SQL update (1) | 5,708 | 3,733 | 1.76× | 0.67–2.25× | 5 |
| SQL update (16) | 18,634 | 6,294 | 3.03× | 1.60–5.35× | 6 |
| 5 ms wait (1) | 169 | 154 | 1.11× | 1.06–1.15× | 6 |
| 5 ms wait (16) | 2,778 | 2,516 | 1.10× | 1.06–1.16× | 6 |
| 5 ms wait (64) | 5,842 | 10,154 | 0.58× | 0.57–0.70× | 0 |
| Mixed (33) · health | 19,130 | 5,698 | 3.28× | 1.89–5.41× | 6 |
| Mixed (33) · wait | 5,675 | 4,868 | 1.12× | 1.00–1.25× | 6 |
| Paced JSON (16) | 8,005 | 7,994 | — | — | — |
| Heartbeat (1) | 24,333 | 15,685 | 1.72× | 0.45–3.16× | 5 |
| Heartbeat (16) | 117,157 | 74,236 | 2.02× | 1.47–2.83× | 6 |
| Broadcast (1) | 24,582 | 8,698 | 2.68× | 1.77–3.83× | 6 |
| Broadcast (16) | 5,497 | 2,964 | 1.69× | 1.47–2.96× | 6 |
| Broadcast (64) | 1,432 | 1,418 | 1.10× | 0.80–1.35× | 4 |

## Client latency

Milliseconds. Each value is the median of the per-run nearest-rank percentiles. The scheduled row includes client wake-up delay and backlog. Small sample counts make the 99th percentile particularly sensitive to isolated pauses.

| Workload | Blood Eagle p50 | p95 | p99 | Phoenix p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Health (1) | 0.029 | 0.061 | 0.107 | 0.074 | 0.246 | 0.815 |
| Health (16) | 0.079 | 0.211 | 0.516 | 0.451 | 1.168 | 3.422 |
| JSON lookup (1) | 0.050 | 0.112 | 0.285 | 0.098 | 0.140 | 0.203 |
| JSON lookup (4) | 0.075 | 0.302 | 0.727 | 0.135 | 0.251 | 0.561 |
| JSON lookup (16) | 0.219 | 0.511 | 1.125 | 0.519 | 0.901 | 1.475 |
| JSON lookup (64) | 0.772 | 1.450 | 3.537 | 2.264 | 4.767 | 8.307 |
| 400 / 404 (16) | 0.206 | 0.330 | 0.666 | 0.513 | 0.934 | 1.850 |
| HTML list (1) | 0.060 | 0.374 | 1.390 | 0.108 | 0.393 | 1.057 |
| HTML list (16) | 0.240 | 0.403 | 0.821 | 0.610 | 0.984 | 1.553 |
| JSON quote (1) | 0.054 | 0.291 | 1.257 | 0.104 | 0.266 | 0.743 |
| JSON quote (16) | 0.218 | 0.459 | 1.096 | 0.615 | 1.117 | 2.112 |
| 64 KiB echo (1) | 0.172 | 1.085 | 3.250 | 0.155 | 0.499 | 1.252 |
| 64 KiB echo (16) | 0.856 | 1.943 | 4.041 | 0.861 | 2.400 | 5.305 |
| SQL read (1) | 0.086 | 0.275 | 0.629 | 0.138 | 0.693 | 1.553 |
| SQL read (16) | 0.403 | 0.759 | 2.042 | 1.563 | 3.930 | 7.874 |
| SQL update (1) | 0.130 | 0.386 | 0.805 | 0.179 | 0.657 | 1.797 |
| SQL update (16) | 0.819 | 1.224 | 2.634 | 2.115 | 5.759 | 9.803 |
| 5 ms wait (1) | 5.509 | 7.416 | 10.137 | 6.120 | 8.130 | 10.984 |
| 5 ms wait (16) | 5.447 | 7.301 | 10.764 | 6.060 | 7.879 | 10.961 |
| 5 ms wait (64) | 10.341 | 14.290 | 25.052 | 6.032 | 7.605 | 10.471 |
| Mixed (33) · health | 0.028 | 0.148 | 0.428 | 0.112 | 0.514 | 1.239 |
| Mixed (33) · wait | 5.341 | 6.703 | 10.860 | 6.083 | 8.466 | 11.124 |
| Paced JSON (16) | 0.317 | 1.670 | 3.238 | 0.543 | 2.075 | 4.902 |
| Paced JSON (16) · from due time | 1.049 | 5.205 | 16.185 | 1.304 | 10.217 | 27.057 |
| Heartbeat (1) | 0.029 | 0.066 | 0.172 | 0.046 | 0.120 | 0.387 |
| Heartbeat (16) | 0.083 | 0.292 | 1.145 | 0.186 | 0.345 | 0.641 |
| Broadcast (1) | 0.032 | 0.071 | 0.171 | 0.094 | 0.169 | 0.364 |
| Broadcast (16) | 0.161 | 0.258 | 0.604 | 0.246 | 0.763 | 2.148 |
| Broadcast (64) | 0.590 | 1.291 | 3.870 | 0.626 | 1.234 | 3.082 |

## CPU

Server process CPU in microseconds per operation, then average logical CPUs used by each server and load generator. Two CPUs were available to each in the published run. Mixed values include both paths, weighted by completions.

| Workload | Blood Eagle µs | Phoenix µs | Eagle CPUs | Phoenix CPUs | Eagle driver | Phoenix driver |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Health (1) | 17.1 | 103.3 | 0.46 | 1.00 | 0.60 | 0.36 |
| Health (16) | 6.0 | 68.3 | 0.90 | 1.94 | 1.13 | 0.58 |
| JSON lookup (1) | 37.6 | 106.4 | 0.61 | 1.00 | 0.42 | 0.34 |
| JSON lookup (4) | 26.7 | 76.9 | 0.90 | 1.92 | 0.60 | 0.56 |
| JSON lookup (16) | 20.6 | 67.0 | 1.20 | 1.97 | 0.68 | 0.56 |
| JSON lookup (64) | 19.1 | 77.8 | 1.48 | 1.97 | 0.69 | 0.61 |
| 400 / 404 (16) | 18.7 | 68.5 | 1.28 | 1.96 | 0.72 | 0.54 |
| HTML list (1) | 80.6 | 138.1 | 0.63 | 0.92 | 0.39 | 0.33 |
| HTML list (16) | 25.0 | 79.0 | 1.36 | 1.99 | 0.64 | 0.53 |
| JSON quote (1) | 66.3 | 121.3 | 0.59 | 0.95 | 0.40 | 0.32 |
| JSON quote (16) | 18.9 | 83.7 | 1.21 | 1.97 | 0.69 | 0.54 |
| 64 KiB echo (1) | 224.4 | 189.9 | 0.67 | 0.96 | 0.41 | 0.38 |
| 64 KiB echo (16) | 78.4 | 126.0 | 1.22 | 1.91 | 0.70 | 0.83 |
| SQL read (1) | 86.9 | 403.4 | 0.71 | 1.69 | 0.31 | 0.27 |
| SQL read (16) | 49.7 | 212.9 | 1.61 | 1.64 | 0.44 | 0.25 |
| SQL update (1) | 140.3 | 451.9 | 0.78 | 1.62 | 0.31 | 0.24 |
| SQL update (16) | 88.8 | 289.9 | 1.65 | 1.78 | 0.42 | 0.31 |
| 5 ms wait (1) | 456.0 | 1036.1 | 0.08 | 0.16 | 0.03 | 0.03 |
| 5 ms wait (16) | 73.9 | 227.9 | 0.21 | 0.57 | 0.10 | 0.11 |
| 5 ms wait (64) | 68.7 | 106.2 | 0.40 | 1.08 | 0.26 | 0.23 |
| Mixed (33) | 27.4 | 131.1 | 0.67 | 1.38 | 0.61 | 0.37 |
| Paced JSON (16) | 36.0 | 134.9 | 0.29 | 1.07 | 0.25 | 0.35 |
| Heartbeat (1) | 17.8 | 63.8 | 0.45 | 0.98 | 0.66 | 0.45 |
| Heartbeat (16) | 6.7 | 25.0 | 0.81 | 1.87 | 1.29 | 1.01 |
| Broadcast (1) | 18.0 | 107.0 | 0.45 | 0.99 | 0.62 | 0.42 |
| Broadcast (16) | 109.0 | 494.1 | 0.60 | 1.43 | 0.58 | 0.47 |
| Broadcast (64) | 415.9 | 1080.2 | 0.58 | 1.52 | 0.61 | 0.55 |

## Server memory and traffic

Resident set size (RSS) in MiB at the end of timing with connections open. High is the kernel process high-water mark since launch, including warm-up. Linux accounts these counters separately and they can differ slightly. Up and down are mean TCP payload bytes per operation as seen by the client, including HTTP headers or WebSocket framing, excluding setup.

| Workload | Eagle RSS | High | Phoenix RSS | High | Eagle up | Down | Phoenix up | Down |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Health (1) | 8.5 | 8.5 | 156.4 | 158.8 | 47.0 | 124.0 | 47.0 | 206.0 |
| Health (16) | 8.5 | 8.5 | 158.4 | 159.8 | 47.0 | 124.8 | 47.0 | 206.0 |
| JSON lookup (1) | 10.1 | 10.1 | 156.0 | 158.7 | 53.0 | 168.8 | 53.0 | 251.0 |
| JSON lookup (4) | 10.5 | 10.5 | 156.6 | 158.1 | 53.0 | 169.0 | 53.0 | 251.0 |
| JSON lookup (16) | 10.7 | 10.7 | 158.1 | 160.3 | 53.0 | 169.0 | 53.0 | 251.0 |
| JSON lookup (64) | 11.1 | 11.1 | 161.5 | 163.8 | 53.0 | 169.3 | 53.0 | 251.0 |
| 400 / 404 (16) | 9.7 | 9.7 | 158.1 | 159.6 | 53.5 | 156.2 | 53.5 | 238.0 |
| HTML list (1) | 9.7 | 9.7 | 156.4 | 159.1 | 49.0 | 983.2 | 49.0 | 1,051.0 |
| HTML list (16) | 10.5 | 10.5 | 158.5 | 160.2 | 49.0 | 984.0 | 49.0 | 1,051.0 |
| JSON quote (1) | 10.1 | 10.1 | 157.6 | 160.1 | 144.0 | 163.3 | 144.0 | 246.0 |
| JSON quote (16) | 10.8 | 10.8 | 157.0 | 159.3 | 144.0 | 164.0 | 144.0 | 246.0 |
| 64 KiB echo (1) | 10.6 | 10.6 | 156.2 | 158.0 | 65,645.0 | 65,674.9 | 65,645.0 | 65,743.0 |
| 64 KiB echo (16) | 33.3 | 33.3 | 162.3 | 164.6 | 65,645.0 | 65,675.8 | 65,645.0 | 65,743.0 |
| SQL read (1) | 10.7 | 10.7 | 156.8 | 158.5 | 52.0 | 168.2 | 52.0 | 251.0 |
| SQL read (16) | 11.1 | 11.1 | 160.6 | 161.1 | 52.0 | 169.0 | 52.0 | 251.0 |
| SQL update (1) | 10.2 | 10.2 | 157.6 | 159.2 | 77.0 | 144.0 | 77.0 | 227.0 |
| SQL update (16) | 10.3 | 10.3 | 158.8 | 159.8 | 77.0 | 145.6 | 77.0 | 227.1 |
| 5 ms wait (1) | 9.8 | 9.8 | 156.7 | 158.8 | 48.0 | 166.8 | 48.0 | 251.0 |
| 5 ms wait (16) | 10.1 | 10.1 | 157.3 | 159.6 | 48.0 | 168.0 | 48.0 | 251.0 |
| 5 ms wait (64) | 10.5 | 10.5 | 161.1 | 163.8 | 48.0 | 168.0 | 48.0 | 251.0 |
| Mixed (33) | 10.3 | 10.3 | 157.0 | 160.0 | 47.2 | 134.4 | 47.5 | 227.1 |
| Paced JSON (16) | 10.4 | 10.4 | 158.9 | 160.4 | 53.0 | 168.3 | 53.0 | 251.0 |
| Heartbeat (1) | 8.5 | 8.5 | 156.7 | 158.9 | 50.0 | 73.0 | 50.0 | 73.0 |
| Heartbeat (16) | 8.7 | 8.7 | 157.6 | 159.8 | 50.0 | 73.0 | 50.0 | 73.0 |
| Broadcast (1) | 8.6 | 8.6 | 156.8 | 159.2 | 74.0 | 138.0 | 74.0 | 138.0 |
| Broadcast (16) | 8.7 | 8.7 | 158.0 | 159.8 | 74.0 | 1,083.0 | 74.0 | 1,083.0 |
| Broadcast (64) | 9.0 | 9.0 | 160.4 | 161.5 | 74.0 | 4,107.0 | 74.0 | 4,107.0 |

## Start-up and host interference

Time from process launch through a valid HTTP health response and process RSS 100 ms later, across all launches. Steal is CPU time the hypervisor withheld from the server's assigned virtual CPUs during a sample, as a percentage of their total wall-clock budget.

| Server | Launches | Ready ms | RSS MiB | Median steal | Max steal | Throttled runs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Blood Eagle | 168 | 8.85 | 8.44 | 6.8% | 36.0% | 0 |
| Phoenix | 168 | 885.39 | 159.16 | 8.4% | 43.6% | 0 |

## Idle WebSocket room

RSS in MiB at baseline, one second after all joins, and one second after closing the clients. Increase is the median within-run difference. The server delivers a checked broadcast between the joined and closed snapshots. Setup bytes include the upgrade and channel join per socket.

| Server | Sockets | Base | Joined | Increase | Closed | Up B | Down B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Blood Eagle | 512 | 8.45 | 11.96 | 3.52 | 12.02 | 254 | 232 |
| Phoenix | 512 | 159.82 | 173.41 | 13.58 | 175.21 | 254 | 284 |

## Sensitivity to host scheduling

Secondary check only. Keep a pair when both the server and driver CPU sets lost at most 10% of their respective wall-clock budgets to steal time in both runs. Ratios are paired Blood Eagle / Phoenix throughput. A dash means fewer than two pairs qualified. Small samples do not establish statistical significance. The primary tables include every pair.

| Workload | Pairs retained | All pairs | Retained pairs |
| --- | ---: | ---: | ---: |
| Health (1) | 3 / 6 | 2.49× | 2.20× |
| Health (16) | 2 / 6 | 5.30× | 5.30× |
| JSON lookup (1) | 6 / 6 | 1.67× | 1.67× |
| JSON lookup (4) | 2 / 6 | 1.44× | 1.91× |
| JSON lookup (16) | 2 / 6 | 2.05× | 2.33× |
| JSON lookup (64) | 3 / 6 | 2.95× | 2.95× |
| 400 / 404 (16) | 3 / 6 | 2.49× | 2.40× |
| HTML list (1) | 2 / 6 | 1.57× | 1.57× |
| HTML list (16) | 3 / 6 | 2.26× | 2.37× |
| JSON quote (1) | 0 / 6 | 1.37× | — |
| JSON quote (16) | 1 / 6 | 2.46× | — |
| 64 KiB echo (1) | 2 / 6 | 0.83× | 0.98× |
| 64 KiB echo (16) | 0 / 6 | 0.92× | — |
| SQL read (1) | 2 / 6 | 1.70× | 1.61× |
| SQL read (16) | 3 / 6 | 4.89× | 4.85× |
| SQL update (1) | 1 / 6 | 1.76× | — |
| SQL update (16) | 3 / 6 | 3.03× | 2.85× |
| 5 ms wait (1) | 6 / 6 | 1.11× | 1.11× |
| 5 ms wait (16) | 2 / 6 | 1.10× | 1.11× |
| 5 ms wait (64) | 2 / 6 | 0.58× | 0.58× |
| Heartbeat (1) | 2 / 6 | 1.72× | 1.65× |
| Heartbeat (16) | 1 / 6 | 2.02× | — |
| Broadcast (1) | 4 / 6 | 2.68× | 2.68× |
| Broadcast (16) | 3 / 6 | 1.69× | 1.47× |
| Broadcast (64) | 3 / 6 | 1.10× | 1.11× |
