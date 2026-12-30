# Trace PostgreSQL contention and test per-book admission

[Results](../../../results/phoenix-2d9710d/contention/README.md) · [Tables](../../../results/phoenix-2d9710d/contention/tables.md)

This suite compares two unchanged releases with a Blood Eagle catalog variant.
The normal path sends work to 32 HTTP workers. They send typed commands to a
shared queue. One owner per PostgreSQL session receives a command, checks
out a pooled connection, runs a query and returns the result to its worker.
Phoenix calls Postgrex from each request process.

The [opt-in variant](admission.blood) puts a [keyed lane](../../../../pkg/endpoint/keyed/README.md)
in front of the same Blood Eagle workers. The listener classifies the update
route by numeric book ID. It holds excess requests for that book until
an earlier worker reply is collected. A read does not need a write slot.
An update to a different book gets its own allowance. All requests share
the original capacity of 128 outstanding admissions. This changes queue
placement and the number of competing updates. The application still
opens the same PostgreSQL pool and executes the original SQL.

Set `WRITERS_PER_BOOK` to a number from 1 to 32 to turn this on in the
candidate build. Zero or unset uses the ordinary worker lane. The switch
belongs to this example. The limit applies within one listener. Other
instances, other write routes and direct database clients can still contend
on the row. A caller leaving does not cancel an admitted update.

## Build

Follow the [PostgreSQL setup](../README.md#run-locally) and
[original build](../../README.md#build) first, including both clients.
From the checkout root, with Blood 0.0.25, Elixir 1.18.3, Erlang/OTP 27,
PostgreSQL 17.12 and Python 3.10+ available, run

```sh
dir=bench/compare/postgres/contention
bash "$dir/eagle/build.sh"
bash "$dir/phoenix/build.sh"
bash "$dir/build.sh" pg
bash "$dir/build.sh" pg-profile
bash "$dir/build.sh" sqlite
bash "$dir/bookwide.sh"
blood test pkg/endpoint/keyed --engine native
```

The build scripts work in private copies under `build/`. They leave the
original benchmark inputs and executables intact. The added Blood file is
copied into the catalog package, which gets a dependency on the existing
keyed worker package. Only the listener installation changes. The SQLite
build lets the same change be tested on the rest of the original app.
The two profile builds of Blood also change the listener timestamps,
repository command return type and logging. None of those probes run in
the ordinary builds. The Phoenix diagnostic release reuses the production
dependencies and links an instrumented copy of its controller and store.

## Run in sequence

Use a Linux non-root account. Set `PG_BINDIR` as in the original comparison.
The numbers below are logical CPUs. The app uses 2 and 4, PostgreSQL uses
0 and 1, and the driver uses 3. The web pass gives 0 and 1 back to the
driver and runs the supervisor on 3. Choose disjoint available sets on a
different host. Keep other builds and performance tests stopped.

```sh
dir=bench/compare/postgres/contention
dest=build/contention
mkdir -p "$dest"
python3 -B "$dir/study.py" pilot > "$dest/pilot.jsonl"
python3 -B "$dir/study.py" profile --cap 4 > "$dest/profile.jsonl"
python3 -B "$dir/study.py" focus --cap 4 > "$dest/focus.jsonl"
python3 -B "$dir/study.py" matrix --cap 4 > "$dest/matrix.jsonl"
python3 -B "$dir/study.py" web --cap 4 --driver 0,1 --db 3 > "$dest/web.jsonl"
python3 -B "$dir/blocked.py" > "$dest/blocked.json"
python3 -B "$dir/bookwide.py" > "$dest/bookwide.jsonl"
python3 -B "$dir/webcheck.py" > "$dest/webcheck.jsonl"
python3 -B "$dir/analyze.py" --check-source "$dest"/{pilot,profile,focus,matrix,web,bookwide,webcheck}.jsonl > "$dest/tables.md"
python3 -B "$dir/analyze.py" --csv "$dest"/{pilot,profile,focus,matrix,web,bookwide,webcheck}.jsonl > "$dest/summary.csv"
```

To regenerate the historical scheduling comparison, restore the archived
samples first. The comparison reads the original sweep and repeat in the
sibling `postgres/` directory.

```sh
python3 -B bench/raw.py fetch --report-only
python3 -B bench/compare/postgres/contention/scheduling.py bench/results/phoenix-2d9710d/contention > build/scheduling.csv
python3 -B bench/compare/postgres/contention/plot.py < build/scheduling.csv > build/scheduling.svg
```

## Experiments

- **Pilot.** Four rounds of the original Blood app and caps of 1, 2 and 4.
  The 64-client test alternates reads and updates on book 42. Each client
  warms up for 20 requests and then makes 120 measured requests. The
  16-client test makes only updates on book 42, 20 warm-up and 160 measured
  requests per client. Both have eight database sessions.
- **Profile.** Three rounds each of the two original apps with tracing and
  the traced candidate. Adds a 64-client control with the same 50/50 mix
  but one book per client. Only use this pass to locate costs.
- **Focus.** Six rounds of those same three workloads on all three
  uninstrumented builds. Each app runs in every position twice.
- **Matrix.** Four alternating pairs of the original and candidate Blood
  releases for all 20 [PostgreSQL configurations](../README.md#work-and-timing).
- **Web.** Four alternating pairs on all 28 [original workloads](../../README.md#what-the-client-checks),
  including SQLite, idle sockets and paced traffic. This is a regression
  screen with a 200 ms warm-up and 750 ms window on the timed cases.
  It compares Blood builds directly. Rates from different windows or
  hosts should not be divided to estimate a change.
- **Blocked row.** Hold a row lock from another transaction on book 42.
  Send 16 updates to that book. Once the database sessions have reached
  the expected wait state, issue a read on book 42 and an update to book
  1001. Record whether each finished within one second while the lock
  was held. Release the lock and verify every version, including the other
  book. Repeat in reverse app order. No throughput numbers use this test.

- **Both operations.** The [bookwide build](bookwide.sh) uses the same
  policy but sends reads and updates for each book through the same four
  slots. The [follow-up](bookwide.py) rotates the two policies and original
  Eagle through six rounds. It tests the original 64-client hot case, a
  read-heavy mix, separate keys and a read-only control. It includes longer
  repeats of the two 16-client workload cells that lost rate in all four
  matrix pairs. This is an exploratory follow-up selected after seeing the
  matrix. Only the two database routes differ between the candidate builds.

- **Web follow-up.** The [longer check](webcheck.py) returns to the original
  350 ms warm-up and 1.25 s timed window. Six pairs repeat the four web
  configurations that lost over 10% in median paired rate, plus the
  16-client JSON lookup and fixed-rate control. The SQLite build has one
  database owner. Its results do not describe PostgreSQL.

Each PostgreSQL pass creates its own private instance shared by all arms
in that pass. All use the same 66-row fixture, prepared statements, settings,
live session checks, final database checks and client reply validation
as the [shared PostgreSQL suite](../README.md). The original builds perform
the SQL text preflight. The candidate uses the same database code. The
runner checks statement shapes, calls and rows after every measured batch.
Cases are shuffled per round. The pilot and profile rotate the order of
builds. A build runs alone, with fresh processes and newly seeded rows.
The raw files record the source and binary digests and CPU affinity.

## How to read the profiles

- The [Blood probes](eagle/README.md) measure from worker submission to
  the repository call, from submission of that call to the owner callback,
  time in the callback, and the return handoff. In the candidate the first
  interval includes waiting for a write slot. Stderr goes to a private
  file, one record per call after the last timestamp.
- The [Phoenix probes](phoenix/instrument.patch) time the controller up to
  query return. The synchronous DBConnection 2.10.3 log callback reports
  [checkout and preparation](https://github.com/elixir-ecto/db_connection/blob/v2.10.3/lib/db_connection.ex),
  database service and decoding. The service column includes decoding.
  The [trace buffer](phoenix/profile.ex) is exported and cleared by a
  diagnostic route after warm-up and again after all replies. Both apps
  exclude JSON serialization and transmission from these internal clocks.
- A separate admin session samples [PostgreSQL activity](https://www.postgresql.org/docs/17/monitoring-stats.html)
  at a requested 4 ms interval. It starts asynchronously and can miss the first requests. The denominator is every observed app
  session, including idle sessions. A lock percentage counts samples in
  the Lock wait class. It does not measure individual wait durations.
  WAL I/O counts IO/Wal events. Sampling frequency varies with scheduling.
- The profile CSV reports the median across runs of the arithmetic mean
  or percentile within each run. The fields ending in `_in_stage` are the
  median of each run’s mean concurrent requests in that interval. Compute
  the sum of durations divided by wall time, using the corresponding operation
  count. Total and decoding intervals overlap the other measurements. Do not sum independently aggregated
  percentiles to reconstruct end-to-end latency. Queue boundaries and
  logging overhead differ, so compare user-visible timings in the focus pass.
- For regular runs, a ratio divides the listed arm's measurement by the
  original Blood Eagle measurement in each round, then takes the median.
  Wins require strictly higher throughput or strictly lower cost/latency.
  Per-operation groups overlap `all`. Only sum `checked` for `all`.
  The idle test verifies delivery to every socket separately.
