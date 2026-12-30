# Blood Eagle vs. Phoenix on a catalog and chat app

**The single-row result reversed in six new rounds.** Original Blood Eagle handled more requests in five rounds and had lower p99 in four. In all 18 paired tests at 64 clients with a 50/50 mix on one book, the faster app ran when PostgreSQL lost a smaller share of its CPU time to the hypervisor. The profiles show that both apps spent most of their database capacity waiting on locks.

Limiting each book to four active updates cut Blood Eagle’s read p99 from 53.12 to 4.13 ms. Update p99 rose from 69.90 to 146.62 ms. A separate test that limited reads and updates together lowered overall p99 in five of six 50/50 rounds but worsened it in five of six 80/20 rounds. Both policies stay opt-in. The four-writer limit slowed 16-client SQLite updates by 16% on the longer check. The regression screen used shorter web windows and repeated selected cases at the original duration.

[Investigation](contention/README.md) · [Regression tables](contention/tables.md) · [CSV](contention/summary.csv) · [Build and profile](../../compare/postgres/contention/README.md)

<!-- new-study -->

## Earlier PostgreSQL comparison

**Blood Eagle led on median throughput in 18 of 20 PostgreSQL configurations. Phoenix’s two wins came when 16 clients repeatedly updated the same book.** At both winning pool sizes the apps split the six rounds 3–3. The shared host was busy, so those two throughput results are close calls. Phoenix had lower 99th-percentile latency when 64 clients mixed reads and updates on one row in both early experiments. The later investigation found a strong association with host scheduling and the result reversed.

The 20-configuration sweep and longer repeat cover **804,000 timed requests**. A separate pass measured traffic on both the HTTP and PostgreSQL connections. Both apps ran against the same local PostgreSQL 17.12 server within each experiment, with the same table, role, parameterized statements and connection counts. The earlier SQLite, HTTP and WebSocket results remain below.

[PostgreSQL tables](postgres/tables.md) · [CSV](postgres/summary.csv) · [Raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/postgres/samples.jsonl) · [Longer repeat](postgres/repeat.md) · [Build and run](../../compare/postgres/README.md)

## Shared PostgreSQL at 16 clients

Rates and latencies are medians of six runs per app. The 95th and 99th percentiles (p95 and p99) capture slow requests. A request completes when the client validates the reply. Mixes give percentages of reads and updates. In the hot cases everyone accesses book 42. In the separate case each client has its own book. The last column counts rounds where Phoenix had the higher request rate.

| Workload | Pool | Eagle/s | Phoenix/s | Eagle p95 ms | Phoenix p95 ms | Phoenix leads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Read only | 8 | 13,767 | 11,915 | 2.350 | 2.140 | 1/6 |
| Update only | 1 | 1,074 | 974 | 27.081 | 31.429 | 1/6 |
| Update only | 4 | 1,135 | 1,340 | 27.705 | 24.896 | 3/6 |
| Update only | 8 | 986 | 1,155 | 42.548 | 32.193 | 3/6 |
| 80/20 hot | 8 | 6,233 | 3,037 | 8.142 | 10.953 | 0/6 |
| 50/50 hot | 8 | 2,337 | 1,722 | 16.849 | 24.365 | 2/6 |
| 50/50 separate | 8 | 6,701 | 6,016 | 6.199 | 5.882 | 1/6 |

<!-- pg-explorer -->

### Where Phoenix did well

**Updating one busy row.** With four database connections Phoenix’s median was 1,340 updates/s to Blood Eagle’s 1,135. It also had a lower p99 in four of six rounds, with a median p99 of 36.76 versus 59.05 ms. With eight connections, Phoenix again had the lower p99 in four rounds, 52.42 versus 66.78 ms. Yet the median paired Blood Eagle/Phoenix throughput ratio rounded to 0.99× at both sizes. Individual ratios ranged from 0.41× to 1.93× at pool 4 and 0.38× to 1.60× at pool 8. The difference between two separately calculated medians overstates how repeatable the advantage was.

**64 clients competing for one row.** With eight connections and a 50/50 mix, Phoenix had lower p99 in five of six rounds. Its median p99 was 116.22 ms versus 149.66 ms. Median p95 was essentially tied at 93.22 and 93.28 ms. Rate wins split 3–3. Phoenix won more rounds on p99 here than in any other configuration in the sweep.

The [longer repeat](postgres/repeat.md) gave all 64 clients 120 timed requests each, alternating reads and updates. That quadrupled the original hot-row batch and doubled the separate-row batch. The same binaries ran against a fresh shared PostgreSQL instance with identical settings. The repeat added 92,160 reads and 92,160 updates. Each pair of numbers below gives Blood Eagle first.

| 64 clients, pool 8 | Requests/s | p95 ms | p99 ms | Phoenix rate leads | Phoenix lower p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Same book | 3,098 / 3,230 | 33.05 / 33.99 | 51.97 / 45.33 | 4/6 | 4/6 |
| One book per client | 11,009 / 6,916 | 9.90 / 14.81 | 20.25 / 23.22 | 0/6 | 2/6 |

**Phoenix led on tail latency in the earlier repeat.** On the shared book it cut the median p99 by 13% in the repeat. Its read p99 was 39.04 versus 44.54 ms and its update p99 was 49.78 versus 57.17 ms. Blood Eagle had a slightly lower combined p95. Phoenix also led on rate in two of the three pairs that met the lower-interference cutoff. In this workload, median app CPU time lost to the hypervisor fell from 25.9% to 9.0% for Blood Eagle and from 37.9% to 10.9% for Phoenix. Compare the apps within each experiment, since the host conditions also changed. With six pairs per experiment and a workload selected after seeing early results, the finding applies narrowly to this use case.

**Changing which book each client updates mattered more than switching frameworks.** Giving clients separate keys increased median throughput by 3.55× for Blood Eagle and 2.14× for Phoenix in the repeat. The median of each run’s mean PostgreSQL update time fell from 4,000 to 31 µs and from 3,608 to 34 µs respectively. That measure includes statement execution and lock waits, and excludes the implicit commit. The repeated comparison holds the mix and batch length fixed. Separate IDs have two more digits and produce independent version sequences.

### Which pool size helped?

**More sessions helped reads and independent updates.** The table shows requests per second at 16 clients, Blood Eagle first in each pair. Each pool size had its own six rounds. These observations do not establish a universal optimum.

| Reads/updates | Pool 1, Eagle / Phoenix | Pool 4, Eagle / Phoenix | Pool 8, Eagle / Phoenix |
| --- | ---: | ---: | ---: |
| 100/0 | 9,073 / 3,595 | 11,067 / 7,386 | 13,767 / 11,915 |
| 80/20 hot | 2,022 / 1,973 | 3,530 / 2,955 | 6,233 / 3,037 |
| 50/50 hot | 2,375 / 1,722 | 3,035 / 2,478 | 2,337 / 1,722 |
| 50/50 separate | 1,857 / 1,652 | 4,235 / 2,737 | 6,701 / 6,016 |
| 0/100 | 1,074 / 974 | 1,135 / 1,340 | 986 / 1,155 |

**For frequent updates on one row, try four before eight.** Both apps handled fewer requests at eight in the 50/50 hot mix. Blood Eagle’s update p95 doubled from 10.43 to 20.84 ms. Phoenix’s rose from 13.67 to 29.29 ms. Read p95 barely moved, from 7.27 to 7.07 ms and 10.34 to 10.63 ms respectively. PostgreSQL’s mean execution time per update also rose from 1.51 to 5.25 ms for Blood Eagle and 1.55 to 6.93 ms for Phoenix, taking medians across runs. Concurrent updates to one row must take turns. The rise is consistent with lock waits, though the test did not time locks separately.

**The read-heavy mix favored Blood Eagle.** At pool 8 it led all six rounds at 16 clients, with a median paired rate ratio of 1.73×. At 64 clients it led four of six and the ratio fell to 1.10×. At 16 clients, read p95 was 3.45 versus 6.03 ms and update p95 was 15.75 versus 24.22 ms. Both favored Blood Eagle in all six pairs. Host scheduling was less favorable to Phoenix in this cell. The direction was consistent here, but the size of the gap needs a quieter machine.

### What each request cost

These figures use 16 clients and eight PostgreSQL connections. Each pair lists Blood Eagle first. CPU is microseconds per completed request. Memory is app resident set size at the end of the batch, in MiB. HTTP traffic counts bytes on the client TCP stream, including headers. Request bytes were identical for both apps.

| Workload | App CPU µs | DB session CPU µs | App MiB | Request B | Response B |
| --- | ---: | ---: | ---: | ---: | ---: |
| Read | 111.8 / 166.2 | 59.0 / 52.0 | 8.6 / 160.7 | 52 | 167.8 / 251.0 |
| Update | 400.9 / 825.7 | 621.6 / 536.4 | 7.4 / 160.3 | 77 | 142.9 / 226.5 |
| 80/20 hot | 149.7 / 403.6 | 130.2 / 267.8 | 8.1 / 159.2 | 57 | 162.7 / 246.0 |
| 50/50 hot | 257.2 / 695.8 | 301.6 / 372.8 | 7.7 / 159.2 | 64.5 | 155.2 / 238.6 |
| 50/50 separate | 155.4 / 272.2 | 120.5 / 120.8 | 8.2 / 159.2 | 66.5 | 156.0 / 239.1 |

Blood Eagle used less app CPU per operation in 118 of 120 primary pairs and less resident memory in all 120. PostgreSQL backend CPU varied with the workload, including lower median CPU for Phoenix in all three 16-client update-only configurations. The CPU counters exclude background processes, and memory excludes PostgreSQL. The roughly 83-byte response gap mostly reflects HTTP headers. The [full tables](postgres/tables.md) separate statement write-ahead log bytes from HTTP traffic.

### How much traffic crossed both connections?

A [separate pass](../../compare/postgres/traffic.py) counted PostgreSQL protocol traffic in both directions through a local relay. It repeated all five workloads with 16 clients and eight database connections, reversing app order, for 53,760 additional checked requests. The two passes agreed byte for byte. The relay was absent from every timed test.

| Workload | To PostgreSQL, B | From PostgreSQL, B | HTTP + PostgreSQL, B |
| --- | ---: | ---: | ---: |
| Read | 36.0 / 50.0 | 62.0 / 68.0 | 317.8 / 421.0 |
| Update | 36.0 / 48.0 | 39.5 / 44.0 | 295.4 / 395.5 |
| 80/20 hot | 36.0 / 49.6 | 57.4 / 63.2 | 313.1 / 415.8 |
| 50/50 hot | 36.0 / 49.0 | 50.6 / 56.0 | 306.3 / 408.1 |
| 50/50 separate | 38.0 / 49.0 | 51.1 / 56.0 | 311.6 / 410.6 |

The columns give Blood Eagle / Phoenix bytes per completed request. The total counts both directions on each logical link once. For the 50/50 hot mix, Blood Eagle sent and received about 25% fewer bytes overall. Of the 101.8-byte gap, 83.4 bytes came from HTTP and 18.4 from PostgreSQL. Matching SQL still allows different protocol encodings. These [measurements](postgres/traffic.csv) exclude handshakes, warm-up, TCP/IP headers and retransmissions. The [raw counts](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/postgres/traffic.jsonl) include HTTP totals from the same pass.

### What makes the database tests comparable

- **Same database.** The [schema](../../compare/postgres/schema.sql) has a bigint primary key, title and version. Before every app run the supervisor resets the same table to 66 rows, vacuums and analyzes it. The test uses loopback TCP, read committed isolation, synchronous commit, full-page writes and fsync. Each request executes one statement in its own transaction. A read returns the ID and title. An update increments the version and returns it. The read does not observe the version, so this checks write accounting and response correctness, without testing read-after-write visibility.
- **Same SQL and capacity.** The [runner](../../compare/postgres/paired.py) checked the exact statement text and named reuse in PostgreSQL’s execution log during preflight. Before and after each timed batch it checked that the same 1, 4 or 8 sessions were connected. The [Blood variant](../../compare/postgres/eagle/postgres.patch) uses a repository queue with one consumer per pool slot. The [Phoenix variant](../../compare/postgres/phoenix/lib/store.ex) calls Postgrex 0.23.1 directly. Pool scheduling, drivers, runtimes and HTTP worker limits remain part of the measurement.
- **Equal work.** Each run starts a fresh app process. Persistent HTTP clients issue offset cycles of reads and updates, one outstanding request per connection, with a fixed count per client. The timer includes the final drain. Checks reconcile returned versions, the database’s final state, execution counts and affected rows for every run. The primary sweep completed 398,784 reads and 220,896 updates in 240 runs, excluding 86,040 warm-up requests. All response, SQL count and final version checks passed in the sweep, repeat and traffic pass.
- **Shared host.** One app at a time used logical CPUs 2 and 4, PostgreSQL used 0 and 1, and the Go driver used 3. The supervisor waited during timing. Each app went first three times per configuration. The VM configuration and framework versions match the original test below. The SQLite suite used different CPU assignments, warm-up and timing rules. Comparing rates across the two suites cannot isolate the effect of switching database engines.

**The largest uncertainty is scheduling.** No primary batch hit the CPU quota. The driver used at most 0.36 of its assigned CPU. Yet the hypervisor took a median 14.2% of assigned app CPU time during Blood Eagle runs and 16.4% during Phoenix runs. Only 15 of 120 pairs met the [sensitivity check](postgres/tables.md#sensitivity-to-host-scheduling) of at most 10% lost on each app, database and client CPU set in both runs. None of the pool 4 or 8 pure-update pairs qualified. The primary batches lasted 0.18–4.77 seconds with a median of 0.86 seconds. All figures include the noisy runs. This is a small, warm catalog on local virtual storage. It leaves large datasets, remote database links, long transactions and sustained production capacity open.

## Original comparison

**With 16 clients, Blood Eagle handled about twice as many JSON lookups per second as Phoenix while using 10.7 versus 158.1 MiB of resident memory.** Phoenix won all six rounds of the 64-client wait test against Blood Eagle’s 32-worker pool. Doubling that pool brought their throughput within 1% of each other. Large echoes and 64-person broadcasts were much closer, with the faster app changing across rounds.

The original comparison covers 9,285,860 checked operations in 324 timed runs, plus 12 idle-room tests. Two follow-ups tested worker capacity and memory growth. Both release builds ran on the same shared Linux host, one server at a time. The results cover loopback traffic and in-memory storage. The original runs excluded production network latency, persistent storage and browser interactions.

[Original tables](tables.md) · [CSV](summary.csv) · [Raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/samples.jsonl) · [Build and run](../../compare/README.md)

### At 16 connections

Each cell is the median of six runs. The rate is completed operations per second. For broadcasts, an operation finishes after all 16 deliveries and the sender’s acknowledgement. The 95th percentile (p95) is measured at the client in milliseconds.

| Operation | Blood Eagle/s | Phoenix/s | Eagle p95 | Phoenix p95 | Eagle CPU µs/op | Phoenix CPU µs/op |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Health check | 149,872 | 28,023 | 0.211 | 1.168 | 6.0 | 68.3 |
| JSON lookup | 60,193 | 29,460 | 0.511 | 0.901 | 20.6 | 67.0 |
| Invalid or missing ID | 71,201 | 28,601 | 0.330 | 0.934 | 18.7 | 68.5 |
| Escaped HTML list | 61,658 | 25,167 | 0.403 | 0.984 | 25.0 | 79.0 |
| Parse and validate a quote | 61,250 | 23,556 | 0.459 | 1.117 | 18.9 | 83.7 |
| 64 KiB binary echo | 15,676 | 15,047 | 1.943 | 2.400 | 78.4 | 126.0 |
| In-memory SQLite read | 31,939 | 8,105 | 0.759 | 3.930 | 49.7 | 212.9 |
| In-memory SQLite update | 18,634 | 6,294 | 1.224 | 5.759 | 88.8 | 289.9 |
| Lookup after a 5 ms wait | 2,778 | 2,516 | 7.301 | 7.879 | 73.9 | 227.9 |
| WebSocket heartbeat | 117,157 | 74,236 | 0.292 | 0.345 | 6.7 | 25.0 |
| Room broadcast | 5,497 | 2,964 | 0.258 | 0.763 | 109.0 | 494.1 |

<!-- explorer -->

## Where the difference matters

### Use the application route to estimate capacity

Blood Eagle’s health route runs inline on the listener. The JSON route crosses a worker queue, parses an ID, selects a title and encodes the result. Phoenix sends both through its endpoint, router and controller. At 16 connections the median paired throughput advantage for Blood Eagle was 5.30× on health and 2.05× on JSON. Applying the health multiplier to a catalog API would overstate the gain.

| JSON clients | Blood Eagle/s | Phoenix/s | Eagle p50 / p99 ms | Phoenix p50 / p99 ms | Rounds Eagle led on rate |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 16,129 | 9,562 | 0.050 / 0.285 | 0.098 / 0.203 | 5 of 6 |
| 4 | 33,752 | 25,048 | 0.075 / 0.727 | 0.135 / 0.561 | 4 of 6 |
| 16 | 60,193 | 29,460 | 0.219 / 1.125 | 0.519 / 1.475 | 6 of 6 |
| 64 | 77,972 | 25,454 | 0.772 / 3.537 | 2.264 / 8.307 | 6 of 6 |

Phoenix had the lower p99 for one and four clients. At 64, adding connections above 16 increased Blood Eagle’s rate by about 30% while more than tripling its p99. Phoenix’s median rate fell and its p99 rose to 8.307 ms. For latency-sensitive apps, the highest measured rate is a poor operating target.

**At the same scheduled load**, the driver planned 16 requests every 2 ms, or 8,000/s. Both stacks completed all 10,000 requests in each run. From actual send to validated response, p95 was 1.670 ms for Blood Eagle and 2.075 ms for Phoenix. From the scheduled start it was 5.205 and 10.217 ms. The second clock includes client wake-up delays and backlog. A client that falls behind sends its outstanding requests in order. These burst timings depend on the host scheduler.

### How to read the earlier SQLite results

In the original comparison both in-memory stores held two books, used one serialized connection and ran an uncached parameterized statement per request. Reading book 42 produced the same bytes as the in-code lookup. With 16 clients, adding the SQL read reduced the median rate from 60,193 to 31,939/s on Blood Eagle and from 29,460 to 8,105/s on Phoenix. The update added one to the same row and returned its new version. Every returned version was checked.

These differences include the database engines and the cost of communicating with the connection owner. Blood Eagle uses a pure-Blood SQLite implementation. Phoenix uses native SQLite via Exqlite. There is no disk flush, database network hop or connection pool in these figures.

### A 5 ms wait exposes the worker limit

A 32-worker pool can complete at most 6,400 five-millisecond waits per second if the waits occupy those workers for the full interval. At 64 clients, the primary test approached that ceiling. The median Blood Eagle response took 10.341 ms, consistent with waiting through two batches. Phoenix sustained 10,154/s with a 6.032 ms median.

The [follow-up](workers.md) changed only the Blood Eagle worker count to 64, kept its admission limit at 128, and repeated the three wait cases against the same Phoenix binary. The [36 additional samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/workers.jsonl) cover 173,771 timed responses.

| 64 simultaneous clients | Eagle/s | Phoenix/s | Eagle p95 ms | Phoenix p95 ms | Eagle RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| 32 Eagle workers | 5,842 | 10,154 | 14.290 | 7.605 | 10.5 |
| 64 Eagle workers | 9,312 | 9,324 | 11.576 | 9.143 | 13.2 |

**Capacity matters for blocking handlers.** The larger pool closed most of the throughput gap at the expense of 32 additional operating-system threads and about 2.7 MiB of resident memory in this case. Phoenix kept a lower p99 in the repeat, 14.183 versus 22.654 ms. The repeat ran later on a busier host. The unchanged Phoenix rate also moved, and the paired throughput ratio ranged from 0.85× to 1.16×. Only one of the six 64-client follow-up pairs met the lower-interference cutoff. The result supports sizing the pool to the expected number of concurrent waits. It gives little reason to increase it for every app.

**An unrelated route can stay responsive.** With 32 continuously waiting clients and one continuous health probe, the original Blood Eagle app answered 19,130 health probes/s at 0.148 ms p95. Phoenix answered 5,698/s at 0.514 ms p95. The waiting paths completed 5,675 and 4,868/s. Blood Eagle bypassed the full pool for health. The faster health path changed the request mix, so comparing a blended percentile would be misleading.

## Memory and start-up

Across 168 fresh starts per app, median time to a checked health response was **8.85 ms on Blood Eagle and 885.39 ms on Phoenix**. This includes launching the native binary or Elixir release and polling at 2 ms intervals. Filesystem caches were not cleared. Median process resident set size (RSS) 100 ms later was 8.44 and 159.16 MiB respectively.

| Server | Idle baseline | 512 joined sockets | Median increase | 1 s after close |
| --- | ---: | ---: | ---: | ---: |
| Blood Eagle | 8.45 MiB | 11.96 MiB | 3.52 MiB | 12.02 MiB |
| Phoenix | 159.82 MiB | 173.41 MiB | 13.58 MiB | 175.21 MiB |

These six pairs isolate a joined room. The increase is the median within-process change. Each server delivered a checked message to all 512 sockets between the joined and closed readings. Both retained resident pages after close. RSS alone cannot distinguish live objects from pages held for reuse.

### Large binary responses need a longer memory sample

The two methods of comparing echo speed disagree. Blood Eagle had the higher median at 16 connections, but Phoenix led in four of six pairs. The paired Blood Eagle / Phoenix ratio ranged from 0.77× to 1.20×. With one connection Phoenix led in five pairs. Both stacks accept and return 64 KiB per operation. Blood Eagle explicitly copies the request bytes into a vector, while Phoenix hands the received binary to the response API. The benchmark does not isolate the cost of that copy.

Blood Eagle’s resident memory increased during all six short 16-client echoes. A [separate trace](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d/retention.jsonl) followed 1,306,383 more echoes in four 20-second runs, reversing server order. Values below are MiB of server RSS with the original builds. The last sample was one second after all connections closed.

| Server and run | Warm | ~5 s | ~10 s | ~15 s | 20 s | Closed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Blood Eagle 1 | 28.7 | 40.9 | 42.4 | 43.1 | 43.4 | 43.4 |
| Phoenix 1 | 163.8 | 154.5 | 149.6 | 149.6 | 149.6 | 149.6 |
| Phoenix 2 | 165.3 | 154.2 | 149.0 | 149.0 | 149.0 | 149.0 |
| Blood Eagle 2 | 24.1 | 39.0 | 41.9 | 43.0 | 43.2 | 43.2 |

Both Blood Eagle runs ended near 43 MiB. Growth slowed to under 0.4 MiB in the last five seconds and memory stayed resident after close. Phoenix settled near 149 MiB. For a binary-heavy service the short run understates Blood Eagle’s working footprint. A 20-second trace cannot establish a long-term plateau or diagnose a leak.

## What crossed the socket

The client counted bytes read and written at the TCP stream boundary. HTTP sizes include headers. WebSocket sizes include mask keys and frame headers. Values are per operation on warmed connections, using 16 clients unless noted.

| Operation | Client sends, both | Blood Eagle sends | Phoenix sends |
| --- | ---: | ---: | ---: |
| Health | 47 | 124.8 | 206 |
| JSON book | 53 | 169.0 | 251 |
| HTML list | 49 | 984.0 | 1,051 |
| JSON quote | 144 | 164.0 | 246 |
| Binary echo | 65,645 | 65,675.8 | 65,743 |
| WebSocket heartbeat | 50 | 73 | 73 |
| Broadcast to 16 | 74 | 1,083 | 1,083 |
| Broadcast to 64 | 74 | 4,107 | 4,107 |

**The small HTTP responses differed in headers.** The JSON lookup used about 222 versus 304 bytes round trip, a 27% reduction with Blood Eagle. Plug supplies a [default cache directive](https://hexdocs.pm/plug/1.21.0/Plug.Conn.html) and [request ID](https://hexdocs.pm/plug/1.21.0/Plug.RequestId.html). The [Blood Eagle adapter](../../../pkg/endpoint/adapter.blood) uses a decimal request ID, whose length grows with the count. Content types can also differ in charset parameters. Fractional sizes are averages. The binary response differed by about 67 bytes, or 0.1%.

**WebSocket traffic matched after the join.** Each publication required 74 bytes from the sender, a 75-byte acknowledgement and 63 bytes per delivery. Setup cost 254 bytes upstream per joined socket and 232 bytes downstream from Blood Eagle versus 284 from Phoenix.

| Room size | Eagle publishes/s | Phoenix publishes/s | Eagle deliveries/s | Phoenix deliveries/s | Eagle / Phoenix p99 ms |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 24,582 | 8,698 | 24,582 | 8,698 | 0.171 / 0.364 |
| 16 | 5,497 | 2,964 | 87,945 | 47,432 | 0.604 / 2.148 |
| 64 | 1,432 | 1,418 | 91,629 | 90,744 | 3.870 / 3.082 |

At 64 recipients Blood Eagle led on publication rate in four of six pairs. Its rate ranged from 0.80× to 1.35× Phoenix’s. The small median difference offers little basis for picking a framework. The driver waits for one broadcast at a time and reads recipients sequentially. This measures whole-room completion, including client work. It leaves simultaneous publishers and maximum server fanout capacity open.

## Confidence in the original comparison

The runner alternated which framework went first and recorded CPU time consumed by the driver as well as the server. No timed primary run hit the container’s CPU quota. The driver averaged at most 1.46 of two assigned CPUs in any primary run. A single connection or publisher can still be limited by one client goroutine.

**The shared host was noisy.** Across primary runs the median fractions of assigned server CPU time lost to the hypervisor were 6.8% for Blood Eagle and 8.4% for Phoenix, with a maximum of 43.6%. The [sensitivity check](tables.md#sensitivity-to-host-scheduling) kept pairs where both CPU sets lost at most 10% on both runs. At 16 clients the paired JSON ratio was 2.33× in the two retained pairs versus 2.05× in all six. All three retained HTML pairs still favored Blood Eagle. No 16-client echo pair met that cutoff.

All main figures include the noisy runs. For paired multipliers, first divide the Blood Eagle rate by the Phoenix rate in the same round, then take the median. Dividing the two separately reported medians can give a different answer. Ranges describe observed variation across six pairs. Small or inconsistent gaps, especially p99 on a single sleeping connection with roughly 200 replies per run, need more data.

## Original comparison setup

Both programs serve a catalog, a quote calculator, a binary echo and a chat room. They use their own framework routers and serializers and keep HTTP and WebSocket traffic on one listener. The tests use the same client executable and request fixtures. For the measured operations, status codes, media types and response bodies match. The real HTTP response headers stay intact.

| Layer | Blood Eagle | Phoenix |
| --- | --- | --- |
| Build | [2d9710d](../../compare/README.md#measured-framework), Blood 0.0.25 release, Clang 19.1.7 | [Phoenix 1.8.19, Bandit 1.16.0, Plug 1.21.0, Jason 1.4.5](../../compare/phoenix/mix.lock), Elixir 1.18.3, Erlang/OTP 27.3.4.1, production Mix release |
| Request path | [Shared listener](../../compare/eagle/main.blood), inline health, 32 workers for other routes, 128 in flight | [Endpoint and router](../../compare/phoenix/lib/application.ex), Plug request ID and JSON parsing, [controller actions](../../compare/phoenix/lib/books_controller.ex) |
| Rendering | Blood HTML buffer and strict template | Phoenix.HTML escaping and iodata |
| Storage | [Single owner](../../compare/eagle/database.blood) with [bsqlite](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/bsqlite) | [Single GenServer](../../compare/phoenix/lib/store.ex) with Exqlite 0.44.0 and its bundled SQLite 3.55.0 |
| WebSocket | Blood Eagle Channels | [Phoenix.Channel and PubSub](../../compare/phoenix/lib/socket.ex) |
| Runtime | Two Blood runtime threads plus worker and support threads | Two normal Erlang schedulers plus runtime support threads |

### Test design

- **Host.** Linux 6.18.64 x86-64, AMD EPYC 9V74 virtual machine, five visible logical CPUs, four-CPU quota, 16 GiB memory limit. The server used CPUs 2 and 4. The Go 1.24.4 driver used 0 and 1. The Python 3.12 supervisor used 3. The supervisor stopped each server before launching the next one.
- **Pairing.** Each round shuffled the workload order and ran the two apps back to back. Each app ran first three times per workload. Every sample started a fresh process with a new in-memory store. A successful health request established readiness, followed by 100 ms of settling. The driver established connections and warmed them for 350 ms before the 1.25 s measurement window.
- **Rate and latency.** Each persistent connection normally issued the next request after receiving and validating the previous one. Elapsed time includes the last outstanding reply. Percentiles use nearest ranks within a sample, then medians across the six runs. p95 is the latency at or below which 95% of operations finished. A slow response reduces the new load on that connection, which is why a separate scheduled test matters.
- **Correctness.** The driver rejects bad framing, status, media type, content, message references, acknowledgements or deliveries. SQL writes must return every version from 1 through the last update exactly once, including warm-up. Expected validation errors count as successful checks. A failed run stops the suite without a retry.
- **Resource costs.** CPU includes user and kernel time across the main server process's threads. Resident set size (RSS) measures physical pages mapped into that process. It includes shared pages and excludes kernel socket buffers and other processes. TCP payload counts include application framing and exclude lower-layer headers and retransmissions. Setup is separate from the steady-state byte counts.

### Scope and uncertainty

The original suite used short, local, unencrypted HTTP/1.1 and WebSocket tests. It excludes browser execution, LiveView or Pulse updates, TLS, proxies, compression, remote databases, disk durability and prolonged operation. The delayed route exercises timers and queuing. The SQLite routes exercise real in-memory statements against one hot row. The separate PostgreSQL suite enables durable commits on local virtual storage. Neither test estimates production database latency.

The results apply to this pair of applications and the stated configuration. They cannot isolate the framework from its language, scheduler, transport, database engine or application choices. Blood Eagle remains [pre-alpha](../../../README.md). The measurements do not establish reliability or deployment readiness.

See the [workload contracts and reproduction commands](../../compare/README.md), [paired runner](../../compare/run.py), [client](../../compare/load/main.go) and [summary checks](../../compare/summarize.py). The first line of each sample file records the base Git revision, source and executable digests, CPU assignments and timing settings.
