# Isolating work by resource and measuring task delivery

At 32 clients one delayed book could occupy all eight workers. [Limiting each book](../../../pkg/endpoint/keyed/) to six concurrent requests cut p95 for the fast book from **18.817 ms to 0.487 ms**. The delayed book completed 577 instead of 772 replies/s. This policy is opt-in. Choose the key and cap based on which operations may delay one another.

Measured revision · [executable checksums](sha256.txt) · [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24)

These tests used the same Linux x86-64 host as the [previous run](../1b5012d/). It had a four-CPU quota and 16 GiB memory limit. Optimized binaries used reduced workspaces containing the relevant dependencies. All clients ran on the server machine. I paused other builds and tests on the machine during measurements. The physical host was shared. All reported rates and percentiles are medians of per-run statistics. Each experiment alternated its variant order between rounds.

## A queue per book

The [client](../../traffic.py) ran four rounds at each setting. It warmed up for 200 ms, ran for 1,200 ms, then finished the last request on every connection. The [80 trials](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/824ba98/keyed.json) produced 4,196,162 checked replies. Each run had four runtime threads, eight workers and 32 total permits. Every key could use the full admission budget so a slow job waited for a worker instead of getting a 503. This deliberately differs from the example server's default per-book admission cap.

In the mixed workload half the clients continuously requested book 42, with a 10 ms delay. Half requested book 7 without a delay. Every connection waited for its last reply before sending the next request. A fast connection could complete many more requests than a slow one. The separate path throughput columns show how traffic shifted. CPU cost per reply changes along with the mix of completed work.

| Clients | Policy | Workers per book | Total/s | Fast/s | Fast p95 ms | Delayed/s | Delayed p95 ms | Server µs/reply |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | serve | – | 36,236 | 35,859 | 0.209 | 377 | 11.024 | 32.77 |
| 8 | keyed | 2 | 33,187 | 32,997 | 0.216 | 194 | 21.303 | 31.87 |
| 8 | keyed | 4 | 36,031 | 35,658 | 0.208 | 373 | 10.927 | 33.28 |
| 8 | keyed | 6 | 36,106 | 35,722 | 0.207 | 383 | 10.784 | 33.66 |
| 8 | keyed | 7 | 34,401 | 34,034 | 0.212 | 368 | 10.981 | 33.85 |
| 32 | serve | – | 2,112 | 1,340 | 18.817 | 772 | 21.578 | 81.11 |
| 32 | keyed | 2 | 38,707 | 38,514 | 0.647 | 194 | 85.313 | 29.23 |
| 32 | keyed | 4 | 49,960 | 49,580 | 0.545 | 379 | 45.069 | 26.00 |
| 32 | keyed | 6 | 61,156 | 60,580 | 0.487 | 577 | 31.445 | 19.97 |
| 32 | keyed | 7 | 57,177 | 56,514 | 0.509 | 667 | 29.880 | 18.55 |

With only four delayed clients a cap below four slowed them down without helping the fast path. At 32 clients the seven-worker cap preserved more delayed throughput than six. Two delayed keys could collectively use all workers. A class that needs guaranteed capacity can use a [reservation](../../../pkg/endpoint/README.md#reserve-capacity-for-a-second-workload).

### Cost on ordinary requests

These JSON requests mixed successful, missing and invalid book IDs with no artificial waits. Each key still requires classification and accounting. Here the cap of six used about 5% more server CPU per response at 32 clients, with fewer completions than the shared pool. The differences between individual caps were noisy.

| Clients | Policy | Workers per book | Replies/s | Range | p95 ms | Server µs/reply |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 8 | serve | – | 45,908 | 40,737–52,303 | 0.311 | 27.86 |
| 8 | keyed | 2 | 45,013 | 28,850–53,482 | 0.302 | 29.19 |
| 8 | keyed | 4 | 44,640 | 39,210–45,163 | 0.296 | 30.39 |
| 8 | keyed | 6 | 42,950 | 41,048–44,913 | 0.326 | 29.18 |
| 8 | keyed | 7 | 44,273 | 41,426–47,995 | 0.331 | 28.42 |
| 32 | serve | – | 54,624 | 50,994–56,291 | 1.032 | 25.61 |
| 32 | keyed | 2 | 48,518 | 47,108–53,178 | 1.300 | 27.91 |
| 32 | keyed | 4 | 52,014 | 49,402–53,115 | 0.993 | 26.17 |
| 32 | keyed | 6 | 49,010 | 47,220–53,812 | 1.065 | 27.00 |
| 32 | keyed | 7 | 54,100 | 53,066–58,075 | 0.935 | 26.24 |

## Verify wake handling and listener counts

The [32 additional trials](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/824ba98/listeners.json) produced 2,224,392 checked replies after moving wake signals and handle releases outside tracked mutexes. The [compact adapter](../../../pkg/endpoint/dispatch/) shares one worker budget across all its listeners. Two listeners improved JSON throughput here and in the [earlier run](../1b5012d/). Connections stay on their accepting listener. Host contention and the single client thread limit how well this models other deployments.

| Clients | Pool | Listeners | Replies/s | Range | p95 ms | Server µs/reply |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 8 | serve | 1 | 46,221 | 40,331–46,512 | 0.308 | 27.57 |
| 8 | compact | 1 | 42,052 | 33,867–49,319 | 0.333 | 30.34 |
| 8 | compact | 2 | 58,783 | 53,588–68,023 | 0.276 | 32.78 |
| 8 | compact | 4 | 49,842 | 49,200–51,900 | 0.328 | 40.32 |
| 32 | serve | 1 | 52,056 | 46,676–55,752 | 1.020 | 26.50 |
| 32 | compact | 1 | 56,269 | 52,123–63,639 | 0.932 | 25.30 |
| 32 | compact | 2 | 78,916 | 72,294–88,690 | 0.774 | 27.57 |
| 32 | compact | 4 | 77,160 | 72,682–85,857 | 0.810 | 32.83 |

These are normal release timings. Separately, the listener tests exercised real wake handles under `BLOOD_RT_LOCKDEP=strict` on one and four runtime threads. [Blood's contract](https://github.com/anomalyco/blood/blob/v0.0.24/std/sys/poll.blood#L805-L819) permits retaining a handle while holding the lock. Signal it and release it after unlocking. A late signal can reach a reactor that already collected its reply, so the reactor still drains wake readiness.

## Event delivery and presence

The [publisher driver](../../../tests/cluster/publisher.py) sent 14,400 measured messages across [six alternating rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/824ba98/inboxes.jsonl). Each row represents six fresh listeners, each with 32 warmups followed by 400 authenticated HTTP requests. The client measured time from request start to acceptance and to delivery through WebSocket. It drained and checked extra task inboxes outside these times. The variable text field length excludes the rest of the JSON envelope.

| Text bytes | Task inboxes | HTTP median µs | p95 µs | Socket median µs | p95 µs |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 0 | 141.2 | 337.2 | 152.5 | 358.6 |
| 32 | 1 | 146.8 | 335.0 | 155.8 | 365.6 |
| 32 | 2 | 149.5 | 369.8 | 160.7 | 388.2 |
| 1024 | 0 | 146.3 | 367.6 | 157.1 | 392.0 |
| 1024 | 1 | 152.1 | 351.0 | 163.8 | 364.2 |
| 1024 | 2 | 143.8 | 369.6 | 155.0 | 395.0 |

The [earlier fixed-order measurements](../1b5012d/#pubsub-deliveries-to-application-tasks) showed faster runs as more inboxes were added. Alternating the order gave much closer timings. Two task inboxes added 8.2 µs to the median for the small payload here. The larger payload showed no consistent penalty.

The [timer runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/824ba98/timers.jsonl) verified 1,000 delayed messages across four rounds. The final columns subtract the requested 5 ms delay from total time through the WebSocket response.

| Idle timers | HTTP median µs | p95 µs | Excess median µs | p95 µs |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 303.2 | 902.0 | 364.4 | 1404.1 |
| 128 | 294.9 | 711.1 | 357.9 | 1195.9 |

The [lease client](../../../tests/cluster/lease_bench.py) timed 4,000 renewals and 4,000 metadata updates over [four rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/824ba98/leases.jsonl). A renewal extends the task's lifetime without sending a diff. Each update included checking the observer's change. The idle leases give a comparison point for lookup and deadline costs at this scale.

| Other leases | Renew median µs | p95 µs | Update HTTP median µs | p95 µs | Update socket median µs | p95 µs |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 180.3 | 422.1 | 181.7 | 384.2 | 197.6 | 405.5 |
| 128 | 182.9 | 392.3 | 176.5 | 406.7 | 193.2 | 438.4 |

## Reproduce

```sh
blood build catalog.main -o build/catalog
blood build publisher_chat.main -o build/publisher
export BLOOD_THREADS=4 BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32
python3 bench/traffic.py --catalog build/catalog --clients 8 32 --scenarios isolation json \
  --per-book-workers 2 4 6 7 --rounds 4 --duration-ms 1200 --warmup-ms 200 > build/keyed.json
python3 bench/traffic.py --catalog build/catalog --clients 8 32 --scenarios json \
  --compare-dispatch --sweep-listeners 1 2 4 --rounds 4 --duration-ms 1200 --warmup-ms 200 > build/listeners.json
unset BLOOD_WORKERS BLOOD_MAX_IN_FLIGHT
python3 tests/cluster/publisher.py build/publisher --subscriber-samples 400 --rounds 6 > build/inboxes.jsonl
python3 tests/cluster/publisher.py build/publisher --timer-samples 125 --rounds 4 > build/timers.jsonl
python3 tests/cluster/lease_bench.py build/publisher --samples 500 --rounds 4 > build/leases.jsonl
```
