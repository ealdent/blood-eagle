# Recovering a create after a lost reply

[Common Shelf](../../../examples/library/#retry-a-create-after-losing-the-response) accepts an optional application key when creating a book. An ordinary create inserts one record. A first keyed create also reserves the key, sweeps up to eight expired records, saves the book ID and commits the transaction. A replay reads the stored ID and checks the original book and version. Both keyed paths have a bounded reply wait and return the original 201 when successful.

[The follow-up](../ffdeced/) times the individual SQLite statements and compares the revised cleanup against this baseline as history grows.

## Cost on an idle database

The [driver](../../../tests/library/receipts.py) talks to a real HTTP/1.1 server over one persistent loopback connection. It compares 300 ordinary creates, 300 keyed creates and 300 valid replays in each of six rounds using all six possible orders once. Each replay block uses the previous round's keyed records, so the benchmark revisits 300 different books. It verifies the body, ETag, Location, replay marker, uniqueness of generated IDs and the final book and receipt counts. Each adapter starts empty, seeds 300 receipts and warms ten ordinary creates and ten replays before timing. No keys expire during this experiment.

The [raw block summaries](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c961e18/creates.json) cover **10,800 timed requests**. Each entry below is a median across six blocks. The latency columns use within-block nearest-rank percentiles. The rate divides the count by summed measured durations per block. Times include client JSON work and response checks, with one request outstanding. No other builds or load tests ran during collection.

| Storage | Operation | Median µs | p95 µs | p99 µs | Requests/s |
| --- | --- | ---: | ---: | ---: | ---: |
| SQLite | Ordinary | 357 | 582 | 871 | 2,483 |
| SQLite | First keyed create | 2,666 | 3,447 | 4,945 | 366 |
| SQLite | Replay | 447 | 828 | 3,394 | 1,528 |
| PostgreSQL | Ordinary | 928 | 1,740 | 3,148 | 966 |
| PostgreSQL | First keyed create | 1,406 | 3,155 | 6,951 | 601 |
| PostgreSQL | Replay | 1,248 | 2,415 | 4,107 | 715 |

PostgreSQL's median paired increase in within-run p50 was 50% on a new claim and 36% on a replay. Even successful replays need a transaction and a read. Use the key where retrying an ambiguous create matters. An ordinary create avoids this additional work.

**SQLite's first claim slowed as the table grew.** Its block p50 rose from 1.25 to 3.81 ms while ordinary and repeated requests had block medians below 0.55 ms. With no expired records, new claims still attempted a bounded deletion. A limit on deleted rows alone does not bound the work of locating them. The aggregate SQLite number depends on the starting size and request count. It is a baseline for changing the query.

## Waits, duplicates and restarts

The [PostgreSQL driver](../../../tests/library/postgres.py) separately checked a table lock exceeding the 2.5 s HTTP wait using longer database deadlines. The first caller got 504 with an unknown outcome. A second caller withdrew its queued write before it began and got 503. An independent reader could see neither insertion nor receipt before release. After the queue drained, only the first write had persisted. A new server replayed its result, then inserted the other record on retry. Two listeners with a pair of writers each also raced eight copies of one request. One inserted and seven replayed the same result.

This distinguishes safe retries from increased database capacity. A running write still holds a writer after a caller times out. The receipt uses disk space and protects a key for a limited window. The application retains an ID, so a later change or deletion returns 409.

## Reproduce

The measured source is c961e18. We built a release in a workspace limited to the library example and its dependencies with Blood 0.0.24. The database fixture used PostgreSQL 17.12. Server and client shared Linux on a Xeon Platinum 8573C with a four CPU quota. The server had one reader and one writer, with four Blood runtime threads. Use an unprivileged account and point `PG_BINDIR` to PostgreSQL's server tools if needed.

```sh
mkdir -p build
blood pkg fetch --frozen
export BLOOD_THREADS=4 BLOOD_RT_LOCKDEP=strict
blood build library.main -o build/library
python3 tests/library/receipts.py build/library --count 300 > build/creates.json
python3 tests/library/listener.py build/library
python3 tests/library/postgres.py build/library
```

From the repository root, run `python3 bench/raw.py fetch` to restore the archived samples.
`python3 bench/results/c961e18/summarize.py` checks the recorded counts, order, percentiles and rates.
