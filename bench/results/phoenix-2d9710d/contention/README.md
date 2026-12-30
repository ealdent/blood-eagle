# Why the single-row result reversed

**The fresh run did not reproduce a Phoenix advantage.** With 64 clients alternating reads and updates on book 42, original Blood Eagle led throughput in five of six rounds and had lower p99 latency in four. The scheduling data and profiles point to PostgreSQL row contention on a noisy host. They do not establish an inherent advantage for either framework.

**Limiting concurrent updates protects reads at a cost to writes.** With a limit of four per book, Blood Eagle’s median read p99 fell from 53.12 to 4.13 ms, but its update p99 rose from 69.90 to 146.62 ms. Sharing four slots between reads and updates instead lowered overall p99 in five of six 50/50 pairs but worsened it in five of six 80/20 pairs at 64 clients. Both policies are opt-in in the comparison app. Framework defaults are unchanged. SQLite updates lost 16% of paired throughput at 16 clients on the longer check. The wider regression check covers the complete workload matrix with shorter web windows than the original benchmark.

[All tables](tables.md) · [CSV](summary.csv) · [Scheduling by round](scheduling.csv) · [Reproduce](../../../compare/postgres/contention/README.md) · [Original report](../README.md)

## What changed between runs?

For each round, compare the two unchanged apps on the same PostgreSQL instance and pool of eight. The 99th percentile (p99) is the time at or below which 99% of requests completed in a batch. Times below are medians of six batch percentiles. Rate and latency wins count paired rounds using unrounded values.

| Experiment | Timed requests per client | Eagle p99 ms | Phoenix p99 ms | Phoenix lower p99 | Phoenix higher rate | Less database CPU steal during Phoenix |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Original sweep](../postgres/tables.md) | 30 | 149.66 | 116.22 | 5/6 | 3/6 | 3/6 |
| [Earlier repeat](../postgres/repeat.md) | 120 | 51.97 | 45.33 | 4/6 | 4/6 | 4/6 |
| [Fresh comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/focus.jsonl) | 120 | 63.46 | 75.73 | 2/6 | 1/6 | 1/6 |

**The app running with less database CPU steal won throughput in all 18 pairs and p99 in 15.** The virtual machine records CPU steal when the hypervisor withholds time from its virtual CPUs. Here the fraction is averaged across the two CPUs assigned to PostgreSQL over each measurement window. The relationship held in the six fresh pairs after it was first noticed in the earlier twelve. The [pair data](scheduling.csv) also show that lower driver CPU steal aligned with higher throughput in 17 pairs. The entire host was affected.

![Comparison of CPU steal differences with paired throughput ratios](scheduling.svg)

Two examples show why a general ranking is risky. In round four of the earlier repeat, PostgreSQL lost 13.8% of its assigned time with Eagle and 10.8% with Phoenix. Mean execution time for the update was 5.37 and 3.83 ms, and p99 was 146.57 and 41.52 ms. In round four of the fresh run, the database lost 12.9% with Eagle and 23.8% with Phoenix. Mean update time was 4.53 and 6.61 ms, and p99 was 63.03 and 141.78 ms.

This is an association. The experiment measured CPU steal without controlling it. Different batch durations, co-varying load, storage latency, driver scheduling and each stack’s own work can all affect the result. The counters are coarse and cover a slightly wider interval than the client timer. There are no per-request traces of the earlier experiments. A precise causal share for the scheduler or framework cannot be recovered from these data.

## What the profiles show

The primary key lookup is simple. The update adds one and returns the new version in a single SQL statement. Updates to one row must wait for a conflicting transaction to finish. That includes time for the holder to commit. A normal read can still return the committed title under PostgreSQL’s [row-lock rules](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS). The app needs a free database connection before the read can begin.

[Blood Eagle’s original catalog](../../../compare/postgres/eagle/postgres.patch) dispatches a request to one of 32 HTTP workers. The worker submits a command to a queue, one of eight repository tasks takes it, then that task checks out a PostgreSQL connection and returns the result to the worker. [Phoenix](../../../compare/postgres/phoenix/lib/store.ex) requests a Postgrex connection from the controller process. It has a single visible checkout queue here. The profile cannot attribute the historical win to that difference.

These are instrumented 64-client runs, each with 50% reads and 50% updates. Each cell is a median of three per-run means in milliseconds. The PostgreSQL execution column lies inside service time. The worker column includes time held at admission. A dash indicates no corresponding probe.

| Build | Operation | Before repository | Queue or checkout | DB service | PostgreSQL execution |
| --- | --- | ---: | ---: | ---: | ---: |
| Original Eagle | Read | 11.080 | 8.482 | 0.253 | 0.030 |
| Phoenix | Read | — | 23.834 | 0.381 | 0.029 |
| Four writers per book | Read | 0.037 | 0.044 | 0.249 | 0.021 |
| Original Eagle | Update | 11.075 | 8.429 | 5.406 | 4.383 |
| Phoenix | Update | — | 23.767 | 6.305 | 4.973 |
| Four writers per book | Update | 35.490 | 0.030 | 2.288 | 1.451 |

**Reads spent most of their time waiting for capacity.** Both baseline apps executed reads in about 30 µs inside PostgreSQL. Eagle’s read waited first for an HTTP worker and then for a repository task. Phoenix’s read waited at checkout. The capped variant moved most update waiting to the listener and left room for the read. Its update executed more quickly inside PostgreSQL, even as the request waited longer at admission.

To see where requests accumulated, multiply the mean time in each stage by its operation count and divide by elapsed time within that run. The resulting time-average counts show **7.57 concurrent updates inside Eagle’s database service and 7.25 in Phoenix’s**, out of eight possible connections. Eagle had about 15.5 updates waiting before repository submission and 11.8 waiting for a repository task. Under the cap, 3.76 updates were in service, 58.3 were waiting before repository submission and only 0.05 were waiting for a repository task. These estimates are medians of three run averages. They describe requests within the timing boundaries, including scheduling delays.

[Blood probes](../../../compare/postgres/contention/eagle/README.md) time worker dispatch, repository queue, owner callback and reply handoff. [Phoenix probes](../../../compare/postgres/contention/phoenix/instrument.patch) time the controller to query return and use DBConnection’s checkout, execution and decoding events. Checkout can include preparation. Eagle’s service includes pool checkout. Both exclude final JSON serialization and network delivery. Probe boundaries and logging costs differ. The user-facing results below come from separate uninstrumented binaries.

### Evidence from PostgreSQL

Across the 27 [diagnostic batches](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/profile.jsonl), a separate admin session collected 13,121 snapshots of the eight app sessions. The sampler requested a 4 ms interval, started asynchronously and could miss the beginning of a batch. Each percentage is a median over three runs, counting all observed app sessions including idle ones.

| Mixed workload | Eagle lock waits | Phoenix lock waits | Four writers lock waits |
| --- | ---: | ---: | ---: |
| Same book | 69.3% | 67.2% | 28.9% |
| One book per client | 0.0% | 0.0% | 0.0% |

Every sampled heavyweight lock wait in the shared-book mix was on a transaction ID or tuple. The separate-book control held the client count, pool, query shapes and mix fixed. Both original apps dropped from several milliseconds of PostgreSQL update execution to under 50 µs. Independent keys removed the conflict, leaving database work and commit costs. Session percentages measure occupancy. They cannot give the duration of an individual lock wait.

### Blocking one row on purpose

A [functional test](../../../compare/postgres/contention/blocked.py) held a lock on book 42 in a separate transaction and issued 16 updates to it. Once the sessions were blocked, two more clients requested a normal read of 42 and an update to book 1001. Both were legal while the lock was held. The [result](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/blocked.json) repeated in reverse order.

| Build | Sessions waiting on the lock chain | Read 42 finished within 1 s | Update 1001 finished within 1 s |
| --- | ---: | --- | --- |
| Original Eagle | 8/8 | No | No |
| Phoenix | 8/8 | No | No |
| Four writers per book | 4/8 | Yes | Yes |

This isolates the capacity problem. Both original apps could spend every database session waiting for the same book, even though the other update touched an unrelated row. With the limit enabled, both probes succeeded **before** the lock was released. All 16 queued updates then returned exactly the versions 1 through 16. The test asserts these outcomes and the final database state. It does not estimate production latency.

## How the write limit performed without probes

The [new catalog option](../../../compare/postgres/contention/admission.blood) uses Blood Eagle’s existing [keyed worker lane](../../../../pkg/endpoint/keyed/README.md). The listener parses the numeric book ID on the update route. It permits four calls on that book to enter the shared workers, holds excess calls in arrival order and promotes the next when it collects a worker reply. Reads bypass this extra limit. Other books have separate allowances. All arms keep eight PostgreSQL sessions. Both Eagle builds have 32 workers and at most 128 outstanding admissions.

A [four-round pilot](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/pilot.jsonl) compared the original build with one, two and four concurrent updates per book. Four gave the highest median request rate among the caps on both test workloads and the lowest capped update-only p99. The pilot is separate from the six-round comparison below. The original, Phoenix and capped apps each ran first, second and third twice, one app at a time. The three-way comparison checked 322,560 requests.

| Workload | Build | Requests/s | Read p99 ms | Update p99 ms | All p99 ms | App CPU µs/request | App RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 clients, same book | Eagle | 3,326 | 53.12 | 69.90 | 63.46 | 168 | 8.2 |
| | Phoenix | 2,594 | 67.44 | 80.96 | 75.73 | 480 | 158.8 |
| | Four writers | 2,359 | 4.13 | 146.62 | 116.49 | 298 | 9.1 |
| 64 clients, separate books | Eagle | 8,040 | 24.37 | 25.72 | 24.98 | 136 | 8.6 |
| | Phoenix | 7,085 | 24.56 | 30.81 | 27.98 | 249 | 163.0 |
| | Four writers | 8,169 | 18.56 | 20.92 | 19.93 | 141 | 8.7 |
| 16 clients, updates only | Eagle | 1,534 | — | 39.02 | 39.02 | 262 | 7.4 |
| | Phoenix | 1,261 | — | 42.75 | 42.75 | 807 | 159.6 |
| | Four writers | 1,959 | — | 28.69 | 28.69 | 255 | 8.2 |

On the shared book, read p99 improved in six of six pairs against original Eagle. Update p99 worsened in four, and median update latency rose from 18.95 to 42.87 ms. Every client waits for a reply before starting its next operation. When reads finish almost immediately, clients return to the update queue sooner. More of the outstanding work can accumulate there.

The capped variant led mixed throughput in three pairs. The median paired rate ratio was 0.96× with a range of 0.45–1.56×. Its database CPUs also lost more time to the host in the slower rounds. Treat the size of the rate difference cautiously. On updates alone the variant lowered p99 in four pairs and led throughput in three. The median paired throughput improvement was just 3%. Compute these ratios inside each round before taking the median. Dividing the separately reported rates would give a different result.

## What happened elsewhere

The regression screen compares the original Blood Eagle catalog directly to the four-writer variant. Each pair of numbers lists original first. The two win columns count rounds favoring the variant. The paired rate divides its throughput by original throughput within each round before taking the median. Below 1 means the variant handled fewer requests per second.

### PostgreSQL

[All 20 configurations](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/matrix.jsonl) ran in four alternating pairs each. The same requests, warm-ups, session counts, schema and durability settings as the original sweep produced 413,120 timed responses. The variant had higher median paired throughput in 13 configurations. It won every pair in four and lost every pair in two. Two examples illustrate why the pool size matters. A limit of four leaves no spare connection when the pool has four sessions, but can free four when it has eight.

| Case | Requests/s | Paired rate | Rate wins | p99 ms | Lower p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16 · pool 4 · 80/20 hot | 7,612 / 5,877 | 0.83× | 0 / 4 | 6.99 / 16.80 | 0 / 4 |
| 16 · pool 8 · separate | 8,582 / 7,925 | 0.89× | 0 / 4 | 6.49 / 10.41 | 0 / 4 |
| 64 · pool 8 · 80/20 hot | 6,019 / 5,346 | 1.02× | 2 / 4 | 34.44 / 80.08 | 0 / 4 |
| 16 · pool 8 · 50/50 hot | 3,524 / 3,804 | 1.20× | 4 / 4 | 20.51 / 17.71 | 3 / 4 |
| 16 · pool 8 · update | 1,889 / 1,893 | 1.12× | 3 / 4 | 25.05 / 20.42 | 3 / 4 |

The first two rows lost both throughput and p99 in all four pairs. In the separate-key case, only one request at a time could target any given book. The four-writer limit therefore never needed to hold an update, though the extra admission bookkeeping still ran. Causation is less clear because host scheduling also varied. At 64 clients in the read-heavy mix, total p99 worsened in every pair despite slightly higher paired throughput. The longer comparison below repeats all three cases.

### HTTP, SQLite and WebSockets

The [web pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/web.jsonl) checked 5,660,253 timed operations with both SQLite builds, plus eight idle-room tests of 512 joined sockets. All 28 configurations ran four times per build. The screen used a 200 ms warm-up and 750 ms timed window to cover the whole matrix. No timed configuration lost throughput in all four pairs. Quoting one rate for the entire suite would hide the differences between workloads.

| Case | Requests/s | Paired rate | Rate wins | p99 ms | Lower p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Health, 16 | 164,212 / 164,214 | 0.96× | 1 / 4 | 0.36 / 0.40 | 2 / 4 |
| JSON, 16 | 72,511 / 67,864 | 0.92× | 1 / 4 | 0.66 / 0.74 | 2 / 4 |
| HTML, 16 | 66,147 / 56,674 | 0.94× | 2 / 4 | 0.67 / 0.79 | 2 / 4 |
| Echo, 16 | 16,710 / 18,015 | 1.06× | 3 / 4 | 3.92 / 2.48 | 3 / 4 |
| Wait, 64 | 6,074 / 6,122 | 1.01× | 3 / 4 | 15.08 / 13.00 | 4 / 4 |
| Heartbeat, 16 | 142,984 / 127,629 | 0.99× | 2 / 4 | 0.66 / 0.96 | 2 / 4 |
| Broadcast, 64 | 1,612 / 1,707 | 1.06× | 4 / 4 | 1.40 / 1.60 | 2 / 4 |

Across the 27 timed web configurations, the median of the within-configuration CPU cost ratios was 1.02×. The median paired increase in app resident memory was 0.15 MiB. Across the 20 PostgreSQL configurations the corresponding figures were 1.08× and 0.18 MiB. These are descriptive summaries with equal weight per configuration. The same HTTP and WebSocket fixtures and validation rules ran in both builds.

### Longer checks on possible regressions

The [longer web pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/webcheck.jsonl) repeated all four cases where the short screen showed a median paired rate below 0.90×. It added the 16-client JSON route and a paced JSON control. The warm-up and measurement returned to 350 ms and 1.25 s, with six alternating pairs. The last two columns list original Eagle followed by four writers. The paced case fixes the offered rate, so its latency matters more than its throughput.

| Case | Short rate ratio | Longer rate ratio | Longer wins | Longer p99 ms | Longer CPU µs/op |
| --- | ---: | ---: | ---: | ---: | ---: |
| SQLite read, 1 | 0.88× | 1.30× | 5/6 | 0.569 / 0.244 | 72.0 / 61.5 |
| SQLite update, 1 | 0.85× | 0.92× | 2/6 | 0.487 / 0.548 | 98.9 / 114.1 |
| SQLite update, 16 | 0.76× | 0.84× | 1/6 | 2.632 / 2.679 | 78.4 / 86.4 |
| Quote, 1 | 0.89× | 1.18× | 4/6 | 0.308 / 0.190 | 41.0 / 37.1 |
| JSON, 16 | 0.92× | 1.00× | 3/6 | 0.483 / 0.434 | 19.2 / 18.1 |
| Paced JSON, 16 | 1.00× | 1.00× | 3/6 | 2.298 / 1.896 | 26.4 / 23.9 |

**The SQLite update slowdown repeated.** With 16 clients the variant lost throughput in five of six longer pairs. Its median paired rate was 16% lower and its median app CPU cost rose from 78.4 to 86.4 µs per request. The SQLite build already serializes operations through one database owner. Limiting writes upstream adds work without freeing a second database connection. Leave this policy off for that configuration.

The single-client read and quote losses reversed. The 16-client JSON rate split evenly. Paced runs completed all 10,000 requests per batch. From scheduled time through completion, median p99 was 3.16 ms with the original and 2.99 ms with the cap. The results provide little support for a consistent general HTTP slowdown.

## Should both operations share a limit?

The write-only cap protects a read by allowing it past queued writes. For a more even wait, I tested a second policy that queues reads and updates to the same book together, admitting four at a time. This [follow-up](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/contention/bookwide.jsonl) compares both options to the original on the same fresh database for six rounds. It includes 783,360 requests. The results below list **original / four writers / four total**. The first number in each row label is the client count and the second is the pool size. Ratios are reads/updates. Separate always means 50/50 on independent books.

| Clients · pool · mix | Requests/s | Read p99 ms | Update p99 ms | Total p99 ms |
| --- | ---: | ---: | ---: | ---: |
| 64 · 8 · 50/50 hot | 3,525 / 3,853 / 4,086 | 61.43 / 3.21 / 57.92 | 77.76 / 108.24 / 60.72 | 67.96 / 69.99 / 59.29 |
| 64 · 8 · 80/20 hot | 9,378 / 10,296 / 6,226 | 14.47 / 3.09 / 39.18 | 30.81 / 49.39 / 45.82 | 19.50 / 42.00 / 39.89 |
| 64 · 8 · separate | 12,566 / 11,730 / 11,842 | 13.13 / 13.49 / 13.06 | 15.42 / 15.84 / 14.31 | 14.19 / 14.79 / 13.62 |
| 16 · 8 · read | 16,799 / 17,492 / 14,577 | 3.96 / 3.44 / 3.46 | — | 3.96 / 3.44 / 3.46 |
| 16 · 4 · 80/20 hot | 9,227 / 8,103 / 8,531 | 5.84 / 4.57 / 5.45 | 10.15 / 14.44 / 8.10 | 7.07 / 10.69 / 6.24 |
| 16 · 8 · separate | 11,881 / 9,750 / 11,497 | 3.57 / 4.16 / 4.05 | 6.54 / 7.36 / 6.53 | 5.58 / 6.24 / 5.73 |

- **50/50 on one book.** The combined limit reduced overall, read and update p99 in five of six pairs relative to original Eagle. The overall median p99 went from 67.96 to 59.29 ms. Throughput split three rounds each and ratios ranged from 0.76× to 1.41×. The database CPUs lost a median 6.7% of their time with the combined limit versus 8.7% with the original.
- **Read-heavy traffic.** Sharing four slots also constrained reads that PostgreSQL could have executed concurrently. At 64 clients the combined limit had worse p99 in five of six pairs. Its median paired rate was 0.65× the original. The read-only control lost throughput in five of six pairs. The write-only cap kept reads fast in the 80/20 mix but had worse combined p99 in five pairs.
- **Repeated regressions.** In the 16-client, pool-4 read-heavy case, the write-only cap again lost throughput and p99 in five of six pairs, with a 0.84× paired rate. The separate-book case at 16 clients and pool 8 again showed a 0.89× paired rate for that policy, but wins on p99 were split. The application’s extra work to classify and track keys can matter even when no key reaches the limit. The experiment does not isolate that cost from host variation.

## Recommendation

Keep ordinary admission as the general default. For a read-latency objective on a heavily updated book, test the [write-only policy](../../../compare/postgres/contention/admission.blood) with a limit below pool size. Check the write latency budget and the other endpoints on that listener. A mixed workload with similar priorities for reads and updates can benefit from the [combined policy](../../../compare/postgres/contention/bookwide.sh). Retest if the read fraction increases. Both limits apply per listener. PostgreSQL still coordinates concurrent writes from multiple processes or hosts.

The full results include all rounds, source and executable hashes, session checks, latency splits and CPU-steal counters. The test used the same local release toolchains, a warm 66-row table and synchronous commits. Every completed batch passed its client checks and the PostgreSQL runs also passed SQL count and version checks. The experiments did not isolate production storage latency, remote networking, larger working sets or long-running stability. The follow-ups targeted cases selected from the screen. The win counts describe these samples and do not establish statistical significance.
