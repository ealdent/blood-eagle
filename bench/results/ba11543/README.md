# Bounded HTTP dispatch on Blood 0.0.24

With eight clients, four of them making requests that wait 10 ms, the median p95 for an unrelated lookup was **83.30 ms on the synchronous endpoint and 0.244 ms with workers**. If CPU cost dominates and the handler cannot block, inline dispatch remains useful. It removes the queue crossing and makes that handler part of the listener's latency budget.

## Same executable, same clients

The [48 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ba11543/latest.json) cover 2,437,582 checked replies. Each cell is the median of four per-run measurements. CPU is server process CPU time per checked reply. The client is separate. The delay applies only to book 42 for the mixed test. Fast throughput and p95 in that test cover only book 7. The CPU column covers both. A faster client sends more requests, so the two modes see different proportions of fast and delayed work.

| Scenario | Path | Requests/s | p95 ms | Server CPU µs/reply |
| --- | --- | ---: | ---: | ---: |
| Small JSON | Direct Blood | 82,243 | 0.210 | 7.29 |
| Small JSON | Synchronous endpoint | 85,393 | 0.200 | 7.46 |
| Small JSON | Eight workers | 45,610 | 0.338 | 27.64 |
| Small JSON | Inline on pooled listener | 101,628 | 0.183 | 8.09 |
| Mixed, fast lookup | Direct Blood | 71 | 72.539 | 173.41 |
| Mixed, fast lookup | Synchronous endpoint | 61 | 83.303 | 216.22 |
| Mixed, fast lookup | Eight workers | 33,541 | 0.244 | 33.38 |
| Every lookup waits | Direct Blood | 96 | 145.101 | 168.78 |
| Every lookup waits | Synchronous endpoint | 95 | 145.314 | 253.17 |
| Every lookup waits | Eight workers | 746 | 11.259 | 185.19 |
| Health | Synchronous endpoint | 86,197 | 0.205 | 7.04 |
| Health | Inline on pooled listener | 94,575 | 0.199 | 7.80 |

In the mixed test, the median rate for the **delayed** path rose from 95/s to 375/s. Short requests finishing quickly did not starve these four waiting clients. Once all workers are busy, admission control alone cannot ensure a short wait.

## When the delayed work can occupy every worker

The [per-key tests](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ba11543/keys.json) split 32 clients evenly between books 7 and 42. The total was always eight workers and 32 permits. A [per-book limit](../../../pkg/endpoint/keyed/) restricted how many workers could be servicing a single ID simultaneously. Each book could still queue up to the global capacity. These are medians of four runs, with 692,267 timed replies in total.

| Workers per book | Fast lookup requests/s | Fast p95 ms | Delayed lookup requests/s |
| --- | ---: | ---: | ---: |
| No cap | 1,337 | 17.465 | 768 |
| 4 | 44,891 | 0.724 | 371 |
| 6 | 53,496 | 0.606 | 566 |
| 7 | 59,056 | 0.524 | 670 |

The cap trades some of the hot key's service rate for capacity available to other keys. Many independent slow keys can still fill the pool.

For a different workload, [eight callers](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ba11543/reserve.json) requested a delayed JSON book while a ninth requested an unrelated HTML page. Reserving one worker for HTML brought that page's median p95 from 9.049 ms to 0.369 ms. The median delayed JSON rate went from 686/s to 671/s. The eight samples checked 34,578 timed replies. Reserved capacity is unavailable to the other class even when idle.

## An optimization we left out

The optional compact adapter shares the reactor wake handle when it needs to signal the first result in a batch. We tried [keeping a reference in each worker](cache.patch) for the rest of that worker's lifetime and skipping the wake mutex on a poll drain. The Blood [poll and io_uring handles](https://github.com/anomalyco/blood/blob/v0.0.24/pkg/http/server/offload.blood#L265-L314) have different drain semantics. The experiment kept explicit drains for io_uring. The candidate passed all seven native dispatch tests and the listener tests at one and three runtime threads.

The [60 alternating samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ba11543/notify.json) cover 2,058,878 checked replies in six pairs per workload. The rates are medians across six runs. The change columns are medians of **within-pair** percentage changes. The mixed latency is for book 7. Rates and CPU include both books.

| Clients | Scenario | Current / trial requests/s | Rate change | p95 change | CPU change |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | JSON | 8,527 / 9,302 | +2.0% | −2.5% | +1.5% |
| 8 | JSON | 47,654 / 42,535 | −11.2% | +8.6% | +8.7% |
| 8 | Mixed | 38,525 / 36,507 | −9.2% | +14.7% | +3.1% |
| 32 | JSON | 53,543 / 56,373 | +5.3% | +0.5% | −4.8% |
| 32 | Mixed | 2,098 / 2,109 | −0.5% | +3.7% | +10.7% |

All six eight-client JSON pairs had lower throughput and higher p95 and CPU in the trial. At 32 clients four of six JSON pairs improved on throughput. The one-client pairs were noisy. We kept the existing wake path. This trial changed both worker reference reuse and the drain check, so it cannot isolate their individual costs.

## Listener count

[The remaining 24 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ba11543/many.json) shared eight workers and 32 admission slots across the listed listener count. They checked 826,677 replies. On the JSON workload, two compact listeners served 72,154/s versus 55,552/s with the default pool and 50,357/s with one compact listener. Server CPU was 26.62, 24.89 and 26.71 µs/reply respectively. A second listener did little for fast requests when 16 clients submitted delays. In this run fast p95 was 17.11 ms with the default pool, 17.69 ms with one compact listener and 18.24 ms with two. A listener cannot supply a free worker when all eight are occupied.

## Reproduction

The [driver](../../traffic.py) ran on Linux x86-64 in a container limited to four CPUs and 16 GiB on a shared Xeon Platinum 8573C host. Server and client shared that quota. Local builds, browser tests and other benchmarks were paused. Each run used a fresh process, persistent HTTP/1.1 connections, one outstanding request per client, 200 ms warmup, 1,150 ms measurement and time to finish outstanding replies. The client checked status, framing and a body marker. Run order reversed on even rounds. The server used the default runtime thread count. Process CPU counters have 10 ms granularity. These are short loopback results and vary across runs and hosts.

Both executables used the ba11543 catalog with Blood 0.0.24. For compilation the workspace was limited to the catalog, secure channels and their dependencies. Build the control with `blood build catalog.main -o build/control` and build the experiment in a separate checkout after `git apply cache.patch` with `blood build catalog.main -o build/cached`. Use the driver at dd3956f. The recorded Git metadata identifies that driver. Each JSON file contains the corresponding executable checksum.

```sh
set -eu
unset BLOOD_THREADS BLOOD_RT_LOCKDEP
export BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32
traffic() {
    python3 bench/traffic.py --warmup-ms 200 --duration-ms 1150 "$@"
}
traffic --catalog build/control --clients 8 --rounds 4 > build/latest.json
traffic --catalog build/cached --against build/control --clients 1 8 32 \
    --scenarios json isolation --sweep-listeners 1 --rounds 6 > build/notify.json
traffic --catalog build/control --clients 9 --scenarios reservation --rounds 4 > build/reserve.json
traffic --catalog build/control --clients 32 --scenarios isolation \
    --per-book-workers 4 6 7 --rounds 4 > build/keys.json
traffic --catalog build/control --clients 32 --scenarios json isolation \
    --compare-dispatch --sweep-listeners 1 2 --rounds 4 > build/many.json
```

From the repository root, run `python3 bench/raw.py fetch` to restore the archived samples.
Then run `python3 bench/results/ba11543/summarize.py` to recheck run counts, digests, paired order, response counts per path and rate arithmetic for all **6,049,982 timed responses in 156 runs**.
