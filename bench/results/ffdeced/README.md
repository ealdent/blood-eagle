# SQLite cleanup as retry history grows

A caller can pass an idempotency key with a [book creation](../../../examples/library/#retry-a-create-after-losing-the-response). The server records the new book ID in the same transaction. A retry can recover the result even if the caller lost the first reply. Each new claim also removes up to eight expired receipts.

[Earlier measurements](../c961e18/) showed that claims got slower as history grew even when nothing expired. SQLite now finds expired keys using the existing expiration index, then deletes each by primary key. In the measured change, both steps run under the same immediate writer transaction. They use the same namespace and expiry cutoff. PostgreSQL keeps the combined statement.

**Across 24 paired SQLite blocks, the median reduction in p50 for a new claim was 81%.** All 24 were faster (51–87%). There was no consistent improvement for replays. With a small table and no expired records the new p95 was higher in the fixed-size test. A separate statement for each expired key adds work. The [API](../../../pkg/repo/transactions/#retry-a-database-write) lets applications choose their cleanup budget, including zero.

## Time by starting population

Each cell uses 128 measurements from four fresh databases. Each started with the indicated number of live and expired keys, plus an expired key in another namespace. Each run added 32 new keyed books. With 256 expired keys the server had eight available for every create. All live records and the other namespace survived. Final counts and SQLite integrity checks passed on each database.

| Live | Expired | Old p50 / p95 ms | New p50 / p95 ms | Old / new maximum ms |
| ---: | ---: | ---: | ---: | ---: |
| 64 | 0 | 0.70 / 1.33 | 0.59 / 1.81 | 3.00 / 4.30 |
| 64 | 256 | 1.21 / 2.98 | 0.78 / 1.58 | 4.75 / 7.87 |
| 2,048 | 0 | 4.61 / 7.45 | 0.61 / 2.21 | 16.36 / 4.59 |
| 2,048 | 256 | 5.03 / 12.99 | 0.85 / 2.03 | 53.34 / 11.50 |
| 8,192 | 0 | 15.30 / 19.70 | 0.58 / 1.76 | 35.32 / 22.02 |
| 8,192 | 256 | 16.54 / 28.49 | 0.89 / 1.31 | 58.03 / 22.51 |

These are nearest-rank percentiles of pooled request times. Outliers remain. Each run uses a separate file, one persistent HTTP/1.1 connection and one request outstanding. The results do not measure capacity under contention.

## Time by operation

Starting with 300 live receipts, each of six rounds adds 300 ordinary books and 300 keyed books, and replays the previous 300 keys. All six orders are used once per run. The [driver](../../../tests/library/receipts.py) checks response fields, IDs, replay markers, and final row counts. The first and last SQLite keyed blocks had median p50s of 1.52 and 4.43 ms before, versus 0.58 and 0.68 ms after. The table uses medians of the per-block percentiles. Rates use the median of the per-block counts divided by summed request durations.

| Database | Operation | Old p50 / p95 µs | New p50 / p95 µs | Old / new requests/s |
| --- | --- | ---: | ---: | ---: |
| SQLite | Ordinary | 430 / 819 | 337 / 739 | 2,010 / 2,353 |
| SQLite | First claim | 2,987 / 5,128 | 579 / 1,177 | 307 / 1,347 |
| SQLite | Replay | 416 / 896 | 406 / 859 | 2,011 / 2,005 |
| PostgreSQL | Ordinary | 1,042 / 2,249 | 1,006 / 1,965 | 817 / 842 |
| PostgreSQL | First claim | 1,584 / 3,457 | 1,452 / 3,046 | 525 / 573 |
| PostgreSQL | Replay | 1,406 / 2,721 | 1,275 / 2,998 | 599 / 602 |

The ordinary, replay and PostgreSQL paths were unchanged. Their paired p50 changes went in both directions. These controls illustrate variation between runs. Avoid attributing their differences to the SQLite change.

## Cost inside the database

The [Blood fixture](../../receipts/) executes each statement 40 times in a single in-memory SQLite transaction, with all keys live. These are medians of three means in microseconds, excluding setup, rollback and disk commits. The combined delete returned zero affected rows at every size. The new selection also returned zero rows. The growing cost was in the combined statement. A bound on affected rows alone did not keep its runtime small.

| Live keys | Finish claim | Insert claim | Combined delete | Find expired keys |
| ---: | ---: | ---: | ---: | ---: |
| 64 | 11.68 | 14.75 | 297.09 | 10.09 |
| 512 | 10.12 | 11.59 | 1,075.91 | 8.96 |
| 2,048 | 11.83 | 40.53 | 5,683.24 | 14.56 |
| 8,192 | 23.16 | 19.27 | 25,085.93 | 9.34 |

## Reproduce

The two Blood 0.0.24 release executables used the same focused Common Shelf workspace. Start at 9087056, take `examples/library`, `pkg/controller/header.blood` and `pkg/repo/transactions` from c961e18, then change only `pkg/repo/transactions/receipts.blood` to ffdeced for the second build. This holds concurrent work on PubSub and sockets fixed. The workspace was limited to the example, its dependencies and `secure`. Use the 90afd97 driver for both binaries and the 10d99bb statement fixture.

The server and driver shared Linux with a four CPU quota on a Xeon Platinum 8573C. No other builds or benchmarks ran concurrently. PostgreSQL 17.12 used disposable local clusters. Run as an unprivileged user with `PG_BINDIR` pointing to PostgreSQL's server tools. Export `BLOOD_THREADS=4 BLOOD_RT_LOCKDEP=strict` and build each variant with `blood build library.main -o build/NAME`, using `library` for the old version and `indexed` for the new one.

```sh
set -eu
export BLOOD_THREADS=4 BLOOD_RT_LOCKDEP=strict
for i in 1 2 3 4; do
    case "$i" in
        1|3) order="library indexed" ;;
        2|4) order="indexed library" ;;
    esac
    case "$i" in
        1|4) flag="" ;;
        2|3) flag="--sqlite-only" ;;
    esac
    for name in $order; do
        python3 tests/library/receipts.py "build/$name" --count 300 --sweep $flag > "build/$name-$i.json"
    done
done
blood build receiptbench.main -o build/statements
for i in 1 2 3; do build/statements > "build/queries-$i.txt"; done
```

From the repository root, run `python3 bench/raw.py fetch` to restore the [archived samples](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ffdeced).
Then run `python3 bench/results/ffdeced/summarize.py` to verify the recorded executable digests, request counts and order, recompute the fixed-size percentiles and summarize the statements. The JSON files cover 43,200 SQLite and 21,600 PostgreSQL mixed requests plus 1,536 SQLite cleanup requests, totaling **66,336 timed HTTP requests**. Warmups and migrations are excluded.
