# How much does one trip through the editor cost?

With 20 rows, opening a record, editing it, cancelling and returning to
the list took an average of 31,283 application bytes as separate documents,
3,883 with enhanced HTTP and 4,028 with LiveSocket. These include both
directions. For a reader who leaves after that first trip, the four plain
GETs plus the initial list still cost fewer bytes than either scripted path.
A connection can also notify the page about someone else's write. See the
[separate write and idle measurements](README.md#refreshing-a-pulse-page-after-another-client-writes).

| Rows and raw observations | Client | Initial load, bytes | Mean bytes per trip | Median trip, ms |
| --- | --- | ---: | ---: | ---: |
| [1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-history-1-25.json) | Documents | 2,379 | 11,368 | 894 |
| 1 | HTTP | 34,190 | 3,871 | 216 |
| 1 | LiveSocket | 305,659 | 4,019 | 217 |
| [20](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-history-20-25.json) | Documents | 7,355 | 31,283 | 1,358 |
| 20 | HTTP | 39,166 | 3,883 | 358 |
| 20 | LiveSocket | 319,333 | 4,028 | 377 |
| [40](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/generator/results/pulse-history-40-25.json) | Documents | 12,635 | 52,407 | 1,507 |
| 40 | HTTP | 44,446 | 3,888 | 353 |
| 40 | LiveSocket | 333,813 | 4,032 | 428 |

The native anchors fetch documents that include the list. Both scripted
paths retain unchanged rows. HTTP exchanges one event and response for
each panel change. The published client exchanges a patch and a reply.
No path fetched another script during the trips. Here the larger list
mostly affects the initial page for either scripted path.

## What the browser measured

One generated workspace serves two collections from a fresh SQLite
database. Both use `gen.pulse --javascript --forms --pages --push` with
a title and optional body. Books provide both document and HTTP paths
in separate Chromium contexts. The document context has scripting
disabled. Notes add `--phoenix` with Phoenix 1.8.19 and LiveView 1.2.0.
All three start with an empty browser cache and identical row contents.

The [driver](history.mjs) checks every destination, title, body, edit
value, final row count and transport message count. The [runner](history.py)
compares both JSON collections before and after. Two warmup trips per
reader precede twelve measured trips. All six reader orders occur twice
and the readers take turns visiting the same row. Each trip times four
programmatic link clicks from invocation until Playwright observes the
destination URL and visible panel. Assertions between clicks are excluded.
These single-host timings include browser automation, local scheduling
and concurrent compilation on the machine. They give no basis for a
speed ranking between the scripted clients.

Byte totals count decoded HTTP document, script and event bodies, event
request bodies and WebSocket application payloads. They exclude headers,
framing, handshake overhead and Phoenix heartbeats. Initial loads include
scripts and the initial exchange. Independent periodic refreshes have
their own counters and contributed zero bytes in these runs. Caching
scripts or compressing transfers could change the comparison substantially.

## Repeat

Build the CLI at the bookmarkable panel change
or later. The recorded build used the Pulse templates from
`ddfca48e`, a local mirror of the pinned framework revision below,
Blood 0.0.25, two runtime threads and four HTTP workers. The runner
installs the app's pinned client and builds a development binary.
Chromium, Node and npm are needed on the benchmark machine.

```sh
blood build --frozen eagle.main --dev -o build/eagle
npm --prefix examples/client ci --ignore-scripts --no-audit --no-fund
export CHROMIUM_PATH="$(command -v chromium)"
for rows in 1 20 40
do
  BLOOD_THREADS=2 python3 bench/generator/history.py build/eagle \
    --rev c6036926bb1bb398c52774673a4ec08bb6894829 \
    --rows "$rows" --rounds 12 > "build/history-$rows.json"
done
```
