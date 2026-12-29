# SQLite receipt statements

This small Blood executable separates locating expired receipts from writing the receipt and completing a book request. It uses the same [migrations](../../pkg/repo/transactions/receipts.blood) as Common Shelf.

```sh
mkdir -p build
blood pkg fetch && git diff --exit-code package.lock
blood build receiptbench.main -o build/statements
build/statements
```

Each line is a population, a statement and the mean nanoseconds per execution over 40 attempts. All records are live. One immediate transaction per case is rolled back after timing. Setup, rollback and disk commits are excluded. An unexpected result count or SQL error fails the run.

| Statement | Purpose | Expected result per attempt |
| --- | --- | --- |
| `update` | Fill an existing receipt by namespace and token | One changed row |
| `sweep` | Delete expired records using a bounded subquery | Zero changes |
| `select` | Find up to eight expired keys in index order | Zero results |
| `insert` | Claim a new key | One changed row |

The current SQLite path uses the bounded selection followed by primary-key deletes when it finds expired records. PostgreSQL keeps the combined statement. The [listener test](../../tests/library/receipts.py) measures the full path with both live and expired data.

```sh
blood build library.main -o build/library
python3 tests/library/receipts.py build/library --count 300 --sweep --sqlite-only
```
