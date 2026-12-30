# A queued reader leaves while the first lookup keeps running

Before 5aa6a77,
[linked reads](../../../pkg/endpoint/LINKS.md) could skip a disconnected
waiter at dispatch time. An unrelated lookup could still get a 503
until the running job for the same key finished. With the queue watching
for withdrawals, the unrelated lookup finished first in 32 of 32 trials
against the previous implementation. Neither server interrupted the first lookup.

## Recovery time

Each row covers 16 fresh processes. Time runs from closing the queued
reader through receipt and verification of another book on an existing
HTTP/1.1 connection. All times are in milliseconds. The last two columns
count trials where the new lookup completed before the delayed lookup,
and where the abandoned request entered the application.

| Comparison | Close | Configuration | Median | Worst | Finished first | Extra dispatch |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| [Previous release build](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5aa6a77/compare.json) | FIN | Linked before | 261.417 | 307.333 | 0 | 0 |
| | FIN | Linked after | 3.093 | 23.842 | 16 | 0 |
| | Reset | Linked before | 257.164 | 300.832 | 0 | 0 |
| | Reset | Linked after | 8.559 | 38.904 | 16 | 0 |
| [Same executable](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5aa6a77/release.json) | FIN | Ordinary | 253.923 | 403.798 | 0 | 16 |
| | FIN | Linked | 5.367 | 25.234 | 16 | 0 |
| | Reset | Ordinary | 272.359 | 295.611 | 0 | 16 |
| | Reset | Linked | 6.946 | 377.315 | 15 | 0 |

A linked queue needs a wake on disconnect and retains information about
each waiting ticket. Normal writes keep the original admission policy.
Cancellation cannot undo a committed write. See [active readers](../88a8d91/)
and [HTTP/2 stream cancellation](../48dc6de/) for separate costs under
connected traffic. This experiment measures admission after a disconnection.
It cannot predict throughput or guarantee a latency bound. In one
same-executable reset trial the first lookup finished before the
independent one. The host shared a four-CPU quota with builds and other
tests. Scheduling, loopback transport, tracing and retries all contribute
to elapsed time.

## Method

Two workers share two admissions. Book 42 has a running cap of one, a
total cap of two and a 250 ms delay. The [driver](../../withdraw.py)
starts the first lookup, queues another for the same book, checks inline
health and requires a 503 with Retry-After for book 7 before timing.
It closes just the waiting connection, retries book 7 with a 1 ms pause
after each refusal, then checks the full book 42 response. Every timed
trial stayed in the data. All 128 setups observed a full queue on the
first attempt. The two modes alternate order within each comparison.

Lifecycle events record completion order. The first lookup gets ID 1 and
health gets ID 2. With three events, ID 3 identifies the successful book 7
request. With four, the waiter also entered the application. An exploratory
run exposed a fourth event with status 499 when a worker noticed the
disconnect after dispatch. The driver now records that case separately,
requiring ID 3, the cancellation stage and zero response bytes. Neither
reported run observed it. Other errors still fail the run.

## Reproduce

Use Blood 0.0.25 and two runtime threads on Linux. Build the optimized
catalog once in a checkout of 4435db2
and once at 5aa6a77. The measurements used the catalog and its five workspace
dependencies. Both JSON files record the exact executable hashes.

```sh
export BLOOD_THREADS=2
blood build catalog.main --frozen -o build/catalog
# Run these commands in the newer checkout.
python3 bench/withdraw.py --previous ../previous/build/catalog --catalog build/catalog --pairs 16 --delay-ms 250 > build/compare.json
python3 bench/withdraw.py --catalog build/catalog --pairs 16 --delay-ms 250 > build/release.json
python3 bench/withdraw.py --check build/compare.json
python3 bench/withdraw.py --check build/release.json
```
