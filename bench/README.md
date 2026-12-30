# Blood Eagle vs. Phoenix

[Interactive report](https://ealdent.github.io/blood-eagle/) · [Reproduce](report/README.md) · [Samples and notes](results/phoenix-2d9710d/)

[![JSON lookup throughput by client count](report/preview.svg)](https://ealdent.github.io/blood-eagle/)

[Web workloads](results/phoenix-2d9710d/tables.md) · [PostgreSQL](results/phoenix-2d9710d/postgres/tables.md) · [Row contention](results/phoenix-2d9710d/contention/) · [Worker counts](results/phoenix-2d9710d/workers.md)

[Raw samples](raw.md) live in [blood-eagle-benchmarks](https://github.com/ealdent/blood-eagle-benchmarks/tree/main/bench).
To run the analysis scripts on saved data, run `python3 bench/raw.py fetch`
from the repository root. It restores the original paths under `bench/`.
New runs can write to `build/` without fetching the archive.

## Other benchmarks

<details>
<summary>Historical measurements</summary>

Archived measurements and result directories retain their original revision IDs.
Those revisions predate this repository. Use the current drivers for new measurements.

[Static asset encoding](results/589918a/) compares the default path with Zstandard, deflate and all three formats. Includes build CPU, transferred bytes, selected file CPU and timing from 120,000 loopback responses.

[Five HTTP/2 listener builds](results/e820a23/) compare receive scheduling at one and 32 uploads over 460,800 sibling health checks. The isolated repeat reduced CPU per write at 32 streams and lost throughput on single-stream negotiated TLS.

[Long-poll fanout](results/7a079c9/) measures an optional encoding cache with real sockets, mixed delivery and payloads that gain different amounts from reuse.

[HTTP/2 uploads across flow-control windows](results/6175aac/) covers known and unknown lengths, allocation boundaries and the cost of keeping health requests responsive during uploads.

[Presence device departures](results/579e876/) compares rooms with and without application fields from the peak of 1,024 devices to the last departure.

[Buffering HTTP/2 inputs across turns](results/5e99b0c/) compares five receiver implementations, including allocation totals, the cost of trailers and mixed results on real connections.

[Health latency during 32 simultaneous HTTP/2 uploads](results/d5db3b5/) and listener CPU per write on cleartext and both TLS adapters.

[Memory after a burst of subscriptions](results/63ece18/) and the time to release large Presence and PubSub tables.

[Rejecting oversized requests before 100 Continue](results/2159130/) and the cost of accepted HTTP/2 uploads on both listeners.

[Polling and write notifications on two generated Pulse pages](generator/README.md#refreshing-a-pulse-page-after-another-client-writes).

[WebSocket heartbeat latency during a 100-event long-poll POST](results/c05ebe5/) with delivery to 32 readers.

[WebSocket Ping callbacks, idle probes and 256 warmed connections](results/204ad36/).

[Transfer and retained state for a nested Pulse detail](results/3a1abfa/) at three and forty sightings.

[Unrelated requests during a pending Presence lookup and the cost of polling a second listener](results/d3b2bba/).

[HTTP worker isolation while PostgreSQL reads are blocked](generator/README.md#releasing-an-http-worker-after-a-client-leaves) across one and two workers.

[Recovering capacity when a per-key waiter disconnects](results/5aa6a77/) while the first lookup continues.

[Allocation costs of encoding a LiveView reply before publishing its revision](results/1c88fcc/).

[HTTP/2 reset recovery and the CPU cost of linked reads](results/48dc6de/) on a dedicated listener and a listener shared with channels.

[Long-poll overflow at 0 to 1,023 idle sessions](results/a9f8ba0/) and [disconnect cost with bounded workers](results/88a8d91/).

[Blood 0.0.25 and 0.0.24 with separate compiler caches, identical catalog binaries and 4.6 million checked replies](results/97b0a86/).

[Six million checked HTTP replies across synchronous, bounded, inline, per-key and shared-listener workloads](results/ba11543/).

[SQLite cleanup at 64 to 8,192 live retry keys](results/ffdeced/).

[PubSub delivery to 64 subscribers](results/145711c/) and [admission to a full LiveView directory](results/c2f06bc/).

[Ordinary and retryable creates on SQLite and PostgreSQL](results/c961e18/README.md).

[Four LiveView releases with browser waits, edit sizes and hidden-page costs](results/1f53f3f/README.md).

[LiveView joins and saved edits in Chromium, server allocations and Presence snapshots](results/4985ca2/README.md).

[Holding a book lock while duplicates queue and independent writes continue](results/a11b1fc/README.md).

[PostgreSQL writes, nested forms, socket state and LiveView layouts](results/1968e21/README.md).

[HTTP/2 uploads on a shared connection, atomic page edits, named socket admission and LiveView allocations](results/6284087/README.md).

[Memory, CPU and latency during multipart uploads and socket registration](results/6334055/README.md).

[LiveView field tracking, WebSocket compression and JSON counting](results/3edb82b/README.md).

[Isolating client-side delay during continuous HTTP/1.1 and HTTP/2 downloads](results/fe9040e/README.md).

[Channel queue memory and the cost of compact JSON](results/8af8344/README.md).

[Mixed-protocol downloads, connection work and encrypted topic filtering](results/395aaa2/README.md).

[PostgreSQL and SQLite reads, channel joins and heartbeats under load](results/b018a0e/README.md).

[HTTP/2 downloads, event feeds and long polling on one connection](results/c82f88e/README.md).

[Admission by book, shared listeners and task delivery](results/824ba98/README.md).

[Multiple listeners, transfer memory and delayed messages](results/1b5012d/README.md).

[Blood 0.0.23 and 0.0.24 side by side, HTTP isolation, storage waits and allocation measurements](results/d8eee11/README.md).

[HTTP/2 with simultaneous long polls, publication timing, 57 layer benchmarks and LiveView join costs](results/00ea52f/README.md).

[Fixed-count HTTP rerun, mixed HTTP versions, optimized SQLite and LiveView allocation results](results/b50f424/README.md).

[Rerun with runtime widths, SQLite isolation, peer traffic and browser measurements](results/2de0a0b/README.md).

See [HTTP/2, WebSocket and long-poll results](results/265d1c3/README.md), [worker counts and reservations](results/58fe13e/README.md), [the sustained HTTP and CPU comparison](results/a990435/README.md), [the bounded HTTP comparison](results/7773e87/README.md) and [the first local measurements](results/a4d92ef/README.md) for the initial runtime and compiler comparison.

</details>

<details>
<summary>Run the individual framework benchmarks</summary>

Run on an idle machine with the [workspace toolchain](../workspace.blood) and Python 3.10 or newer. Build both executables from the same revision before sampling. The Python scripts are external measurement tools. The server, worker and layer benchmarks are Blood programs.

```sh
mkdir -p build
blood build catalog.main -o build/catalog
blood build worker.main -o build/worker
python3 bench/layer_runs.py > build/layers.json
blood bench examples/pulse/phoenix --json > build/pulse.json
python3 bench/requests.py > build/requests.json
python3 bench/feedback.py > build/feedback.json
```

## Individual operations

[Rendering the illustrated pages](rendering/) measures the shared dashboard
frame, welcome and error documents and the cost of handing one prepared
page to an HTTP response. The allocation suite runs these cases separately.

The [settings results](results/7cb032f/) compare encoding a snapshot, a
cache hit and invalidating the cache before each request. The recorded
reports include both small values and longer strings that need JSON escaping.

Run `python3 bench/allocations.py` from a locked checkout after `blood pkg fetch && git diff --exit-code package.lock`. It checks native allocation budgets for controllers, socket admission, channels, Presence, PubSub, Pulse jobs and [translations](../examples/languages/). The [layer runner](layer_runs.py) divides the package into separate executables, checks each fixture ran once and combines their JSON rows. Blood 0.0.25 hit its nesting limit when compiling one driver for all 187 fixtures. The short samples are for allocation counters. Use longer samples and an idle host for latency measurements.

To keep the reports or repeat the checks without recompiling, run these commands.

```sh
mkdir -p build
python3 bench/layer_runs.py --samples 3 --warmup-ms 1 --min-ms 1 > build/layers.json
blood bench examples/pulse/phoenix --frozen --samples 3 --warmup-ms 1 --min-ms 1 --json > build/board.json
blood bench examples/languages --frozen --samples 3 --warmup-ms 1 --min-ms 1 --json > build/languages.json
blood bench examples/cluster_chat --frozen --samples 3 --warmup-ms 1 --min-ms 1 --json > build/subjects.json
python3 bench/allocations.py --check build/layers.json build/board.json --languages build/languages.json --subjects build/subjects.json
```

[The routing benchmark](../examples/standalone/bench.blood) uses a compiled table and includes the cost of materializing captures. [The other operations](layers/bench.blood) measure route compilation, two middleware steps with alternating acceptance and rejection, JSON encoding and decoding, and rendering an escaped HTML fragment. These are controlled inputs, independent of the network. Check the median, tail, allocation counts and checksums in Blood's JSON output. A zero checksum warrants checking the fixture and its error path.

## Complete requests

[The request driver](requests.py) starts a fresh process on a local port per sample. It times startup until a TCP connection succeeds. The readiness poll interval is 2 ms. Each client warms a separate connection before measured requests start. Clients reuse connections where possible and wait for each response before sending their next request. Tracing is off. The default comparison uses 150 total requests per sample, 1 then 8 clients, and two rounds with reversed server order. The same process image runs the plain Blood API (`reference`), synchronous framework (`serial`) and bounded framework (`serve`). Compare the last two to isolate worker handoff. Use `--modes serial serve` to omit the plain API. Each run records the catalog's effective worker count and total admission limit.

| Scenario | Requests | What to compare |
| --- | --- | --- |
| mixed | One book, one missing record and one invalid ID in rotation | JSON traffic in both modes |
| slow | Alternating present and missing records with 10 ms of simulated lookup latency | Queueing as client count rises |
| isolation | A slow book lookup and an invalid ID that bypasses storage | Compare `by_path` latencies for the invalid ID while other connections wait for storage |
| jobs | Mixed traffic during a separate process running supervised refreshes | Contention relative to mixed traffic |
| html | A full book page | Rendering cost in Blood Eagle |
| pulse | A hardcover selection returning an HTML fragment over HTTP | Cost of updating the page without reloading it |

Each sample reports elapsed time, throughput, errors and the nearest-rank 50th, 95th and 99th percentile latencies in aggregate and by path. Client times include reading and checking the response. Expected 400 and 404 replies are successes. A body check, status or transport failure causes a nonzero exit. The jobs sample records the worker's entire run. Increase `--job-ms` if the worker stops before the requests finish.

For example, to compare latency as load rises, run

```sh
python3 bench/requests.py --scenarios mixed slow --clients 1 4 8 --rounds 4 --requests 300 > build/delay.json
```

The driver and servers share a host, so the client's own CPU time and competing jobs can dominate short runs. A 99th percentile from 150 requests reflects only a couple of observations. Retest with longer runs and interleaved variants before drawing conclusions. Use the layer benchmarks to narrow down a change and verify its impact over HTTP.

## Compiler feedback

[The release comparison](toolchains.py) runs both compilers on one Git
revision in fresh temporary checkouts on Linux. Only the toolchain pin
and dependency origins come from the older workspace. It refuses changes
to member lists, grants or dependency contents. Package fetching runs
outside the timed steps. Cold and warm checks share a cache within a pair
of checks. Each new compiler invocation for the next pair gets an empty
cache. The driver alternates the two versions each round.

```sh
mkdir -p build
old="$HOME/.blood/toolchains/v0.0.24/blood"
BLOOD_THREADS=2 python3 bench/toolchains.py 26ae59b "$old" --revision 97b0a86 --rounds 3 > build/checks.json
BLOOD_THREADS=2 python3 bench/toolchains.py 26ae59b "$old" --revision 97b0a86 --build build/pair > build/builds.json
python3 bench/traffic.py --catalog build/pair/candidate --against build/pair/baseline --clients 8 --rounds 4 > build/http.json
```

Use a new directory for `--build`. Check that the binary hashes in the
traffic report match those in the compiler report. The traffic driver
records the checkout and compiler used to run the driver. Run it from the
measured revision for correct source attribution. Wall time includes
other processes competing for the CPU. The check and build reports also
give user plus system CPU time for the command and its children.

[The feedback driver](feedback.py) clones the local committed HEAD into a temporary directory and starts with a fresh compiler cache. Dependency downloads are outside the timed steps. It measures a clean catalog build and the first catalog test run. It then changes the empty-ID check to an equivalent length check in the disposable checkout and times the targeted retest with a warm cache. The JSON records the exact edit, commands, timings and test summaries. Uncommitted changes to the application are excluded.

## Sustained HTTP and isolation

On Linux run `python3 bench/traffic.py --duration-ms 1200 --rounds 3 > build/traffic.json` with the same release catalog. This second client uses one event loop and one outstanding request per persistent connection. Samples include the time to finish the last response from each connection. Client-side parsing checks the status, fixed content length and a body marker. The driver stops on a malformed reply, a disconnect or an error. It supports only these small uncompressed catalog responses.

- `json` repeats the mixed inputs and adds an `inline` configuration with pooled HTML and in-memory JSON dispatched inline. The same code still matches, runs middleware, renders and returns each response.
- `slow` reads book 42 on every connection with the configured delay. `isolation` dedicates half the connections to that delayed book and the rest to book 7. Both lookups succeed through the same worker policy. Compare each path separately. Fast clients can issue many requests during a single delayed lookup.
- `health` measures the cheap inline handler with and without the pool attached.

The report includes the executable checksum, source revision and worker settings. `server_cpu_ns_per_response` divides the change in total user and kernel CPU ticks from `/proc/PID/stat` by completed requests. Short or low-work runs can round down to zero. `client_cpu_cores` measures the load generator's CPU time divided by elapsed time. A value near one indicates that this single client thread may limit throughput. Loopback clients and servers share the machine. Avoid builds and other traffic during measurements.

Run `BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py --clients 8 32 --scenarios isolation --per-book-workers 4 6 7` to compare the shared pool with [per-book limits](../pkg/endpoint/keyed/). Here each key can queue up to the entire global budget so all 32 requests can finish. The worker limit only affects dispatch. Check both book 7 latency and book 42 completion rate. Limiting a hot key can slow its own requests.

To compare two builds, pass `--catalog build/candidate --against build/baseline`. Each pair runs the same scenario with identical worker, thread and listener settings. The baseline runs first on odd rounds. Even rounds reverse the entire order, including the order of the two builds. The output records both executable hashes and labels every sample by build. Use an even number of rounds for balanced order. The Git metadata identifies the driver checkout. Record both server revisions separately.

Use `--compare-linked` to compare normal admission with request tracking.
The [Blood 0.0.25 report](results/88a8d91/) includes 84 connected-client runs, 64 departures and allocation counts.
[The disconnect driver](disconnect.py) checks how quickly an unrelated
request finishes when a slow client departs and the listener has one
worker. Run `python3 bench/disconnect.py --pairs 12 > build/disconnect.json`
to alternate ordinary closes and TCP resets. Check every result with
`python3 bench/disconnect.py --check build/disconnect.json`. The driver
records the abandoned handler's observed status and duration separately
from the second request's queue delay and time to receive a verified body.

Use `--compare-dispatch` to compare the default pool and compact lane with the same executable, including during a worker sweep. The [measurements and commands](results/2607265/) show why the less general lane remains optional.

On Linux, `--sweep-listeners 1 2 4` measures the [compact listener group](../pkg/endpoint/dispatch/#share-a-work-budget-across-listeners)
with the same total worker and in-flight limits. Combine it with `--compare-dispatch`
to include the regular pool once per configuration. A listener owns a set of
connections for their lifetime. Run several rounds because the kernel's
distribution of those connections varies. Look at server CPU per response
and client CPU saturation alongside throughput and per-path latency.

### Expiry behind a slow handler

Run `BLOOD_THREADS=2 python3 bench/queued_expiry.py BEFORE AFTER --rounds 24 --delay 600`
with two release builds of the catalog. It follows a slow request with
128 requests for the same book, then checks two unrelated requests
before and during cleanup. [The paired results](results/679fc71/) include
a direct comparison of batch limits. [The layer measurements](results/f7c9da8/)
isolate HTTP header construction and the log buffer.
[The combined HTTP run](results/fd08ab9/) checks the same deadlines
with both changes and times blocking and inline routes in one build.

### Saturate one class of requests

```sh
BLOOD_WORKERS=4 BLOOD_MAX_IN_FLIGHT=8 python3 bench/traffic.py \
  --clients 5 --scenarios reservation --rounds 3 --duration-ms 1600 --delay-ms 20 \
  > build/reservation.json
```

Four connections continuously read a delayed JSON record. A fifth connection reads a different record as HTML. Compare `by_path["/books/7"]` in `serve` and `reserved`. The second mode sets `BLOOD_HTML_WORKERS=1` while preserving the total worker and admission counts. Compare JSON throughput and tail latency too. Dedicating one worker to HTML leaves one fewer available for JSON. This scenario requires one more client than workers, at least two workers and enough slots to queue one delayed request.

### Vary the pool size

```sh
BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py --clients 8 --scenarios json slow \
  --sweep-workers 1 2 4 8 16 --rounds 3 --duration-ms 1500 > build/workers.json
```

This option measures only pooled requests. Each sample reports its worker count. The order reverses on alternating rounds. The top-level `workers` is the normal configuration and `worker_counts` lists the requested variants. Every count must fit within the host worker limit and total admission capacity. Start with a range that includes your expected concurrency, then look for the point where more workers add CPU cost without increasing throughput.

### Separate runtime threads from request admission

`BLOOD_WORKERS` controls concurrently executing HTTP handlers. `BLOOD_MAX_IN_FLIGHT` bounds accepted work, including queued jobs and replies awaiting collection. [Blood's runtime](https://github.com/anomalyco/blood/blob/v0.0.25/docs/guide/perf.md) uses `BLOOD_THREADS` to set the runnable task pool width. It can start additional system threads, for example during blocking operations.

```sh
BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32 python3 bench/traffic.py \
  --clients 8 --scenarios json isolation slow --sweep-threads default 1 2 4 8 \
  --duration-ms 1300 --warmup-ms 200 --rounds 4 > build/threads.json
```

`default` removes `BLOOD_THREADS` from the server environment. Otherwise pass positive widths up to 4096. The driver alternates the order of variants and records the requested width in `runtime_threads`. `os_threads_at_end` counts entries in the server's Linux task directory after timing each sample. This includes runtime support threads and is a snapshot, so short-lived peaks may be higher. Use `--sweep-workers` with the same command to vary both limits or `--compare-dispatch` to include the compact lane.

## SQLite readers

Build [Common Shelf](../examples/library/) once. Compare the same executable with a serialized owner and different counts of read tasks and connections.

```sh
blood build library.main -o build/library
python3 tests/library/readers.py build/library --hold-ms 450 --readers 0 1 2 4 --rounds 3
BLOOD_LIBRARY_SPLIT=false python3 tests/library/bench.py build/library --requests 70 --rounds 3
python3 tests/library/saturation.py build/library --compare --hold-ms 450 --rounds 3
python3 tests/library/bench.py build/library --requests 70 --rounds 3
```

[The lock test](../tests/library/readers.py) measures GET latency on a new connection while another SQLite client holds the writer slot. [The throughput driver](../tests/library/bench.py) starts with 16 records on disk. Eight warmed HTTP connections run one update stream, six detail streams and one list stream. Each issues the same count of requests, checking version order, response bodies and tags. The slowest connection determines elapsed time. Each sample uses a fresh database. Both drivers reverse the order of reader counts on alternate rounds.

[The saturation test](../tests/library/saturation.py) races 12 edits with the same version through a shared pool and two reserved groups. Both use two reader connections. Only the reserved setup promises read capacity under this load. Disable the split to isolate the reader-count effect. With defaults the zero-reader case also switches off HTTP reservations.

## Compare upload handling between two releases

On Linux, `BLOOD_THREADS=2 python3 bench/interleave.py BEFORE AFTER`
keeps one or 32 uploads open on the connection carrying health probes.
It checks every completed echo outside the timed interval. The
[measurement notes](results/d5db3b5/) explain the CPU and latency
boundaries, repeated runs and CPU affinity options.

[Worker body admission](results/c7578d3/) measures the allocation cost
of accepting, rolling back and refusing a buffered request. The
[wire suite](../tests/http2/lanes.mjs) covers waiting requests,
cancellation and the shared HTTP/1.1 and HTTP/2 budget.

`python3 bench/body_limits.py BEFORE AFTER --both-early` runs the same
[HTTP/1.1 and HTTP/2 client](../tests/http2/body_cost.mjs) against two
compiled multiplex executables. It checks every reply and requires both
listeners to reject an oversized body before sending Continue. Omit
`--both-early` only when the older binary requests the oversized body,
as in the [original admission experiment](results/2159130/).

Use `python3 bench/body_limits.py build/multiplex build/multiplex --pending`
to measure how much the HTTP/2 listener spends tracking incomplete
uploads. This alternates one executable with the limit off and with a
1 MiB budget. Both runs require early rejection of oversized bodies.
The JSON records `pending_bytes` and the executable hash for each run.
The listener CPU column excludes the client and worker threads. These
requests complete one at a time. To measure many concurrent uploads,
use `python3 bench/interleave.py build/multiplex build/multiplex --pending`.
A 2 MiB limit fits all 32 streams exactly when each has written 64 KiB.
Every trial checks a health response after each round of writes and
verifies each echoed body after the measured interval.
The [two measured series](results/f2f6141/) compare both costs.
The [paired connection test](../tests/http2/pending.mjs) fills the budget,
retries after stream cancellation and disconnect, and checks that
unrelated reads can still run.

To isolate a committed change, run the following in a Linux checkout with
the pinned Blood compiler, Node, OpenSSL and the measured revision's parent.

```sh
python3 bench/body_commits.py "$(git rev-parse 2f5ee70)" > receive.jsonl
```

The [pair driver](body_commits.py) accepts one or two full commit IDs in
the current history. It exports each revision and its first parent to
temporary directories, verifies unchanged dependency locks and uses the
same release build flags for both. Both processes use the current checkout's
client. The driver alternates order for six rounds, checks 19,008 replies
per pair and writes one JSON record per pair. The listener uses two Blood
threads. With at least two available CPUs, the client and listener run on
different logical CPUs. Compare medians and each run's CPU time together.
A shared runner can move the timings considerably.

For a manual run of the full verification suite, the allocation job can
also run this comparison. In **Actions → Verify → Run workflow**, enter
one or two full commit IDs separated by a space in the HTTP/2 field.
Include the chosen changes and their parents within the last 64 commits
of the selected branch. Leave the field empty to skip the comparison.
CI uses `--split` to log each run on a separate line alongside the
commit ID after the summary for that pair.
Timing is informational. Incorrect responses or byte counts fail the job.

</details>
