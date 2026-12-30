# When a slow book lookup shares a listener

The [catalog](../../../examples/catalog/) can run every lookup
synchronously or dispatch selected routes through a bounded pool.
Both runs use Blood 0.0.25 and include the four-skip queue limit
and constant default 503 headers at `fd08ab96`.

## Successful requests, some of them slow

Four persistent connections request book 42 with a 10 ms delay.
Four others request book 7 without a delay. Each connection issues its
next request when the previous response finishes. The slow and fast
groups start with the same number of clients, so the faster group can
complete many more requests. Read latency by path to see the effect on
each group.

| Handler | Book 7 p95 (ms) | Book 42 p95 (ms) | Both paths (responses/s) |
|---|---:|---:|---:|
| reference | 85.4716 | 73.1262 | 150.9 |
| serial | 94.1876 | 85.3114 | 149.5 |
| serve | 2.6431 | 31.7085 | 6,530.7 |

All five fast-path p95 results with workers lay between 2.39 and
2.96 ms. The best serial result was 68.2 ms. When all eight clients
asked for the delayed book, throughput rose from 89 to 677 responses
per second. On the cheap JSON mix, workers reduced throughput from
13,731 to 7,245. Selecting inline JSON kept the pool available for
other routes and reached 11,029. Keep blocking work off the listener.
Choose inline execution only when the work has a short, predictable
bound.

`reference` is a small synchronous HTTP handler. `serial` runs the
framework pipeline synchronously. `serve` runs book lookups on up to
eight workers, admitting up to 32 outstanding requests. `inline` moves
the JSON routes back to the listener with the same pool attached.
Health always runs inline.

| Traffic | Clients | Handler | Responses/s | p95 (ms) | CPU µs/reply |
|---|---:|---|---:|---:|---:|
| json | 1 | reference | 13,201.6 | 0.0656 | 26.64 |
| json | 1 | serial | 12,127.1 | 0.0714 | 26.51 |
| json | 1 | serve | 5,314.3 | 0.6098 | 95.80 |
| json | 1 | inline | 9,757.2 | 0.1061 | 39.99 |
| slow | 1 | reference | 83.6 | 19.5028 | 357.14 |
| slow | 1 | serial | 83.4 | 20.4811 | 609.76 |
| slow | 1 | serve | 87.1 | 13.9006 | 600.00 |
| health | 1 | serial | 13,260.7 | 0.0615 | 24.68 |
| health | 1 | serve | 9,127.0 | 0.1141 | 39.63 |
| json | 8 | reference | 14,263.5 | 2.2284 | 21.67 |
| json | 8 | serial | 13,730.7 | 2.3016 | 23.71 |
| json | 8 | serve | 7,244.8 | 3.3236 | 67.70 |
| json | 8 | inline | 11,029.4 | 2.6264 | 33.75 |
| slow | 8 | reference | 86.2 | 148.8017 | 277.78 |
| slow | 8 | serial | 89.4 | 156.1192 | 574.71 |
| slow | 8 | serve | 676.7 | 15.2620 | 227.88 |
| health | 8 | serial | 11,979.6 | 2.4393 | 20.81 |
| health | 8 | serve | 10,246.1 | 2.7483 | 29.10 |

The [traffic driver](../../traffic.py) verified 732,302 measured
responses across [105 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fd08ab9/traffic.json). Each cell is the median
of five runs. Each run used a fresh process, a 150 ms warmup and
1,100 ms of requests followed by the last outstanding replies.
Modes ran in reverse order on alternate rounds. The JSON mix rotates
between success, a missing record and an invalid ID. Slow traffic
always reads book 42. Server CPU comes from 10 ms process ticks, so
the per-response estimate for slow traffic has coarse resolution.
The listener tests also passed with one and three listeners.

## Repeat with less CPU contention

The [second run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fd08ab9/lighter.json) used the same executable, client count,
order, timing, CPU affinity, runtime threads and configuration. We left
two additional logical CPUs clear of compiler work. The [host counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fd08ab9/cpu.json) reported
quota throttling in 18 of 1,403 accounting periods in the second run.
The first run did not record those counters. The test still shared CPU
time between the client and the server.

The table compares eight clients. For isolation, responses/s combines
both paths and p95 refers to book 7 alone. Other rows use all measured
responses. Each cell again shows the median of five runs.

| Traffic | Handler | First responses/s | First p95 (ms) | Repeat responses/s | Repeat p95 (ms) |
|---|---|---:|---:|---:|---:|
| json | reference | 14,263.5 | 2.2284 | 22,381.6 | 1.6457 |
| json | serial | 13,730.7 | 2.3016 | 20,007.9 | 1.8979 |
| json | serve | 7,244.8 | 3.3236 | 11,456.2 | 2.4620 |
| json | inline | 11,029.4 | 2.6264 | 16,439.1 | 2.2213 |
| isolation | reference | 150.9 | 85.4716 | 152.6 | 90.3750 |
| isolation | serial | 149.5 | 94.1876 | 146.0 | 92.4603 |
| isolation | serve | 6,530.7 | 2.6431 | 8,933.9 | 1.8748 |
| slow | reference | 86.2 | 148.8017 | 94.6 | 145.3982 |
| slow | serial | 89.4 | 156.1192 | 94.3 | 146.3844 |
| slow | serve | 676.7 | 15.2620 | 713.9 | 13.4905 |
| health | serial | 11,979.6 | 2.4393 | 18,576.4 | 1.9672 |
| health | serve | 10,246.1 | 2.7483 | 16,536.5 | 2.1805 |

The second 105 samples checked 1,064,372 replies, bringing both runs
to 1,796,674. Serial book 7 p95 ranged from 83.84 to 131.05 ms on the
repeat. Workers kept that range between 1.79 and 3.50 ms. The delayed
book itself saw a median p95 of 72.97 ms serially and 13.50 ms with
workers. All-slow throughput improved by a factor of 7.6. Both runs
favor inline dispatch over worker delivery for short JSON responses.
Absolute throughput changed substantially with host load. Compare
handlers within each run before choosing an execution policy.

## A burst that outlives its deadline

One request for book 42 sleeps for 600 ms. The next 128 requests for
the same book wait behind it and pass their 300 ms start deadline. Two
workers serve the application with a ceiling of one per book. Book 7 can
use the other worker. One probe asks for it immediately after the burst,
the second as soon as the client sees the first slow reply. Some of the
503 responses can be ready when that second probe goes out.

The server checks the age of a waiting request before promoting it.
It may finish up to four expired requests per collection, with at most
256 KiB of receive buffers to clear, before sending work to the pool. The worker always checks the
deadline again. The default 503 reuses a constant pair of response
headers. See the [batch limit comparison](../679fc71/) and
[isolated header and logging measurements](../f7c9da8/).

Each row uses 24 pairs, reversing process order between pairs. Times are
milliseconds. Arrows compare separate medians. Δ is the median change
within each pair. “Faster” counts pairs where the candidate took less
time. Drain spans the first slow reply to the last waiting reply, using
socket readability. CPU covers each server process, including startup.
`linked` also signals workers on disconnect.

| Starting build | Listener | Drain | Δ | Faster | Second probe | Δ | Faster | First probe Δ | Faster | Server CPU |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| worker | serve | 19.029 → 8.090 | -11.738 | 22/24 | 1.171 → 0.747 | -0.252 | 14/24 | +0.523 | 11/24 | 44.939 → 34.290 |
| worker | linked | 18.178 → 9.420 | -8.089 | 18/24 | 1.164 → 0.834 | -0.251 | 13/24 | +0.935 | 11/24 | 50.141 → 33.189 |
| four | serve | 7.574 → 10.497 | +2.495 | 10/24 | 1.349 → 2.868 | -0.051 | 12/24 | +0.089 | 11/24 | 40.384 → 40.755 |
| four | linked | 8.898 → 8.694 | -0.313 | 12/24 | 0.831 → 1.315 | +0.078 | 11/24 | -0.331 | 13/24 | 31.717 → 33.310 |

The [worker comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fd08ab9/worker.json) brings the last stale reply forward
in 40 of 48 pairs. The first probe took longer in the median pair on both
listeners. Even while the slow handler slept, every first probe finished
in under 90 ms, including both builds.

The [second comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fd08ab9/four.json) starts with four skips already enabled.
It shows no consistent latency advantage for the new headers. Ordinary
drain was slower in 14 of 24 pairs. One linked follow-up on the candidate
took 97 ms. A static default still avoids one allocation and 64 bytes per
expired job, or 128 allocations and 8 KiB for this burst. Keep that
saving separate from the scheduling benefit. This comparison includes
other source changes between the two builds, including optional logging
and route preview. Neither feature was enabled by the catalog.

Every trial checks the four dispatch IDs and their order, retry and
cache headers on each 503, absence of a dispatch ID on those replies,
and a final health request. The [driver](../../queued_expiry.py) starts
fresh servers and records the number of sockets still unread at the
second probe. It never assumes that the server waited for the client.

## Reproduce

We ran the default build profile on Linux x86-64 (Xeon Platinum 8573C)
with Blood 0.0.25. Client and server shared one logical CPU. Compilers
on other CPUs shared the host's four-CPU quota and could preempt the
benchmark. Compare policies within each run. These are local contention
measurements, with no independent client machine or network hop.

| Build | Source | Executable SHA-256 |
|---|---|---|
| worker | `675524fa` | `a7c871221d0f34b544d27acf202a159a6dae8f96758d6be80fcc1eecf9a9b7ad` |
| four | `56b52485` with the cap set to four as in `2cf2ebd7` | `34ae67f9a0dc4300a88bf81d24cb0f69fe2d29e8965b29b4c8e2c670bf3bbdae` |
| candidate | `fd08ab96` | `86fe12b6a8aff5ed4c2788da662219b04b2950eff38fd76569e79883b4059f5d` |

The two starting executables are the same ones used in the
[earlier batch size comparison](../679fc71/). In the four-skip checkout,
set `MAX_SKIPPED` in [promotion.blood](../../../pkg/endpoint/keyed/promotion.blood)
to four and retain the original 503 implementation. Build one catalog
per checkout and run both drivers from the candidate checkout. Replace
`WORKER` and `FOUR` with paths to the starting executables.

```sh
blood build catalog.main --frozen --all-errors -o build/catalog
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 2 python3 bench/queued_expiry.py WORKER build/catalog --rounds 24 --delay 600 > worker.json
taskset -c 2 python3 bench/queued_expiry.py FOUR build/catalog --rounds 24 --delay 600 > four.json
BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32 taskset -c 2 \
  python3 bench/traffic.py --clients 1 8 --rounds 5 --duration-ms 1100 \
  --scenarios json isolation slow health > traffic.json
```
