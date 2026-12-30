# Measuring project generation

[Generated list sizes](PAGE_SIZES.md) compares the first page and a complete walk in JSON, HTML and Pulse. A [second experiment](PAGE_SIZES.md#read-only-the-columns-shown-in-the-browser) keeps the page size fixed and omits unused columns from browser queries. The [parent label comparison](PAGE_SIZES.md#load-only-the-parent-label) varies which columns are read from the related records.

The [0.0.24 rerun](../results/d8eee11/README.md#allocations-outside-the-wire) records the validation heap cost through 4,096 entries.

Run from the workspace root with the version pinned in [workspace.blood](../../workspace.blood).

```sh
blood test bench/generator --engine native
blood bench bench/generator --samples 15 --min-ms 500 --warmup-ms 50 --json
```

One operation validates, reads or extends a project. The fixture is
constructed before timing. The benchmarks run without a filesystem,
package resolver, compiler invocation or server startup. Refer to the
[generator](../../pkg/generator/README.md) for the plan format.

| Case | Input | Work per operation |
| --- | --- | --- |
| `validate_64` | 16 resources | Validate 64 feature entries in memory |
| `validate_1024` | 256 resources | Validate 1,024 entries in memory |
| `validate_4096` | 1,024 resources | Validate 4,096 entries, the ledger limit |
| `read_1024` | 256 resources | Decode the pretty-printed manifest and validate its entries |
| `first_resource` | Empty typed workspace | Plan one schema, context, JSON API and HTML UI |
| `add_resource_128` | 32 resources | Add the same resource and plan updates to existing wiring |
| `add_uuid_resource_128` | 32 resources | Plan the same edit in a UUIDv7 project |

Each existing resource has a unique field and an enum. All but the
first refer to the preceding table. The fixture retains generation order
so an invalid parent cannot be satisfied by a declaration that comes
later. The test verifies that the largest fixture passes validation,
a further addition fails and a normal extension produces source edits.

For comparisons, use the same compiler version, hardware, workload and
benchmark file on both revisions. A shorter benchmark does not imply
less time compiling the application it generates.

## Indexed validation

We compared 0c1c431
with the same generator after three changes. Validation looks up earlier
declarations by their original position. Registry generation reuses the
set of models that need an account. Identifier checks search sorted
constant arrays instead of building vectors of reserved words on every
check.

At the 4,096-entry limit, median validation time fell from 87–136 ms to
6.8–8.2 ms in these runs. The amount allocated per validation fell by
94%. No field or identifier check was removed. The index only exposes
declarations already visited. Tests still reject missing parents,
forward references and inconsistent scopes.

| Case | Before medians, ms | After medians, ms | Before KiB allocated | After KiB allocated |
| --- | ---: | ---: | ---: | ---: |
| `validate_64` | 0.566, 0.455 | 0.185, 0.212 | 906.9 | 64.8 |
| `validate_1024` | 17.101, 14.456 | 5.234, 2.425 | 14,640.7 | 930.5 |
| `validate_4096` | 135.687, 87.172 | 6.767, 8.151 | 58,578.9 | 3,666.9 |
| `read_1024` | 28.527, 22.914 | 4.329, 12.832 | 15,057.6 | 1,347.3 |
| `first_resource` | 0.982, 0.889 | 0.399, 1.166 | 1,690.6 | 1,651.7 |
| `add_resource_128` | 4.754, 5.807 | 2.104, 5.579 | 6,413.9 | 2,813.3 |

These are four runs on a shared Linux host with a quota of four CPUs.
Other builds continued while sampling. The number of bytes allocated
per operation matched across both repetitions of each version. The
spread in timings leaves the cost of generating a first resource
inconclusive. Planning an extension still renders the old and new
registry and manifest so a caller can compare them before writing.

To reproduce, use this benchmark package and register `bench/generator`
in both workspaces. Keep `pkg/naming` at the same revision. We used
Blood 0.0.23 in a workspace containing these three packages, ran the
command above in the following order and kept the full output for
each pass.

1. [Before, first pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/before-1.json)
2. [After, first pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/after-1.json)
3. [After, second pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/after-2.json)
4. [Before, second pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/before-2.json)

## UUIDv7 project planning

In a [Blood 0.0.24 run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/uuid-24.json), extending a 32-resource
typed project allocated 3,259.0 KiB for integer IDs and 3,590.3 KiB
for UUIDv7 IDs. The UUIDv7 plan allocated 10.2% more bytes and made
42 more allocations (3,596 vs 3,554). Both plans write the same number
of files. The UUIDv7 version includes typed ID conversion, generation
and validation code. Validating 4,096 existing entries took 3,666.9 KiB.

We ran `blood bench bench/generator --samples 15 --min-ms 100 --warmup-ms 25 --json`
on shared Linux while other builds were active. Individual sample times
varied too much to conclude that one plan runs faster. These allocations
occur during generation. Measuring query and request costs requires
running the generated app.

## Reading while PostgreSQL waits on a lock

Build the development CLI, then run the following from a checkout with
PostgreSQL binaries available. Use a dedicated compiler cache for the
application build if needed. The driver generates a fresh split project
with UUIDv7 keys. It uses a disposable PostgreSQL cluster on loopback.

```sh
blood build eagle.main --dev -o build/eagle
PG_BINDIR="$(pg_config --bindir)" python3 bench/generator/owners.py build/eagle \
  --rounds 4 --samples 10 --hold-ms 100 >owners.json
```

Use `--rev COMMIT` to select an earlier compatible published framework
revision. The JSON records the selected revision and binary hashes.

The same binary starts with one and two database workers in alternating
order across rounds. Each startup gets an uncounted warmup. A local test
trigger holds an insert on a PostgreSQL advisory lock. The driver waits
for the database to report a waiting backend before issuing a GET of an
unrelated existing row and a concurrent GET of `/health`. After another
database session has waited for the requested duration, the driver
releases the lock. Every checked response uses a separate HTTP connection.
Cluster startup and application startup happen outside timing.

`read_before_release` counts completed reads before the driver initiated
unlock. A count below the total can reflect contention in the application,
database, client or scheduler. Interpret it with each sample's client
start offset, actual held time, health latency and both cohort sizes.
The held time includes the cost of dispatching both clients and invoking
the timer session. The driver checks response bodies, the backend count,
shutdown, and the final row count. Any failed assertion aborts the run.
Percentiles use the nearest rank, so p99 is the maximum on short runs.
This experiment isolates head-of-line blocking for an independent row.
It does not measure sustained throughput or the benefit under contention
on the same row.

### Held-write run on Blood 0.0.24

The [raw observations](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/owners-24.json) used a development build
against 701a981,
PostgreSQL 17.12 and a shared Linux machine with a four-CPU quota.
The application used four HTTP workers, 16 in-flight slots and four
Blood runtime threads. The driver requested a 100 ms hold. Each row
summarizes 40 measured writes and their concurrent reads over four rounds.

| Database workers | Median actual hold | Reads before release | Median read | p95 read | p95 health |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 137.2 ms | 0/40 | 149.8 ms | 217.3 ms | 6.2 ms |
| 2 | 146.4 ms | 40/40 | 8.8 ms | 39.6 ms | 7.7 ms |

All 80 measured health checks completed before release. The second
database worker and connection gave the unrelated read somewhere to
run. Compare completion relative to the lock first. Both observed hold
times and absolute request timings vary with shared-machine scheduling.
Each extra database worker can consume another connection, and all
workers can still wait on conflicting locks.

## Generating several resources in one command

The [Blood 0.0.24 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/batch-24.json) compare 17 invocations
of the development CLI (one project and 16 resource commands) with a single
`eagle batch` invocation using the same arguments. Each resource adds a unique
code and an enum. Resources after the first reference their predecessor.
The project uses separate data and web packages, typed OpenAPI and UUIDv7 IDs.

```sh
blood build eagle.main --dev -o build/eagle-batch
python3 bench/generator/batch.py build/eagle-batch --resources 16 --rounds 8
```

On a shared Linux x86-64 host the median elapsed time fell from 277.0 ms
for separate commands to 64.3 ms for one batch. Every pair produced
235 identical files (934,952 bytes). A batch preserves declaration order
but starts the CLI once and renders the final shared registry and package
declarations together. That saving is specific to generation. No compiler
or dependency resolution ran inside the measurement.

The driver discards a warmup pair and alternates order across eight pairs
in fresh temporary directories. It includes process startup, parsing,
validation, preflight and writing. Input preparation, byte comparison
and removal of outputs happen outside the timer.

## Reading during a held SQLite write

Run `python3 bench/generator/wal.py build/eagle` on Linux or macOS.
Pass `--rev COMMIT` to pin framework dependencies. The driver builds a
new SQLite application using `eagle gen.json`. It starts the same binary
with one and two database workers in alternating order over four rounds.
Each server gets one warmup and ten measured trials. The HTTP listener
always has four workers and sixteen in-flight slots. Immediately before
each trial, the two clients time the same reads against the idle server.
The report records them as `read_idle` and `health_idle`.

An independent SQLite client starts `BEGIN IMMEDIATE` in write-ahead
logging (WAL) mode. A generated HTTP insert reaches the application’s
300 ms command deadline. The driver checks for HTTP 504 and
`X-Command-Outcome: unconfirmed`, confirming that the owner claimed the
command. The driver then requests an existing book and `/health` over
two fresh loopback connections, holds the lock for 100 ms and rolls back
the **blocking client’s transaction**. Both reads must return the expected
data. The original insert must commit once after release.

The raw observations include each request’s start offset relative to
the lock hold, elapsed time, and whether the response completed before
release. The 100 ms hold starts after the client sees the write timeout.
It excludes the preceding command wait, which is recorded separately.
Each percentile uses nearest rank. This experiment exercises reads of
already committed rows. SQLite still admits a single writer at a time.

### SQLite observations with Blood 0.0.24

Each row covers 40 measured trials of the same development binary on
a shared Linux host. Other work continued during the run. Latency is
client wall time in milliseconds. The last two columns count replies
that arrived before the external client started to release its lock.

| Database workers | Idle read p50 | Blocked writer, read p50 | Read p95 | Health p50 | Read before release | Health before release |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 9.236 | 111.899 | 176.719 | 1.892 | 0/40 | 40/40 |
| 2 | 8.531 | 5.768 | 30.985 | 1.356 | 40/40 | 40/40 |

The application used four HTTP workers in both cases. A second database
worker can open its own read connection while the first waits to write.
An extra connection and worker also increase per-process memory use.
The test checks that every timed-out insert eventually committed once.
A client receiving an unconfirmed write outcome should check its result
before retrying.

[Raw observations and environment](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/wal-24.json) include the
pinned framework revision, binary hashes, client SQLite version,
percentiles, and each command's time to return an unconfirmed outcome.

### SQLite observations with Blood 0.0.25

The same generated application ran twice, first with concurrent builds
and then with the other project workloads paused. Both runs used the
same executable, database layout and four-round schedule. The numbers
below are milliseconds. Each row summarizes 40 measured trials.

| Host | DB workers | Idle read p50 | Blocked writer, read p50 | Read p95 | Health p50 | Read before release | Health before release |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Shared | 1 | 4.700 | 112.279 | 214.510 | 1.408 | 0/40 | 39/40 |
| Shared | 2 | 8.833 | 6.856 | 84.923 | 1.567 | 39/40 | 39/40 |
| Quiet | 1 | 1.518 | 107.850 | 115.129 | 0.739 | 0/40 | 40/40 |
| Quiet | 2 | 2.707 | 1.706 | 5.213 | 0.846 | 40/40 | 40/40 |

With the other workloads paused, both configurations served
`/health` before the lock release in every measured trial.
With two database workers, 40 of 40 book reads also completed
before release. One worker queued every read behind the writer.

An earlier shared-host run stopped on an unexpected HTTP status.
That assertion did not capture the status code, so the cause is unknown.
The driver now reports the path, status, command outcome, elapsed
time, worker count and trial on a failed read. It still fails the run.
The [shared](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/wal-25-shared.json) and [quiet](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/wal-25.json)
samples include the binary hashes, client timing offsets and framework
revision. The compiler, framework revision and host load changed from
the 0.0.24 experiment, so these timings cannot isolate a compiler effect.

## Validating partial actions

The [fixture](selection.blood) validates in-memory projects with a schema,
context, JSON presentation and HTML presentation per resource. The first
and third cases enable JSON reads and HTML writes. The third mounts both
presentations on the same path and checks their methods for overlap.
The middle case uses every default action under a custom API prefix.

An earlier validator joined a saved list into a comma-separated argument
and parsed the result. The revised validator checks the saved names in
order against the five supported actions. Route validation stores one
set of method bits per literal resource path. Collection and member
operations have distinct bits. An HTML form and the operation accepting
it belong to the same selection. Tests exercise every legal pairing of
HTML and JSON selections on one path.

Two runs of each implementation used Blood 0.0.25 on a shared Linux host.
The order was before, after, after, before. Time includes the validation
of every field in the project. Fixture creation was outside the timed
loop. The time columns give median milliseconds per complete validation
in each run. Allocation columns give bytes divided by 1,024. The host
also ran other builds during this comparison.

| Case | Before medians, ms | After medians, ms | Before KiB allocated | After KiB allocated | Allocation reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| `actions_1024` | 8.440, 3.765 | 5.873, 3.948 | 1,205.8 | 949.8 | 21.2% |
| `actions_routes_1024` | 3.877, 3.365 | 4.089, 2.513 | 1,319.1 | 1,004.7 | 23.8% |
| `actions_shared_4096` | 19.704, 20.223 | 7.664, 13.041 | 6,055.0 | 4,026.5 | 33.5% |

The largest case covers 4,096 ledger entries. Both runs used 18,677
allocations, down from 27,913. Both time medians were lower for this
case. The two smaller cases used less memory in every run, with mixed
timings. The 837 valid HTML and JSON pairs exercise collision detection
on a shared path outside the timed loop.

The raw [before 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/actions-before-1.json),
[after 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/actions-after-1.json),
[after 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/actions-after-2.json) and
[before 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/actions-before-2.json) reports include all samples,
allocation counts and checksums. The earlier implementations of
`pkg/generator/actions.blood` and `pkg/generator/mounts.blood` match
a273fd0.
To repeat, use the same fixture with each implementation on Blood 0.0.25.

```sh
blood bench bench/generator -k actions --samples 15 --min-ms 500 --warmup-ms 50 --json
```

## Pulse resource editors over HTTP

[editors.py](editors.py) starts the same generated program as the
[editor integration test](../../tests/generator/pulse_forms.py). It
seeds 51 books, then requests the first page of 50 repeatedly. Each
sample opens the ordinary index and a fresh Pulse stream, refreshes,
opens an editor, refreshes again, submits invalid fields, saves the
edited record, then retries the write with an old stream revision.
The script checks the keys in each patch. An independent JSON read
confirms that each save increments the row version only once.

These are response body bytes and loopback milliseconds from
[30 samples after three warmups](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-editors-25.json)
on Blood 0.0.25. The original report names the mount case `live_mount`.
The current driver uses `pulse_mount` for the same operation. Every request
opens a fresh HTTP/1.1 connection.
The development build ran with four HTTP workers, two Blood threads,
one database owner and a private SQLite file. Timing includes client
and connection overhead. Body sizes exclude HTTP headers. The script
does not request the optional browser client or load external assets.
It includes neither TLS nor compression.

| Request | Body bytes | Median ms | p95 ms |
| --- | ---: | ---: | ---: |
| Ordinary index | 4060 | 9.8328 | 102.8686 |
| Pulse page | 12612–12613 | 10.2599 | 46.9369 |
| Refresh | 96 | 14.5297 | 45.6174 |
| Open editor | 1611–1613 | 8.3486 | 26.5192 |
| Refresh while editing | 96 | 7.6489 | 68.9530 |
| Validation error | 1738–1740 | 8.7729 | 46.2547 |
| Save change | 453–454 | 12.6183 | 37.8744 |
| Stale retry | 10948–10949 | 4.8095 | 31.0444 |

An unchanged refresh sends no markup. Opening the editor and showing
validation errors each send one region. A successful update sends the
editor and one changed row. A stale retry gets HTTP 409 plus all 52
regions so the browser can recover the editor, 50 records and pagination
link. Normal refreshes still query the database and render the page on
the server. They preserve the editor, including unsaved input.
A smaller body does not establish a reduction in CPU cost.
The shared host also ran builds during these measurements.

Repeat with a built Eagle CLI. Set `--rev COMMIT` to select a published
framework revision.

```sh
python3 bench/generator/editors.py build/eagle --samples 30
```

## Validating browser associations

[This fixture](labels.blood) combines account-independent schemas,
contexts, HTML indexes and editable Pulse pages. Each resource after
the first has a preloaded reference to the preceding table. Both
presentations select its title. Validation checks each selected field
and its ownership through the same table and model indexes that
validate ordinary declarations. A test makes the final parent's title
private to verify that invalid projections still fail at the ledger limit.

```sh
blood bench bench/generator -k parent_labels --samples 15 --min-ms 500 --warmup-ms 50 --json
```

[Blood 0.0.25 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/labels-25.json) on shared Linux include
the complete validation pass on a project already in memory. Reading
the ledger, rendering templates and building the app happen elsewhere.

| Entries | Resources | Median, ms | p95, ms | KiB allocated per validation |
| ---: | ---: | ---: | ---: | ---: |
| 1,024 | 256 | 5.413 | 12.299 | 1,404.1 |
| 4,096 | 1,024 | 26.126 | 207.039 | 5,552.7 |

## Releasing an HTTP worker after a client leaves

[disconnect.py](disconnect.py) generates a split application with two
PostgreSQL owners, a 3.5-second reply limit, four runtime threads
and room for eight in-flight requests. We run each binary with one
and two HTTP workers. The application's GET routes for `/api/books`
and `/` both need a worker. `/health` runs on the listener.

In each trial a local transaction locks the books table. A client
sends `GET /api/books`. After PostgreSQL reports a reader waiting for
the lock, the client stays connected or closes its connection. Two
more clients immediately request `/` and `/health`. The transaction
keeps holding the lock for another 150 ms, then releases it. The test
checks response status, application completion logs and database
cleanup before the next trial.

With one worker, unrelated home requests have to wait behind a
connected reader. A second worker can serve them before the database
lock clears. At either width, the listener can still handle health
checks. This compares a full pool with a pool that has one free worker.

Two applications use the same ledger and revision except for
`--linked-reads`. Without it, even the disconnected request's handler
finishes reading the page. With the option, a disconnected read
releases the worker on its next cancellation check. The log records
status 499 internally. SQL already running still uses its connection
until the lock clears. The HTTP worker can therefore serve another
request while the original SQL statement is still blocked.

Run from the workspace root with PostgreSQL programs on `PATH` or
`PG_BINDIR` set to their directory. Each Python command starts a private
temporary cluster and uses its local loopback port.

```sh
blood build eagle.main --dev -o build/eagle
python3 bench/generator/disconnect.py build/eagle --deadline-only > deadline.json
python3 bench/generator/disconnect.py build/eagle > linked.json
python3 bench/generator/disconnect.py build/eagle --workers 2 > linked-two.json
python3 bench/generator/disconnect.py build/eagle --workers 2 --deadline-only > deadline-two.json
```

The raw results cover the ordinary deadline with [one](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/deadline-25.json)
and [two](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/deadline-two-25.json) workers and linked reads with
[one](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/disconnect-25.json) and [two](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/disconnect-two-25.json)
workers. These dev builds used Blood 0.0.25, PostgreSQL 17.12 and
framework revision 7cb032f.
Each run discards
two warmup pairs and then alternates which client condition goes first
for 20 pairs. Latency in milliseconds uses the nearest-rank percentile,
measured around one request on a fresh loopback connection. The last two
columns count requests completed before the transaction started
releasing the lock. Timing includes waiting for a worker.

| Workers | Read policy | Reader | Home p50 | Home p95 | Health p50 | Health p95 | Home early | Health early |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Deadline | open | 172.426 | 193.446 | 3.038 | 10.796 | 0/20 | 20/20 |
| 1 | Deadline | closed | 182.045 | 203.907 | 2.534 | 8.162 | 0/20 | 20/20 |
| 1 | Linked | open | 166.318 | 229.842 | 5.107 | 86.805 | 0/20 | 19/20 |
| 1 | Linked | closed | 10.390 | 39.236 | 2.449 | 8.320 | 20/20 | 20/20 |
| 2 | Deadline | open | 5.897 | 94.411 | 2.554 | 35.008 | 20/20 | 20/20 |
| 2 | Deadline | closed | 4.293 | 28.698 | 1.101 | 5.934 | 20/20 | 20/20 |
| 2 | Linked | open | 5.969 | 30.385 | 3.626 | 31.682 | 19/20 | 20/20 |
| 2 | Linked | closed | 4.886 | 32.681 | 2.033 | 11.203 | 20/20 | 20/20 |

With one occupied worker and the reader still connected, the
home request always waited for lock release. With two workers the
home request finished early in 79 of 80 trials across both client
conditions. Health finished early in 159 of all 160 trials. Both late
requests started within 6 ms of the mark. In the late health trial,
the intended 150 ms hold lasted 286 ms.

When a reader left the single-worker server, linked reads changed the
home median from 182.045 to 10.390 ms. All 20 linked home requests
finished before lock release. None did so with the ordinary deadline.
The sample supports using spare workers for independent requests and
linked reads to recover a worker from a departed reader. Neither
removes database contention.

Before taking locks each run also measures 50 sequential
`GET /api/books` requests after five warmups. The application logs give
the handler duration separately.

| Workers | Read policy | Total p50 | Total p95 | Handler p50 | Handler p95 |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Deadline | 7.922 | 35.742 | 2.684 | 11.889 |
| 1 | Linked | 3.879 | 24.552 | 1.380 | 17.969 |
| 2 | Deadline | 14.723 | 49.865 | 3.865 | 16.763 |
| 2 | Linked | 11.943 | 36.637 | 3.775 | 30.585 |

These are small samples on a shared host, with separate builds and
database processes. Differences in fast requests also include changes
in scheduling and connection setup. The raw samples include client
start offsets and the worker delay observed at dispatch. The signal
uses per-client bookkeeping and wait slices of up to 10 ms. Writes use
the ordinary deadline under either policy.

Check the saved trial order, reader status, client timings, lock windows
and percentiles without building an app or starting a database.

```sh
python3 bench/raw.py fetch
python3 bench/generator/disconnect.py --check bench/generator/results/deadline*-25.json bench/generator/results/disconnect*-25.json
```

## Serving health checks beside sockets and locked reads

The original generated socket listener handed every ordinary request to
the HTTP worker pool. The updated listener uses [the route's execution
policy](../../pkg/endpoint/channelhttp/). A health check can return inline
while a database read occupies the only worker. A normal home request
still needs that worker.

The [same harness](disconnect.py) installed a scoped Presence channel with
an event pool, held the table lock for another 180 ms and made 20 measured
requests of each kind per client state. Each pair changed which client
state ran first. All three builds used the same framework revision, Blood
0.0.25, PostgreSQL 17.12 and a single HTTP worker. No socket traffic was
sent during these measurements. The generated application sources differed
in the listener wiring and its dependencies. Neither CLI generated artwork.

| Listener | Reader | Health p50 / p95 (ms) | Health before unlock | Home p50 / p95 (ms) | Home before unlock |
| --- | --- | ---: | ---: | ---: | ---: |
| [All worker](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/channel-workers-25.json) | Connected | 195.80 / 243.32 | 0/20 | 201.52 / 244.71 | 0/20 |
| All worker | Closed | 192.42 / 530.92 | 0/20 | 195.56 / 547.95 | 0/20 |
| [Per route](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/channel-routes-25.json) | Connected | 1.79 / 4.78 | 20/20 | 197.27 / 388.34 | 0/20 |
| Per route | Closed | 1.39 / 28.29 | 20/20 | 189.19 / 256.40 | 0/20 |
| [Per route + linked reads](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/channel-linked-25.json) | Connected | 3.53 / 15.05 | 20/20 | 192.47 / 355.96 | 0/20 |
| Per route + linked reads | Closed | 2.08 / 10.48 | 20/20 | 9.42 / 35.90 | 20/20 |

The host was compiling other programs. Some waits exceeded the requested
hold by hundreds of milliseconds. Use the completion order and worker logs
to distinguish the policies. The timings include local TCP connection setup
and host scheduling. Disconnected linked readers logged 499 and released
the HTTP worker. Their SQL still had to finish on the database connection.

Build the CLI at 8828a07
as `$OLD` and at f317e15
as `$NEW`. Run the current harness against both executables.

```sh
REV=a44a42398145e25fb5a3262153b8df8479608d04
python3 bench/generator/disconnect.py "$OLD" --channels --rev "$REV" --hold-ms 180 --deadline-only > workers.json
python3 bench/generator/disconnect.py "$NEW" --channels --rev "$REV" --hold-ms 180 --deadline-only > routes.json
python3 bench/generator/disconnect.py "$NEW" --channels --rev "$REV" --hold-ms 180 > linked.json
python3 bench/generator/disconnect.py --check workers.json routes.json linked.json
```

## Rendering the illustrated starter

[welcome.py](welcome.py) installs a standalone application called
`nordmark` and runs [the same in-process requests](welcome.blood.in)
through its own routes, application and response handlers. A reference
request checks for the illustration, error title or text greeting before
each case. Timed responses must have the expected status and body length.
These measurements include the HTTP adapter. They exclude network I/O and
the one-time preparation of the public pages.

| Request | Render each time, allocations / bytes | Prepare at startup, allocations / bytes |
| --- | ---: | ---: |
| HTML home | 72 / 100,024 | 37 / 36,120 |
| HTML 404 | 58 / 80,200 | 36 / 19,632 |
| Text home | 36 / 3,344 | 36 / 3,344 |

The application now holds three public pages in memory. Handlers copy one
selected page into the response and still choose HTML or text per request.
See [the individual rendering costs](../rendering/) for the copy alone.
The [original](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/welcome-render-25.json) and
[prepared](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/welcome-prepared-25.json) reports used Blood 0.0.25 and
the same dependencies. Concurrent builds affected elapsed time, including
the unchanged text control. Use these samples for allocations and run on
an idle host before comparing latency.

Build `$OLD` from 326df80 and `$NEW` from dbeec2a. Use absolute paths.

```sh
REV=a44a42398145e25fb5a3262153b8df8479608d04
python3 bench/generator/welcome.py "$OLD" --rev "$REV" > render.json
python3 bench/generator/welcome.py "$NEW" --rev "$REV" > prepared.json
python3 bench/generator/welcome.py --check render.json prepared.json
```

### Content coding and revalidation

The [document fixture](document.blood.in) adds three requests when the
generated site uses `controller.Document`. It decompresses the selected
variant once and compares it with the complete HTML before timing.
Each iteration checks the status, declared length and actual payload size.

| Request | Allocations | Heap bytes per response |
| --- | ---: | ---: |
| HTML GET, original | 36 | 36,216 |
| HTML GET, gzip | 36 | 9,545 |
| HTML HEAD, gzip | 35 | 3,632 |
| Matching conditional GET, gzip | 35 | 3,768 |
| HTML 404 | 36 | 19,632 |
| Text GET | 36 | 3,344 |

In the [15-sample run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/welcome-document-25.json), selecting gzip
reduced per-request heap traffic by 74% compared with returning the same
HTML uncompressed. HEAD and 304 copy no payload. The original HTML path
cost 96 extra heap bytes compared with the earlier prepared starter.
The page owner pays for compression and two validators at startup, then
retains the smaller second body. The benchmark excludes those startup
costs and HTTP transport. It ran alongside builds, so use the allocation
counts to compare paths.

The CLI was built from 43f5081 with the Git dependency URL pointed at a
local checkout during testing. Both the application and its dependencies
used Blood 0.0.25. To reproduce using the published packages, build the
current CLI and run the following.

```sh
python3 bench/generator/welcome.py build/eagle --rev 7de7ce8007531f15f9e80ee9a836c2892755c7fb > document.json
python3 bench/generator/welcome.py --check document.json
```

## Finding a model in a large project

`eagle guide --json` decodes and validates the ledger, locates the
features and encodes a report. Asking for one model still validates
every entry. Its references can point to a separate earlier schema.
[The benchmark](outline.blood) uses the same 4,096-entry fixture as
the browser association test. It starts from a serialized ledger and
excludes filesystem access, process startup and writing to the terminal.

```sh
blood bench bench/generator -k project_map --samples 15 --min-ms 500 --warmup-ms 50 --json
```

| Features returned | Median, ms | p95, ms | KiB allocated per report |
| ---: | ---: | ---: | ---: |
| 4,096 | 66.063 | 190.370 | 23,999.6 |
| 4 | 32.365 | 274.496 | 9,961.7 |

[Blood 0.0.25 results](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/project-map-25.json) came from a
shared Linux host. The filtered report uses the last model in the
ledger. Its feature positions and parent paths match the full report.

The filtered run allocated about 58% fewer bytes per report and took
about half the median time. Its slowest sample was slower than the
full report's. Here 15 samples put p95 at the observed maximum for
both runs. The tail timings do not establish a speedup.

## Opening and editing a Pulse record

[Bookmarkable panels](HISTORY.md) compare initial and repeat traffic with
one, 20 and 40 rows using plain links, enhanced HTTP and LiveSocket.

[Submitting files](FILE_SUBMIT.md) compares one and two 12 KiB fields with
multipart HTML, enhanced HTTP, WebSocket and long polling.

## Refreshing a Pulse page after another client writes

A generated book list uses [opt-in write notifications](../../tools/eagle/README.md#refreshing-a-pulse-list-after-a-write).
A second resource in the same application uses the default five-second
JavaScript check. Both start with 20 rows, expose the same JSON write
operation, share one SQLite database and run on one listener.

| Browser observation | Five-second checks | Push and a one-minute check |
| --- | ---: | ---: |
| HTTP reads during 65 seconds idle | 13 | 1 |
| Idle HTTP request and reply body bytes | 2,805 | 215 |
| Idle socket application messages and bytes, both directions | 0 | 8 and 388 |
| Median POST to visible row, ms | 2,388.8 | 98.8 |
| Slowest POST to visible row, ms | 4,599.3 | 262.8 |
| HTTP reads during 16 measured writes | 16 | 17 |
| HTTP body and socket payload bytes during those writes | 5,256 | 6,522 |

The [quieter run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-push-25.json) still shared the host with
other work. At rest, the connected page saved 12 reads at the cost of
one open connection and four heartbeat exchanges. It also opens a socket
and reads once on join before the idle interval. With a write roughly
every five seconds it made one extra periodic read and sent more payload
bytes. Faster display is the reason to choose push for this workload.
The empty hints never contain records. A busy editor keeps at most one
read waiting behind its pending work.

An [earlier run with several competing builds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-push-25-shared.json)
measured 186.3 ms versus 2,401.4 ms at the median. Both writes in a single
pair there took more than a second just to receive an HTTP response.
The slowest push update took 2,406.4 ms. The follow-up build includes
client recovery changes for stale revisions and expired sessions. Neither
path was taken in these runs. Each file records the compiler, executable
hashes, runtime dependency revision, Chromium version and timings for
every pair. The sample is small. The nearest-rank 95th percentile is the
maximum of 16 observations.

### Run the browser comparison

```sh
mkdir -p build
blood build eagle.main --dev --frozen -o build/eagle
npm --prefix examples/client ci
CHROMIUM_PATH=/usr/bin/chromium BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict \
  python3 bench/generator/push.py build/eagle --samples 16 --idle 65 \
  --rev d3b2bbac7c057a279608c5264a72439ce52080f3 > build/pulse-push.json
```

The [driver](push.py) creates an independent project, builds a development
server, and runs with four HTTP workers and two runtime threads. After
the idle interval the [Chromium client](push.mjs) waits for the next poll,
then issues two warmup pairs and 16 measured pairs. The two requests start
together, alternating which resource goes first. Each pair waits for both
rows to appear before delaying 100 to 4,799 ms for the next pair. Timing
runs from immediately before the POST until Playwright receives the DOM
mutation acknowledgement. It includes browser scheduling and test
transport overhead. Bytes exclude headers, WebSocket framing and the
writer's requests. This measures two visible tabs on loopback. It does
not estimate throughput with many subscribers or latency across processes.

### Choosing HTTP or LiveSocket for a notified page

With `--phoenix` both resources use `--push`. Each commit sends the same
empty notification. Books fetch changed rows over HTTP. Notes request
a LiveView diff over the existing channel. Use the setup above and run

```sh
CHROMIUM_PATH=/usr/bin/chromium BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict \
  taskset -c 4 python3 bench/generator/push.py build/eagle --phoenix \
  --samples 24 --idle 65 --rev 589918a51acd2b6f5207c17f84ee0e9a1c52ee58 \
  > build/pulse-phoenix.json
```

These runs used Blood 0.0.25, four HTTP workers, two runtime threads
and Chromium 156.0.8078.79 on one shared logical CPU. The server used a
local Git mirror of the specified revision. Each tab started with 20 rows.
After 65 idle seconds and two warmups, the driver alternated which of the
two concurrent writes it started first. Both readers coalesced changes
for 75 ms. Display time includes the POST, notification, refresh and the
browser's acknowledgement of the new row.

| Run and client | Median ms | p95 ms | HTTP refreshes | Socket messages | Message bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Form run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-phoenix-form-25.json), HTTP | 124.9 | 203.5 | 25 | 32 | 9,341 |
| Form run, LiveSocket | 126.3 | 180.2 | 0 | 78 | 16,343 |
| [Hook run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-phoenix-hook-25.json), HTTP | 107.5 | 201.6 | 25 | 32 | 9,341 |
| Hook run, LiveSocket | 109.2 | 193.5 | 0 | 78 | 13,368 |

Message bytes include both directions of reader HTTP bodies and WebSocket
messages during 24 pairs, including heartbeats and one periodic refresh.
They exclude the initial page, scripts, framing, HTTP headers and writer
traffic. In both runs the HTTP client loaded 26,584 decoded script bytes.
LiveSocket loaded 299,978 and 300,229 respectively including its two
application-supplied modules. Those are decoded sizes before browser
caching. The raw reports include page and script sizes separately.

The original generator
submitted the Refresh form on every notification. The
revised generator
uses a hook with no parameters for automatic reads. Membership already
identifies the account, page and cursor. This saved 119 bytes per
refresh. A manual submit still checks the ticket and forgery token.
Within each run the medians were less than 2 ms apart.
Both changed between runs. These data support the smaller message and
the lightweight default client. They provide little evidence for a
latency advantage on this machine.

## Measuring transport costs on the generated starter

Build `eagle` first. From the repository root, run

```sh
python3 bench/generator/transport.py > build/transport.json
```

The [driver](transport.py) generates the same application twice. One
copy adds `gen.https` before `gen.release`. Both build in release mode.
The driver checks the application source, dependency revision and feature
lists before starting the servers. It creates a temporary test authority
and certificate for localhost. The [Node client](transport.mjs) verifies
the certificate, negotiated protocol, status and expected body. The
compressed illustrated page must match across all three transports.

Use `--rev COMMIT` to change the runtime revision for both applications.
On Linux, choose CPUs allowed by your environment. For example, use
`taskset -c 4 python3 bench/generator/transport.py --client-cpu 3`
to pin both listeners to CPU 4 and the client to CPU 3. Omitting
`--client-cpu` lets the client inherit the driver's affinity.

The [Blood 0.0.25 summaries](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/https-25-summary.json) cover 344,745
responses with separate CPUs and 399,860 with all processes sharing
CPUs 3 and 4. Both used the same two release binaries and
runtime revision.
The plain binary was 2,009,496 bytes. Enabling TLS and HTTP/2 brought it
to 3,045,784 bytes.

| Separate CPUs | HTTP/1.1 | HTTP/1.1 over TLS | HTTP/2 over TLS |
| --- | ---: | ---: | ---: |
| New connection to complete health response, median ms | 0.377 | 1.980 | 2.043 |
| Warm health requests/s | 11,552 | 6,548 | 12,436 |
| Warm health p95 ms | 1.344 | 2.007 | 0.984 |
| Warm illustrated pages/s | 6,147 | 5,098 | 6,945 |
| Warm illustrated page p95 ms | 2.835 | 2.980 | 2.081 |

Each cell is the median of six rounds. The client rotates and reverses
protocol order. The new-connection test makes 20 sequential requests
per round with session reuse disabled. The warm tests use eight requests
in flight, a 300 ms warmup and a 1,200 ms measurement window. HTTP/2
shares one connection. The HTTP/1.1 clients use pools of up to eight
connections. The warm encrypted HTTP/1.1 windows include 40 replacement
connections for health and 22 for the page on separate CPUs.

These are end-to-end loopback measurements. Scheduling affects both
ends. On shared CPUs plain HTTP served 7,460 illustrated pages/s and
HTTP/2 served 6,311, reversing their order. Inspect the individual rounds
and executable digests for [separate CPUs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/https-25.json) and
[shared CPUs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/https-25-shared.json). The earlier shared run
predates recording affinity in the driver. The summary includes that
launch setting and the CPU throttling counters for each run.
