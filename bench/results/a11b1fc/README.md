# Per-book queues inside reserved workers

When three requests targeted one locked book, an edit to another book finished before lock release in **60 of 60** trials with a per-book cap and **0 of 60** with the same two writers alone. This traded one stale response for an immediate refusal. Independent update rates varied in both directions. Use the cap when protecting unrelated writes from a popular book matters more than admitting every attempt.

This measures Common Shelf at a11b1fc, with Blood 0.0.24, Linux, PostgreSQL 17.12 and a four CPU quota on a Xeon Platinum 8573C. The two server processes, database and Python clients shared the machine. Other Blood builds and browser tests paused during the run. Each server had two database writers, two independent readers and four Blood runtime threads. Of the eight HTTP workers, two were reserved for writes with eight admissions including queued work. Only the per-book limit varied.

With `BLOOD_LIBRARY_PER_BOOK=0` the reserved pool runs an edit whenever a worker becomes available. At `2` the listener parses the book ID for a single-record edit, admits one active edit and allows one more for that book to wait. A third gets a 503 with Retry-After. Reads use separate capacity even for the book being edited. [Worker scheduling](../../../pkg/endpoint/keyed/#combine-a-reservation-with-a-key) is per listener. Multiple books, batches, another application instance and long database operations can still occupy every writer.

## Three attempts on one locked record

The [driver](../../../tests/library/contended.py) takes a row lock, starts a conditional update, waits for PostgreSQL to report a lock wait and sends two more edits with the same ETag. It confirms that both database writers are waiting when the cap is disabled. With the cap enabled it waits for one HTTP refusal and verifies that only one database writer is waiting. It checks a GET on the contested book, then times a PATCH to a different book. The lock stays held for about 120 ms after the timer starts. The driver checks every response and reads back both values and versions.

The servers each had one warmup. Order alternated across 20 paired trials per run. These are pooled observations from [run one](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a11b1fc/held-1.json), [two](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a11b1fc/held-2.json) and [three](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a11b1fc/held-3.json) with nearest-rank p95. The read is on the locked book and precedes the timed write to the independent book.

| Per-book cap | Independent edits before release | Median hold ms | PATCH median / p95 / max ms | GET median / p95 / max ms |
| --- | ---: | ---: | ---: | ---: |
| Off | 0 / 60 | 120.303 | 125.532 / 139.818 / 216.795 | 1.546 / 4.793 / 9.267 |
| 2 | 60 / 60 | 120.322 | 1.951 / 3.058 / 5.163 | 1.645 / 2.606 / 4.848 |

The first edit succeeded in both cases. With the cap off, both duplicates eventually got 412 for a stale version. With the cap on, one waited and got 412 and the other got 503 before starting. That frees up capacity but can require the client to come back. No retries are included. A [single blocked request](../1968e21/) did not need this extra limit when there was a second writer.

## Independent edits

The [independent load driver](../../../tests/library/write_load.py) gives each client its own book and a persistent HTTP connection. Each client warms up with ten updates, waits at a barrier and times 200 more, checking each reply, ETag and final stored version. Per-request times include client JSON work. Each pair reverses the server order and the client counts run in both directions. These are medians of six per-run rates and within-run percentiles from [21,600 timed updates](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a11b1fc/independent.json).

| Clients | Per-book cap | Updates/s | Median / p95 / p99 µs |
| ---: | --- | ---: | ---: |
| 1 | Off | 681 | 1,274 / 2,588 / 3,912 |
| 1 | 2 | 706 | 1,290 / 2,066 / 3,266 |
| 2 | Off | 1,132 | 1,663 / 2,589 / 3,818 |
| 2 | 2 | 1,089 | 1,624 / 2,724 / 4,775 |
| 6 | Off | 1,312 | 4,074 / 7,553 / 13,974 |
| 6 | 2 | 1,357 | 4,092 / 7,097 / 10,631 |

These short runs leave the steady-state cost unresolved. For six clients the median of the six paired rate changes was −0.9%, with a range of −22.9% to +9.7%. That statistic pairs each run with its counterpart before computing a median. The table takes a median for each server independently. Repeating the experiment on representative storage with longer samples is necessary before using these figures for capacity planning.

## Longer runs without contention

We repeated the same alternating schedule and executable with 1,000 timed edits per client after warmup. The [108,000 additional updates](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a11b1fc/longer.json) ran in a separate quiet window. Every response and stored version passed the same checks. These medians describe the second experiment alone.

| Clients | Per-book cap | Updates/s | Median / p95 / p99 µs |
| ---: | --- | ---: | ---: |
| 1 | Off | 637 | 1,301 / 2,879 / 6,548 |
| 1 | 2 | 633 | 1,263 / 3,119 / 5,233 |
| 2 | Off | 901 | 1,808 / 4,567 / 6,911 |
| 2 | 2 | 1,031 | 1,677 / 3,387 / 5,574 |
| 6 | Off | 1,228 | 4,209 / 8,969 / 14,640 |
| 6 | 2 | 1,317 | 4,120 / 7,465 / 10,829 |

Median paired rate changes were +0.6%, +5.7% and +8.7% respectively. Even at six clients they ranged from −6.2% to +23.3%, and the direction of the median changed between runs at two and six clients. These results support using a per-book limit for isolation under contention. They leave the steady-state throughput effect uncertain.

## Reproduce

Use an unprivileged account with PostgreSQL binaries on PATH or `PG_BINDIR` pointing at the server tools. The drivers create fresh disposable loopback clusters. They never accept an existing database URL. Run the commands from the repository root at the measured revision. The saved release came from a workspace limited to the application and supporting packages.

```sh
mkdir -p build
blood pkg fetch --frozen
blood build library.main -o build/library
export BLOOD_THREADS=4
for trial in 1 2 3; do
  python3 tests/library/contended.py build/library --rounds 20 --hold-ms 120 > "build/held-$trial.json"
done
python3 tests/library/write_load.py build/library --rounds 6 --count 200 --compare-per-book 2 > build/independent.json
python3 tests/library/write_load.py build/library --rounds 6 --count 1000 --compare-per-book 2 > build/longer.json
BLOOD_RT_LOCKDEP=strict python3 tests/library/postgres.py build/library
```

From the repository root, run `python3 bench/raw.py fetch` to restore the archived samples.
Then run `python3 bench/results/a11b1fc/summarize.py` for the recorded results. It verifies the common executable hash, paired order, response counts, rates and outcomes. The [integration tests](../../../tests/library/postgres.py) also check padded IDs, browser form overrides, simultaneous overload, recovery and shutdown with an edit still waiting.
