# Common Shelf

This local library keeps books in SQLite or PostgreSQL across server restarts. Anyone who can reach it can read or change every book. Use test data. The browser uses a non-Secure cookie for loopback HTTP. The JSON API accepts no session credentials.

## Start the application

From the repository root with Blood 0.0.25 installed, run

```sh
mkdir -p build
blood pkg fetch
blood build library.main --dev -o build/library
build/library migrate
build/library serve
```

Open [the shelf](http://127.0.0.1:4111/books). Start a second tab, edit the same book in both, and save each version. The second submission returns 409. Use the browser's Back button to recover the draft or reload the record before editing again. No script is required.

Startup runs pending migrations before accepting traffic. The `migrate` command runs them and exits. The first build compiles Blood's [SQLite implementation](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/bsqlite). No native database driver is needed.

| Setting | Default | Purpose |
| --- | --- | --- |
| `BLOOD_LIBRARY_PATH` | `build/library.sqlite3` | Path to the SQLite file. Its parent directory must exist. |
| `BLOOD_LIBRARY_POSTGRES` | Unset | Optional PostgreSQL URL. Leave `BLOOD_LIBRARY_PATH` unset to use this. |
| `BLOOD_LIBRARY_READERS` | `2` | Read tasks and additional database connections, 0 to 8. Zero sends reads to the write queue. |
| `BLOOD_LIBRARY_WRITERS` | `1` | Write tasks, 1 to 8 for PostgreSQL. SQLite accepts only 1. |
| `BLOOD_LIBRARY_PER_BOOK` | `0` | Optional admission cap for a single book, 1 to 7. Requires split pools, at least two PostgreSQL writers and three HTTP workers. |
| `BLOOD_LIBRARY_SPLIT` | `true` with separate readers and at least two HTTP workers | Reserve part of the HTTP worker budget for writes. Set to `false` to share one queue. |
| `BLOOD_PORT` | `4111` | Loopback listener port, 1 to 65535 |
| `BLOOD_PUBLIC_ORIGIN` | `http://127.0.0.1:<port>` | Origin accepted on form submission |
| `BLOOD_SESSION_KEY` | Fresh random key at startup | At least 32 random bytes encoded as unpadded URL-safe base64. Supply a private, stable key to keep cookies valid after restarts. |

## Release HTTP workers when readers disconnect

Run `build/library linked` for the same routes with
[linked HTTP workers](../../pkg/endpoint/LINKS.md). The ordinary
`serve` path keeps its single timed wait per read. Both use the same
application service, schema and SQL owners.

A GET or HEAD carries a client identity into the request's repository
layer. The layer checks the remaining 2.5 second budget before
submitting a read and at most every 10 ms of waiting, subject to
scheduling. A ready reply wakes the worker immediately. If the client
leaves, the wait ends and a queued command can be withdrawn before
an owner claims it. The observer records `storage.abandoned` and
status 499 for a disconnected read that would have returned 503.
An already running SQL statement can finish later. Database timeouts
still matter. A disconnected write remains eligible to run and
ordinary idempotency and version checks still apply.

```sh
python3 tests/library/linked.py build/library
PG_BINDIR="$(pg_config --bindir)" python3 tests/library/linked.py build/library --postgres
```

The [test](../../tests/library/linked.py) exercises a single SQLite
queue and separate readers. With PostgreSQL it holds the table,
confirms the database is waiting, closes the reader and verifies
the HTTP worker finishes before the database lock is released.
A separate row lock proves an update still commits once after the
caller disconnects. The test uses a disposable local cluster.

## Inspect and exercise the JSON API

```sh
build/library routes
build/library inspect PATCH /api/books/1
build/library openapi
curl -i -H 'Content-Type: application/json' \
  -d '{"title":"The Sea","author":"L. Chen","year":2018}' \
  http://127.0.0.1:4111/api/books
```

The create response includes the book, a Location and a quoted ETag. Use that location and tag in subsequent requests. On a new database, the first update looks like this.

```sh
curl -i -X PATCH -H 'Content-Type: application/json' \
  -H 'If-Match: "book-1-1"' -d '{"year":2019}' \
  http://127.0.0.1:4111/api/books/1
```

PATCH preserves omitted fields. PUT replaces all fields. Either operation and DELETE require the current strong tag in an `If-Match` list. Missing tags and a lone wildcard return 428. A weak or stale tag alone returns 412. GET accepts weak comparisons in `If-None-Match` and returns 304 with the current ETag on a match. Repeated fields combine in order. Invalid tag syntax returns 400. The [controller](../../pkg/controller/preconditions.blood) evaluates `If-Match` first. The database still checks the version when it saves.

## Retry a create after losing the response

The optional `Idempotency-Key` applies to `POST /api/books`. A client
chooses a fresh opaque token for one create and keeps it for retries.
Use 1 to 128 ASCII letters, digits, dots, hyphens or underscores. One
pair of surrounding double quotes is allowed. Repeated header lines or
invalid syntax return 400. Values longer than 130 bytes return 413.
Input validation runs before any receipt is claimed.

```sh
for attempt in 1 2; do
  curl -i -H 'Content-Type: application/json' -H 'Idempotency-Key: reader-12-book-9' \
    -d '{"title":"Beneath the ice","author":"Lake","year":2025}' \
    http://127.0.0.1:4111/api/books
done
```

Both requests return 201 with the same book, Location and ETag. The second
also has `Idempotency-Replayed: true`. The [repository](repository.blood)
submits the validated draft and key to a write task. The [create operation](creation.blood)
uses a [transaction receipt](../../pkg/repo/transactions/#retry-a-database-write)
to save the ID alongside the insertion. An existing receipt can recover
the version-one book when the normalized fields match. A different draft,
an edited book or a deleted book returns 409. A receipt keeps only an ID
and the supplied key with its namespace and expiry. Never put private
content in a token. This public example shares a namespace across clients.
Private applications need an ownership boundary as well as authorization.

The HTTP worker waits up to 2.5 seconds for a reply after admission.

| Outcome | Client behavior |
| --- | --- |
| 503 with `X-Command-Outcome: not-started` | The caller withdrew the command before execution. The client can retry with the same key. |
| 504 with `X-Command-Outcome: unconfirmed` | A worker claimed the command or lost commit confirmation. Retry with the same key and input to recover the result. |
| Other 503 or lost connection | The client may not know what happened. Use the same key and input. |
| 409 | Inspect the existing operation and stored state before deciding to create another book. |

The 24-hour window begins when the write task takes the command. A
retry does not extend it. After expiry the same key can create a new
book. Each new keyed write removes up to eight expired receipts from the
same namespace. Dormant records remain until cleanup runs. The two new
migrations create the receipt table and index even if clients never use
the header. Unkeyed creates still perform one ordinary insert.

The [database tests](../../tests/library/postgres.py) race writers on
two listeners and hold an insert past the HTTP deadline. They check the
reply, start another process and confirm that retrying the key returns
the single committed book.

## Use the API description

Run `build/library openapi > build/shelf.json` to export the route table as OpenAPI 3.1. The JSON routes declare request and response bodies, including the array of author summaries, the page cursor, validation errors and batch size. A client can follow a create response's `Location`, use the returned `ETag` for a later edit and distinguish a stale version from validation and capacity failures. A missing or invalid condition can fail before field validation. A batch uses per-row versions and returns 409 for a stale row.

The [route table](routes.blood) supplies operation details. The [export declarations](contracts.blood) add models and status-specific headers when the CLI builds the document. Status codes with no declared model describe the outcome without specifying the error body. HTML routes keep their generic responses. The [listener suite](../../tests/library/listener.py) checks the API declarations against actual reads, edits, omissions, headers and empty responses on both databases. Run it after changing the wire format.

## Compare authors across the filtered collection

Use **View authors for these filters** on any page of books, or open [the author summary](http://127.0.0.1:4111/authors). The link carries the author and year range. It drops the page cursor and book sort order so the report counts the complete selection. Each author links back to the corresponding books.

```sh
curl 'http://127.0.0.1:4111/api/authors?from=2000&to=2025&limit=10'
build/library inspect GET /api/authors
```

Both `GET /authors` and `GET /api/authors` accept `author`, `from`, `to` and `limit` (1 to 50 authors, default 50). The API returns an array of records containing `author`, `books`, `years` (the number of distinct publication years), `earliest` and `latest`. Empty input returns an empty array. Authors with more books come first. Matching counts use ascending author order with the database's collation.

On the HTML report choose **Show up to 3 latest titles per author**. The new column links directly to each book. Try [one title per author](http://127.0.0.1:4111/authors?recent=1) or pass `recent` from zero (hidden) to five. The compact page and JSON endpoint still issue one query. The JSON endpoint keeps the same response and rejects the HTML-only option.

The [report](highlights.blood) first counts all matching books. The [ranked preload](../../pkg/repo/queries/#limit-rows-separately-for-each-parent) uses a second SELECT for all displayed authors, preserving the author and year filters. It orders titles by descending publication year and ascending book ID on ties. The limit applies independently to each author. Even at the maximum 50 authors the two statements return at most 50 summaries and 250 books. The database can still scan and sort a larger collection.

The expanded report holds a read snapshot for both statements. Blood 0.0.25 maps the [SQLite read mode](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/sqlite/convert.blood#L46-L52) to a deferred transaction. For [PostgreSQL](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/pg/convert.blood#L77-L89), the read-only transaction mode uses READ COMMITTED, where successive statements can observe different commits. The example selects the adapter's serializable transaction mode and wraps both statements in Blood's read-only service. A failed transaction returns the normal unavailable response.


The [summary](authors.blood) and the [list](search.blood) reuse the same selection. Each report uses one [scoped aggregate query](../../pkg/repo/queries/#summarize-matching-rows) through the read queue. The server sends only the selected groups to the presentation layer. The database may still have to scan and sort many books. A report and a later visit to a list are separate reads, so intervening edits can change the results.

## Browsing the collection

The HTML page at `/books` and JSON list at `/api/books` accept the same filters. Try [books published since 1950, newest first](http://127.0.0.1:4111/books?from=1950&order=recent&limit=5). The [controller](browse.blood) validates each input and passes a typed search to the [repository](search.blood). It uses [queries](../../pkg/repo/queries) to bind filter values, order rows and fetch one extra row to detect the last page.

| Input | Meaning |
| --- | --- |
| `author` | Exact author, up to 400 bytes. A blank value includes all authors. |
| `from`, `to` | Inclusive publication years from 1 through 9999. |
| `order` | `added` (ascending ID, default), `year` (earliest first), or `recent` (newest first). Ties use ascending ID. |
| `limit` | 1 through 50 rows, default 50. |
| `after`, `after_year` | Last displayed ID and, for either publication order, its year. Read the next page. |
| `before`, `before_year` | First displayed ID and, for either publication order, its year. Read the previous page. |

Follow **Previous page** or **Next page** in HTML, or use the JSON response's `Link` header with `rel="prev"` or `rel="next"`. A middle page can have both relations. Each target carries the filters, sort order and page size. Send just one direction per request. For example, `?order=recent&limit=5&before=42&before_year=2019` returns the five nearest books before that position, still newest first.

The JSON body includes `next` (the last ID or `null` at the end) and includes `previous` (the first ID) when there is a return link to earlier results. The ID alone suffices only for the default order. Each request reads current data. One extra row detects further results in the requested direction. The link back uses the displayed boundary without querying again, so an edited sort key or a deleted row can change what you see when you return. A hand-written cursor outside the range can lead to an empty page.

## Edit several books together

Use **Edit this page of books** on the collection page. Active filters, order and cursor select the rows. The editor works without JavaScript. Each control includes the book ID, and a hidden input carries its version. Saving checks the session and forgery token, reloads the permitted keys and decodes a complete permutation with [the nested form reader](../../pkg/views/nested.blood). Reordering fields cannot redirect a value to another book.

The [HTML action](batch_form.blood) and the JSON action submit the same rows to [validation](revisions.blood). Duplicate IDs, more than 50 books and an empty submission are refused. A validation failure returns 422 with paths such as `books[17][year]`. The form keeps submitted text in the requested order. The [form adapter](../../pkg/views/formdata/) matches each issue to the full submitted name. The [single editor](pages.blood) supplies the flat key `year` because its validator receives the fields inside `book`. Both editors choose their own controls and retain the original input.

For a JSON client, take the complete records from the `entries` of a list response, edit their values and POST them to `/api/books/batch/edit` under `books`. Include each current ID and version. This example assumes IDs 1 and 2 still have version 1.

```json
{
  "books": [
    {"id": 1, "version": 1, "title": "Rain", "author": "Morgan", "year": 1978},
    {"id": 2, "version": 1, "title": "Snow", "author": "Morgan", "year": 1980}
  ]
}
```

A single repository command executes a [named transaction](../../pkg/repo/transactions/). Each update uses the version in its WHERE clause. A missing row returns 404 and a stale version returns 409 after rollback, even if an earlier update succeeded. The API returns `{"updated":2}` on success. The form redirects back to the selected page. Every submitted record advances one version, including records with unchanged values. Re-read before editing again. A storage failure during commit or rollback can leave the outcome unknown. Do not assume a 503 means no update took effect.

For the comparison, build the optimized application and run `python3 tests/library/batch_bench.py build/library` on SQLite. Add `--postgres` for a disposable PostgreSQL cluster. The driver alternates one atomic command and a series of individual versioned writes, then reads every record back after each operation. Only the batch offers all-or-nothing semantics.

## Try PostgreSQL

With a disposable local database, supply a private PostgreSQL URL in `BLOOD_LIBRARY_POSTGRES`. Run the same `migrate` and `serve` commands. The URL chooses a separate store. This option does not transfer existing books. Setting both database variables or supplying a malformed URL is a startup error. Keep the URL out of source control and command history. Use only test data and credentials. Blood's [PostgreSQL client](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/sql/pg/README.md) uses experimental cryptography even without TLS.

The application chooses a [database layer](main.blood) at startup. PostgreSQL uses a lazy connection pool with room for the sum of the configured write and read tasks. Pool acquisition waits at most two seconds. Unless the URL already sets session options, the app supplies a two-second lock timeout and a five-second statement timeout. A supplied `options` value replaces these defaults. Set both limits explicitly in that case. Use the database URL's `connect_timeout` setting to bound startup connections.

Only the identity column and integer types in the [migration](repository.blood) differ. Both services run the same bound queries. Each UPDATE and DELETE checks the original row version even when only one process is running. PostgreSQL row locks and SQLite write locks have different concurrency costs.

## Change the application

- [Routes](routes.blood) attach an explicit [typed pipeline](../../pkg/endpoint/assigns.blood). A browser request negotiates HTML before opening a session. The form handler and response hook share the same request-local session. A failed origin or forgery check leaves the old cookie untouched. The API pipeline never opens a session. The [form handler](browser.blood) verifies the origin and forgery token, handles method overrides and carries flash messages over a redirect. The [API](api.blood) checks preconditions and decodes JSON. Each builds the same editable attributes.
- [Validation](books.blood) permits title, author and year, returning a typed draft or field errors. PATCH overlays only the submitted values using an [edit](../../pkg/changes/edit.blood). POST, PUT and PATCH share the validator for the resulting record. Both presentations call the same `Books` service. Replace its layer to change persistence.
- [Repository](repository.blood) sends inserts, updates and deletes to a write queue and lookups and lists to a separate set of readers by default. Both [queues](../../pkg/repo/README.md) hold up to 16 commands. SQLite readers can return the previous committed version during a write. Updates and deletes still check the version in the SQL statement. A concurrent edit between a lookup and a write cannot silently replace another user's work.
- [Startup](main.blood) opens the signal watcher before starting any worker. On shutdown the listener drains, the HTTP workers join, both queues close and all database tasks join before the pool closes. Request logs include a numeric ID, route pattern, stage and status.

SQLite waits up to two seconds for a busy database. A reader can stop waiting after 2.5 seconds. A full queue, read timeout or storage failure returns 503. Apart from creates with a retry key, the application waits for the final result of an accepted write. A disconnected client can still miss that result. Check persisted state before retrying a create.

Separate connections cost memory and help only once a lookup reaches the database. A burst of writes could occupy every HTTP worker first. By default, the [HTTP reservation](../../pkg/endpoint/reserve.blood) assigns non-read methods two workers and eight admission slots. GET and HEAD keep six workers and 24 slots. When more than two writers are configured, their share of the eight HTTP workers grows to match, leaving at least one worker for reads. Smaller runtimes reduce worker counts. HTTP capacity limits how many operations actually reach the database. Either class can return 503 while capacity in the other sits idle. The home redirect runs inline.

### Concurrent PostgreSQL writes

Set `BLOOD_LIBRARY_WRITERS=2` to let an edit on another row proceed while one transaction waits for a row lock. Write tasks share the same 16 waiting slots. An available task claims the next command, runs the whole command on the database layer and returns its own result. Each page edit stays on one transaction and locks rows in ascending ID order. The version check decides overlapping edits. Each successful update advances the version once.

The default of one writer keeps local mutations in claim order. With multiple writers, completion and commit order can differ from admission order. More connections use memory, and enough edits on a single locked row can occupy every writer. Keep short database timeouts and leave separate readers enabled for mixed workloads. SQLite has one write lock per database file, so the example rejects additional SQLite writers before opening the file.

### Waiting behind a popular book

To keep a second edit on the same book out of the database while the first is blocked, set `BLOOD_LIBRARY_WRITERS=2`, `BLOOD_LIBRARY_SPLIT=true` and `BLOOD_LIBRARY_PER_BOOK=2`. The [listener](../../pkg/endpoint/keyed/#combine-a-reservation-with-a-key) parses the same positive ID as the application. HTML form submissions and JSON changes to that book share one active worker and one waiting slot out of the eight admissions for writes. Additional edits receive 503 with `Retry-After`. With a cap of one, none may wait. Zero disables this policy.

Reads keep their own pool, even on the same book. A queued edit runs its precondition checks when a worker becomes available. If the first edit changed the version, a client using the prior ETag gets 412. Refresh the book before trying again. A disconnect does not withdraw an admitted write. This is local to one process. Creates and batch operations have no single captured ID. They still count against the write reservation and can occupy both workers. The database transaction and version checks remain authoritative.

## Verify

```sh
blood test examples/library
python3 tests/library/listener.py build/library
BLOOD_THREADS=1 python3 tests/library/readers.py build/library
python3 tests/library/saturation.py build/library --compare
npm --prefix examples/client ci
CHROMIUM_PATH=/usr/bin/chromium python3 tests/library/browser.py build/library
```

The tests create temporary databases. The listener suite races six writes using one tag and checks persistence across a restart. The reader test holds a write lock from another SQLite client. A GET must return the prior record before the lock is released and the updated record after the PATCH completes. The browser suite disables JavaScript and exercises a mobile-width layout, validation and concurrent tabs.

For the same application checks with PostgreSQL, install the server and client programs. Set `PG_BINDIR` if `initdb`, `postgres` and `psql` are outside the path reported by `pg_config --bindir`. Run as an ordinary user.

```sh
python3 tests/library/postgres.py build/library
python3 tests/library/writers.py build/library --rounds 20 --hold-ms 120
python3 tests/library/write_load.py build/library --rounds 6 --count 200
python3 tests/library/contended.py build/library --rounds 20 --hold-ms 120
python3 tests/library/write_load.py build/library --compare-per-book 2 --rounds 6 --count 200
CHROMIUM_PATH=/usr/bin/chromium python3 tests/library/browser.py build/library --postgres
```

The [test fixture](../../tests/library/cluster.py) creates a temporary loopback PostgreSQL server with a random password. It never takes a database URL from the shell. The [integration test](../../tests/library/postgres.py) checks that a writer is waiting inside PostgreSQL, verifies that a reader still sees the committed row, releases the lock and races two application instances editing the same book. It also checks simultaneous independent writes and opposite-order batch edits inside a single process. The [writer benchmark](../../tests/library/writers.py) holds the same row lock while timing an update to another book with one or two write owners.

The [contention benchmark](../../tests/library/contended.py) sends three edits with the same version to a locked book. It checks duplicate outcomes, reads the committed version during the lock and times an independent edit. Both servers use two writers. The [independent load driver](../../tests/library/write_load.py) compares one and two writers by default. With `--compare-per-book 2` it keeps both at two writers and toggles the per-book cap.
