# Named write transactions

Build a short list of typed database commands before acquiring a write lock. A [plan](plan.blood) preserves the application order. The [runner](write.blood) starts one immediate transaction, carries a typed result from one operation to the next and commits once. The caller chooses the `sql.Db` implementation. Only the tests require the SQLite driver.

Use this API when naming and composing operations helps the application handle errors. For a fixed code block [Blood's transaction helpers](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/tx.blood) are shorter.

## Follow one write

[The runnable test](write_tests.blood) inserts a book, verifies the uncommitted row and records its generated ID in an audit table. The application declares an enum for commands, a record for intermediate values and a domain error type.

```blood
let plan = transactions.Multi.new<OperationKind>(3)
plan.add("create", .Insert("First"))?
plan.add("verify", .Verify)?
plan.add("audit", .Record)?
let result = plan.write<OperationKind, Saved, Error>(Saved {}, { tx, cmd, prior =>
    try execute(tx, cmd, prior)
})
```

All queries belonging to a step must use the transaction. Bind the database inside the callback for existing functions that need `sql.Db`.

```blood
priv fn execute(tx: transactions.Context, cmd: OperationKind, prior: Saved)
    -> Saved needs { sql.Db } fails { Error } {
    let saved = prior.clone()
    provide { sql.InTx(tx.id()) } { apply_command(cmd, mut saved)? }
    saved
}
```

The callback receives a borrowed context, the command and a view of the preceding result. Return an owned result or error. Keep the transaction ID inside this scope. Queries outside the rebinding can block behind the writer or run in another transaction.

## Inspect and compose

- Supply the maximum operation count at construction. Use stable, unique application labels of at most 128 bytes. Never use private data for a label.
- `steps()` exposes the ordered commands. `index(name)` gives the zero-based position, if present.
- `append` checks the complete extension before changing the destination. A duplicate or over-budget extension adds nothing.
- An empty plan returns the initial state without using storage. A plan can be run again. Decide whether repeating the commands is safe before doing so.

## Interpret the outcome

| Outcome | Database behavior |
| --- | --- |
| Success | All operations and the commit succeeded. The caller receives the accumulated result. |
| `Begin` | The driver could not start a transaction. No step ran. |
| `Step` | The named step returned an application error. No later step ran. Rollback was attempted. |
| `Commit` | All operations completed, then the driver rejected or lost confirmation of the commit. Rollback was attempted. |

A nonempty `rollback_error` accompanies the primary cause when cleanup also failed. Check persisted state after uncertain outcomes. Keep external side effects out of a write plan. Store a durable intent in the same transaction if another worker must act after commit. For a [repository queue](../README.md), send the complete command to one owner and run the plan there.

Run `blood test pkg/repo/transactions --engine native` to check construction, visibility between steps, rollback on domain and database failures, and simulated driver failures.

## Retry a database write

Use [`once`](receipts.blood) when a client can lose a successful reply and
submit the same operation again. Add `transactions.RECEIPTS` and
`transactions.RECEIPT_EXPIRY` as separate SQL migrations in the application's
existing migration history. One creates the shared `eagle_receipts` table
and the next adds its expiration index.

Build a key from an application-chosen namespace and a client token. Each
must be 1 to 128 ASCII letters, digits, dots, underscores or hyphens.
In a private application, authorize the caller first and partition the
namespace by operation and owner. Check that the two requests mean the
same thing even if the client supplied the same key.

```blood
let key = transactions.receipt_key("shelf.create.v1", token) ?? fail Error.InvalidKey
let keep = transactions.Retention { now: seconds, seconds: 86400, sweep: 8 }
let result = transactions.once<Book, Error>(key, keep,
    { tx => save_reference(tx, draft) },
    { tx, saved => current_reference(tx, saved, draft) },
)
```

The first callback returns `Result<(Book, str), Error>`. Bind
`sql.InTx(tx.id())` inside the callback. Perform the write and return the
application result with a compact reference such as the created ID. The
reference must contain 1 to 4,096 UTF-8 bytes without NUL. A failed write
or invalid reference rolls back the operation and reservation together.
A lost commit acknowledgement still leaves the outcome uncertain.

A retry before expiration runs only the second callback, in a new
transaction. It receives the saved reference. Bind the transaction again,
check the original operation against the new input and return
`Result<Book, Error>`. A successful `Receipt<Book>` contains `value` and
`replayed`. A rejected replay keeps the old receipt intact. The library
never compares the application payload. If reading a reference cannot
recover the necessary information, choose a different record format or
store the original response in an application table.

Use nonnegative Unix seconds for `now`, a positive duration and a consistent
clock across writers. The duration starts at the supplied time, before the
write. Replaying never extends it. Each new claim may remove up to
`sweep` expired rows from the same namespace (0 to 256, default 0).
After expiration the key may identify another write, even if no cleanup
has run. Schedule cleanup separately for idle namespaces and size storage
for the number of distinct keys admitted during the window. A sweep limits
work per transaction and places no fixed cap on retained data.

SQLite finds expired keys in index order and deletes each by primary key
inside the same immediate transaction. The [combined delete grew slower](../../../bench/results/ffdeced/)
as the live history grew, even when no keys had expired. PostgreSQL retains
the single bounded deletion statement.

SQLite serializes writers. PostgreSQL writers contend on the shared key
using one conditional upsert. A waiting writer still occupies its database
connection. Use the database's lock and statement deadlines. Keep external
effects outside both callbacks. This protects operations performed through
the transaction, including durable work enqueued in that same database.

Run `blood test pkg/repo/transactions --engine native` for rollback,
expiry, namespace separation and bounded cleanup.
