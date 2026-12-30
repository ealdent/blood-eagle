# Reproduce the shared PostgreSQL comparison

[Report](../../results/phoenix-2d9710d/README.md) · [All PostgreSQL tables](../../results/phoenix-2d9710d/postgres/tables.md)

For per-request profiles, lock sampling, a held-row test and regression
checks of per-book worker limits, see the [contention study](contention/README.md).

This variant keeps the [catalog HTTP contract](../README.md#what-the-client-checks)
and replaces the two in-memory stores. Both release builds connect to **one**
disposable PostgreSQL instance for the whole suite. Each uses the same role,
database, schema, SQL, IDs and pool sizes. Only one app runs at a time.

## Run locally

Use a non-root Linux account and the [original toolchains](../README.md#build).
Also install GNU patch, tar, and PostgreSQL server and client binaries with the
`pg_stat_statements` extension. This run used PostgreSQL 17.12. The runner uses
the [test binary locator](../../../tests/library/cluster.py) for `PG_BINDIR`.
It creates its own temporary data directory and random loopback credentials.
Stop other CPU-heavy or disk-heavy work first. From the repository root run

```sh
mkdir -p build
blood pkg fetch
bash bench/compare/postgres/eagle/build.sh
bash bench/compare/postgres/phoenix/build.sh
bash bench/compare/postgres/load/build.sh
export PG_BINDIR="$(pg_config --bindir)"
python3 -B bench/compare/postgres/paired.py \
  --server-cpus 2,4 --db-cpus 0,1 --driver-cpus 3 > build/pg-results.jsonl
python3 -B bench/compare/postgres/results.py build/pg-results.jsonl --check-source > build/pg-tables.md
python3 -B bench/compare/postgres/results.py build/pg-results.jsonl --csv > build/pg-summary.csv
```

Set `PG_BINDIR` directly if `pg_config` belongs to a different installation.
Use `taskset -pc $$` to choose three disjoint sets of available CPUs. The
recorded run used two for each app, two for PostgreSQL and one for the driver.
The supervisor uses a spare CPU if available and otherwise shares the driver
set. It waits on a pipe during each timed batch. The shared host had five
logical CPUs and a four-CPU quota. Check `throttled_us` and steal counters
before interpreting small differences. For a short functional check add
`--smoke` to the runner arguments and use a different output file.

The Blood build copies the workspace sources under `build/`, applies
[the PostgreSQL adapter patch](eagle/postgres.patch) there and produces
`build/pg-eagle`. The existing catalog routes still enqueue typed repository
commands. One consumer per pool slot executes a command using Blood's
`sql.pg.Pooled` driver, then returns the result to the HTTP worker. Both
minimum idle and maximum size equal the requested connection count. Blood
keeps its original 32 HTTP workers and 128 in-flight limit. The Phoenix build
shares the original controller, endpoint and socket code. Its
[store](phoenix/lib/store.ex) dispatches the same two operations through
[Postgrex](phoenix/mix.lock) with the same fixed pool size. There is no ORM.
HTTP worker scheduling, pool scheduling and wire encodings are specific to
each stack. Two Blood runtime threads and two normal Erlang schedulers share
the same app CPU budget in their respective runs.

## One shared database

The [cluster manager](database.py) starts one postmaster, creates the
[books table](schema.sql) once and verifies the instance identifier, process
start time and settings again before shutdown. Both apps use unencrypted
loopback TCP and SCRAM authentication. Each request performs one prepared
statement in its own implicit transaction at READ COMMITTED isolation.

```sql
SELECT id, title FROM books WHERE id = $1
```

```sql
UPDATE books SET version = version + 1 WHERE id = $1 RETURNING version
```

`fsync`, `synchronous_commit` and `full_page_writes` are on. The cluster
uses a 30-minute checkpoint timeout and a 2 GiB maximum WAL size.
Autovacuum is disabled for this table. Before every fresh application
process the runner [truncates and reseeds](reset.sql) the table with the
same 66 rows at version zero, then runs `VACUUM ANALYZE`. Nothing clears
the operating system cache or restarts the database between app samples.
The small table is deliberately warm. The suite does not check which
access plan PostgreSQL chooses or count statement cache hits by session.

In a one-connection preflight, PostgreSQL logs both statements twice from
each app. The [runner](paired.py) verifies exact text and repeated named
execution, then disables statement logging. After each warm-up it checks
the live pool via `pg_stat_activity` and resets statement statistics. After
timing it verifies the same session IDs, one matching SQL call and row
per measured response, and the final version of every modified key.
The server normalizes the literal increment in statement statistics, so
the preflight also checks the original SQL. Startup, setup, warm-up,
statistics queries, aggregate version checks and teardown are outside
the client timing window. Failure stops the run without a retry.

## Work and timing

Each cell runs six times per app. Each round shuffles the 20 cells with a
fixed seed. The apps run back to back per cell and alternate first position.
In this table, counts are **per client per run**. Ratios are reads/updates.

| Clients | Pool | Mix | Warm-up | Timed |
| ---: | --- | --- | ---: | ---: |
| 1 | 1 | Read | 300 | 2,000 |
| 1 | 1 | Update | 150 | 1,000 |
| 16 | 1, 4, 8 | Read | 20 | 240 |
| 16 | 1, 4, 8 | Update | 20 | 80 |
| 16 | 1, 4, 8 | 80/20 hot | 20 | 160 |
| 16 | 1, 4, 8 | 50/50 hot | 20 | 120 |
| 16 | 1, 4, 8 | 50/50 separate | 20 | 240 |
| 64 | 8 | 80/20 hot | 10 | 40 |
| 64 | 8 | 50/50 hot | 10 | 30 |
| 64 | 8 | 50/50 separate | 10 | 60 |

The [client](load/main.go) opens one persistent HTTP/1.1 connection per
client, with one outstanding request each. Every client runs complete cycles
of R, W, RRRRW or RW offset by client index. This fixes the exact count per
operation while allowing simultaneous reads and writes. Actual interleaving
depends on response times. All clients target book 42 except in the separate
case, where client zero owns 1001, client one owns 1002, and so on. The
longer IDs change HTTP sizes slightly. In this matrix the separate case
runs twice as many requests as 50/50 hot. This can change the relative
cost of draining the batch and the history of updated rows. A read returns ID and title. It
does not read the version. Each update returns the new version. The client
checks framing, status, media type, exact read body and update format, then
checks versions in increasing order per client and exactly once per key from
1 to the final count, including warm-up.

Throughput uses elapsed wall time from the simultaneous start signal until
the last client finishes. It includes the final drain. Request latency runs
from send through response validation. There is no open-loop arrival rate.
A slow connection offers less load and fast clients may finish early.
Percentiles are nearest ranks within each run. The analyzer takes medians
over runs and computes ratios within pairs before taking their median.
A ratio above 1 favors Blood Eagle for throughput.

## Longer repeat with equal counts

The [repeat](confirm.py) compares the two 50/50 cases with 64 clients,
pool 8, 20 warm-up and 120 measured requests per client in both cases.
It uses a fresh instance shared between apps for all 24 runs. It checks
the original binaries, settings and source digests and records the hash
of its input. Run it against your own complete primary file before rebuilding.

```sh
python3 -B bench/compare/postgres/confirm.py build/pg-results.jsonl > build/pg-repeat.jsonl
python3 -B bench/compare/postgres/results.py build/pg-repeat.jsonl --check-source > build/pg-repeat.md
python3 -B bench/compare/postgres/results.py build/pg-repeat.jsonl --csv > build/pg-repeat.csv
```

## Measure database traffic separately

The [traffic runner](traffic.py) starts a fresh instance for both apps and
places a loopback TCP relay between the app pool and PostgreSQL. It repeats
the five original 16-client, pool-8 workloads twice, reversing the order.
The relay counts payload lengths in each direction once per hop and keeps
no payload logs. Counters are subtracted across client barriers after warm-up.
The same HTTP, SQL and version checks apply. The extra hop affects timing,
so this pass contributes only bytes. Its CSV divides total bytes by total
checked requests in both rounds. It requires the primary builds and input.

```sh
python3 -B bench/compare/postgres/traffic.py build/pg-results.jsonl > build/pg-traffic.jsonl
python3 -B bench/compare/postgres/results.py build/pg-traffic.jsonl --check-source --csv > build/pg-traffic.csv
```

## Reading the output

For the timed suites the first line of the raw file records the instance, settings, SQL preflight,
matrix, environment, base revision and SHA-256 digests. Each remaining line
is one sample. The [analyzer](results.py) rejects incomplete pairs and
inconsistent counts. `--check-source` compares recorded non-build inputs
against the checkout. CSV group `all` holds the run totals. Groups `read`
and `bump` split that same work by operation and their rates use the full
run duration. Only sum `checked` for `all`. Raw `committed` includes warm-up.
Raw `sql` counters cover the measured phase only.

CPU times are Linux process clocks sampled across the timing barrier. App
CPU covers all server threads, database CPU sums only the connected
PostgreSQL backend processes and driver CPU covers the Go process. RSS and
peak RSS cover the app alone. Client byte counters cover HTTP headers and
bodies, excluding database traffic and lower-layer overhead. PostgreSQL
[statement statistics](https://www.postgresql.org/docs/17/pgstatstatements.html)
provide execution time, buffer hits, blocks read and WAL bytes attributed
to each statement. They do not capture all commit work or measure traffic
on the database socket.
