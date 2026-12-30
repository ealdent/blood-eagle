# Run the same small app on Blood Eagle and Phoenix

[Interactive report](https://ealdent.github.io/blood-eagle/) · [Verify saved results](../report/README.md) · [Analysis](../results/phoenix-2d9710d/) · [PostgreSQL measurements](../results/phoenix-2d9710d/postgres/tables.md) · [Original measurements](../results/phoenix-2d9710d/tables.md)

For matched PostgreSQL pools, pure reads and updates, and concurrent mixes,
use the [shared database runner](postgres/README.md). The commands below
reproduce the original comparison, including the two in-memory SQLite stores.

These two loopback-only apps expose a book catalog, a quote calculator, a binary
echo and a chat room on one port. The [Blood app](eagle/main.blood) uses the
framework in this checkout. The [Elixir app](phoenix/lib/application.ex) uses
Phoenix with Bandit. The external Go client and Python supervisor add no
dependencies to Blood Eagle.

Keep local runs under `build/`. The [published samples](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/phoenix-2d9710d)
live in the public `blood-eagle-benchmarks` repository. [Updating the data revision](../raw.md)
on the framework’s `main` branch triggers an
[automatic report rebuild](../report/README.md#automatic-publishing).

## Measured framework

The recorded revision `2d9710d` predates the public Git history. To benchmark
the current framework, go straight to [Build](#build). For the measured
framework, start in a separate worktree at the [public base](https://github.com/ealdent/blood-eagle/commit/9a41e87b78532e8fd3802e42b2ecfb2e76ab3ac7)
and bring over the comparison suite.

```sh
git worktree add --detach ../eagle-replay 9a41e87b78532e8fd3802e42b2ecfb2e76ab3ac7
git -C ../eagle-replay restore --source="$(git rev-parse HEAD)" --staged --worktree -- bench/compare
cd ../eagle-replay
```

If you extracted the report’s source ZIP into that public base, start here.
In the disposable checkout, restore the original Blood package sources
and workspace manifest before building. Keep the staged changes in place
so the variant build scripts see the measured file list.

```sh
gzip -dc bench/compare/baseline/framework.patch.gz | git apply --index
cp bench/compare/baseline/workspace.blood.txt workspace.blood
```

## Build

Use Linux with cgroup v2 at `/sys/fs/cgroup`, a readable `/proc`, `taskset`,
Git, Blood 0.0.25, Clang 16+, Go 1.24.4+, Python 3.10+, Elixir 1.18.3 with Erlang/OTP
27, Hex, Rebar3, Erlang development headers, a C compiler and Make. Exqlite
builds its bundled SQLite from source. Run these commands from the repository
root. A clean checkout at the revision containing this suite is sufficient.

```sh
mkdir -p build
blood pkg fetch
blood check --frozen bench/compare/eagle
blood build compareapp.main --release --frozen -o build/compareapp
(
  cd bench/compare/phoenix
  unset EXQLITE_USE_SYSTEM
  export MIX_ENV=prod
  mix deps.get --only prod --check-locked
  mix release --overwrite
)
(
  cd bench/compare/load
  go mod verify
  go build -o ../../../build/compare-load .
)
```

## Run

Stop other builds and load tests. Use `lscpu -e` and `taskset -pc $$` to choose
available logical CPUs. Keep the sets separate. Give the server and generator
enough CPU quota to run simultaneously. The supervisor uses spare CPUs when
available. The settings below match the recorded run.

```sh
python3 bench/compare/run.py --server-cpus 2,4 --driver-cpus 0,1 > build/paired.jsonl
python3 bench/compare/summarize.py build/paired.jsonl --check-source > build/tables.md
python3 bench/compare/summarize.py build/paired.jsonl --csv > build/summary.csv
```

For a smoke test, append `--rounds 1 --warmup 55 --duration 120` to the runner
arguments. To focus on one area use, for example, `--cases lookup read bump`.
Use both servers for analysis. A run with `--servers eagle` is useful only for
debugging. Raising `--duration` also increases memory for client-side timestamps.
Both apps cap a connection at one million HTTP requests, including warm-up.
The supervisor never retries a failed operation. It exits on a bad status,
body, delivery, timeout or unexpected disconnect. The summarizer rejects
partial runs and verifies pairing, count, percentile and framing invariants.
`--check-source` also checks the source hashes against the checkout.

The first line of the JSON Lines file holds the matrix, CPU sets, host details,
base Git revision and SHA-256 digests. Each subsequent line holds one run.
The CSV has one row per workload, group and server. `all` is the whole run,
`scheduled` is a second clock on the same paced requests, and `health` and
`wait` split the mixed run. Only sum counts for `all`. Fields ending in
`_ns`, `_ms` and `_us` are nanoseconds, milliseconds and microseconds.
The raw rows include maximum latency and process memory before and after
warm-up. The samples retain summary statistics only. Individual request traces stay out of the output.

## What the client checks

| Case | Request and expected behavior |
| --- | --- |
| health | `GET /health` returns two bytes, `ok`. Only this route runs inline on Blood Eagle. |
| lookup | `GET /api/books/42` parses the ID, looks up a title in code and encodes a JSON object. |
| missing | Alternate `/api/books/bad` and `/api/books/99`, expecting 400 and 404 with distinct errors. |
| html | `GET /books/42` renders 20 list items. Each escapes the title containing an ampersand and angle brackets. Compare all 846 bytes. |
| quote | `POST /api/quote` parses an item with embedded quotes, quantity and price. Three requests multiply 3 by 499 and one rejects quantity 0 with 422 in each four-request cycle. |
| echo | `POST /echo` returns 65,536 binary bytes in order. Each byte value appears 256 times. |
| read | `GET /db/books/42` binds an ID to a SQL SELECT. The JSON equals the lookup response. |
| bump | `POST /db/books/42/bump` increments a stored version with UPDATE RETURNING. Across all clients the version set must be exactly 1 through the number of warm and timed operations. |
| wait | `GET /wait/42` requests a 5 ms sleep before the in-code lookup. |
| isolation | One continuous health probe competes with 32 waiting connections. Report the two paths separately. |
| paced | All 16 connections schedule one lookup every 2 ms. A late client catches up on its original schedule. |
| heartbeat | Independent Phoenix Socket v2 heartbeats check matching references and successful replies. |
| fanout | Join `room:books` over WebSocket. Time one publication through its private reply and every copy of the numbered message, including the sender. |
| idle | Join 512 sockets, hold one second, sample memory, verify a full broadcast, close all clients and sample again after one second. |

The [HTTP fixtures](load/http.go) require HTTP/1.1, a matching status and media
type, a single Content-Length and the expected bytes. The [WebSocket checks](load/websocket.go)
use masked frames, no compression and one publisher. The sender may receive the
acknowledgement on either side of its own event. The driver then drains peers
in order, so time to finish includes client work.

The [Blood database owner](eagle/database.blood) and the [Elixir GenServer](phoenix/lib/store.ex)
each serialize operations on one in-memory connection. Both start with the same
two books and version zero, with statement reuse disabled. The [SQL adapter](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/sql/sqlite)
uses [bsqlite](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/bsqlite)
on Blood. The Phoenix app uses [Exqlite](https://hex.pm/packages/exqlite/0.44.0)
directly. These fixtures deliberately exercise one hot row without disk,
an ORM or a database network hop.

## Sampling boundaries

[run.py](run.py) starts fresh processes for each cell. The workload order
is shuffled reproducibly. The two servers run back to back, switching which
runs first in each round. The client opens connections and warms them for
350 ms. The [driver](load/main.go) times through the last complete response
after a 1,250 ms submission window, including full client validation. Each
connection normally waits for its last response before sending again. The
paced case has a fixed count and starts its last burst before the end of
the window. Its elapsed rate can be slightly above or below the target.

The supervisor reads Linux process CPU clocks while the driver is stopped
at the measurement boundaries, before sorting latency samples. This includes
all threads of each main process. RSS comes from `smaps_rollup`, and VmHWM
from `status`. RSS includes runtime and shared pages. Kernel socket memory
and separate helper processes are outside that boundary. Client TCP byte
counters exclude connection setup, warm-up, retransmission and lower-layer
headers. WebSocket setup has separate counters.

The timed work uses the same two assigned logical CPUs per server. Blood
uses two runtime threads plus the bounded HTTP worker pool and support
threads. The Phoenix release uses two normal Erlang schedulers with
distribution disabled. Defaults otherwise apply. Routing, scheduling,
buffer ownership, serializers, request IDs, response headers, runtime and
database engine all contribute to the results. Use these numbers to choose
what to measure in a real application.

## Repeat the wait test with a larger pool

After the main run, use Bash and GNU tar to create a separate build under
`build/`. [workers.sh](workers.sh) changes just the worker count from 32 to
64, keeps the 128-slot admission budget, and reuses the same Phoenix release
and load generator. The runner still uses two CPUs per process. The variant's
source hash is intentionally different from the main checkout.

```sh
bash bench/compare/workers.sh --server-cpus 2,4 --driver-cpus 0,1 > build/workers.jsonl
python3 bench/compare/summarize.py build/workers.jsonl > build/workers.md
```

## Trace resident memory during the echo

[retention.py](retention.py) uses the original builds, pinning and 350 ms
warm-up. It holds 16 connections busy for 20 seconds, samples RSS about once
a second, then measures again one second after the clients leave. Each server
runs twice in reversed order. The extra sampling can affect throughput.
Keep these traces separate from the speed comparison.

```sh
python3 -B bench/compare/retention.py --server-cpus 2,4 --driver-cpus 0,1 > build/retention.jsonl
```
