# Eagle

Build the CLI with Blood 0.0.25 and a matching Clang, then put it on your
`PATH` or save its absolute path.

```sh
blood pkg lock
blood build eagle.main --dev -o build/eagle
EAGLE="$PWD/build/eagle"
"$EAGLE" new bookshelf --dry-run
"$EAGLE" new bookshelf
cd bookshelf
"$EAGLE" deps
"$EAGLE" test
"$EAGLE" routes
"$EAGLE" inspect GET /health
"$EAGLE" openapi
"$EAGLE" config
"$EAGLE" server
```

Open [the home page](http://127.0.0.1:4000/) in a browser. New web apps
offer an illustrated, script-free [welcome page](../../pkg/views/README.md#the-blood-eagle-artwork)
for HTML requests. It shows the app name and the path to the file you
own. The longship follows the browser's light or dark theme. Missing
routes and method errors use the same artwork and keep their HTTP status.
The built-in health check still returns `ok`.

```sh
curl http://127.0.0.1:4000/
curl -i -H 'Accept: text/html' http://127.0.0.1:4000/missing
```

With no format preference the first command returns a text greeting.
The second returns a 404 HTML document. In `app.blood`, `public_pages`
renders the three public HTML pages once at startup. The app holds those
documents in memory. The [welcome document](../../pkg/controller/README.md#prepare-a-shared-public-response)
includes a smaller gzip representation for browsers that accept it. Each
version has a distinct entity tag. A browser with an unchanged copy gets
304 and no response body. Error pages still use `no-store`.
Edit `home` or `unmatched` to render personalized pages at request time.
Keep credentials and personal information out of the shared documents.
Update `app_tests.blood` alongside the pages.

`eagle new APP --no-welcome` and `eagle new.web APP --no-welcome` start
with the original text-only route and minimal dependencies. Use this
option when targeting a revision that predates the art helpers. Updating
an existing project never replaces its home page.

The default listener serves `http://127.0.0.1:4000/`. `BLOOD_PORT` selects a
different port. Set `BLOOD_WORKERS` and `BLOOD_MAX_IN_FLIGHT` to tune the
bounded worker pool. A saturated pool sheds new work with HTTP 503. The
default HTTP listener and newly generated socket listeners answer
`/health` inline. With a socket installed, exhausting the HTTP pool
still leaves room for health checks, WebSocket heartbeats and long polls.
[Linked reads](#releasing-the-http-worker-when-a-reader-leaves) can also
release a handler when its reader leaves. To skip work when it reaches
an available worker too late, set a [worker delay limit](#refusing-work-that-waited-too-long).

The first socket, channel or presence generator records `routed` on a
new socket in `eagle.json`. This selects the [HTTP/1.1 adapter](../../pkg/endpoint/channelhttp/)
that honors the route table's execution settings. If your framework
predates that adapter, run `eagle pin` and `eagle deps` before adding
your first socket. Existing worker-only sockets keep their original
dispatch policy when you add another topic. With that policy even
`/health` needs a free worker unless linked reads are active.

## Discovering commands and planning edits

```sh
eagle gen
eagle gen --json
eagle gen --search javascript
eagle help --search --frozen --json
eagle help gen.resource
eagle server --help
eagle help --json
eagle plan new catalog --split --typed
```

`eagle gen` lists generators. `eagle help COMMAND` shows the accepted
signatures and an example. Add `--json` to get an array of entries with
`name`, `usage`, `summary`, `example` and `plannable`. These commands work
outside a project directory. The catalog groups both server invocations
under one name. `--search TEXT` selects commands whose name, description or
signature contains the given text, ignoring ASCII case. A flag name is
a valid search term. No matches yield `[]` in JSON.

Run the next commands in an existing project.

```sh
eagle plan gen.resource Library Book books title
eagle plan --source gen.resource Library Book books title
```

`plan` uses the same validation and filesystem preflight as installation.
Opening a project and checking existing edits are read-only. No build,
dependency resolution, private key generation or database operation runs.
The JSON report includes a format version, the command, output root,
whether package declarations change (`needs_lock`), and each file's
relative path, create/update action, previous size and new size in bytes.
`--source` includes the proposed final text. An edit to a generator-managed
file stops preflight. Rerun the original command without `plan` to apply
a freshly validated plan. Keep the simpler `--dry-run` for text listings.

Run `python3 tests/generator/plan.py build/eagle` to compare planned bytes
against installed files and verify that a plan leaves no artifacts.

### Mapping a generated project without building it

From a directory containing `eagle.json`, use `eagle guide` for a Markdown
map of the project. Pass a model name to follow its storage, service,
pages, API, labels and tests. Add `--json` to get the same information
as structured data.

```sh
eagle guide
eagle guide Book
eagle guide --json
```

The map includes the expected source files, service names, account
scope and browser choices. A context lists visible foreign keys, the
parent models and whether each parent can be preloaded. A split project
lists files in both packages.
Each position refers to the original entry in `eagle.json`, starting
at one. A path such as `/api/books` identifies the collection, even
when the project only exposes member actions.

The command reads the ledger alone. It can run on a new checkout
without the compiler, a dependency cache, credentials or a database.
It cannot see handwritten routes, local overrides or renamed files.
Use `eagle doctor` for the shared wiring and `eagle inspect GET /api/books
--locations` for the compiled request path and current line numbers.

### Checking generated wiring

```sh
eagle doctor
eagle doctor --json
eagle doctor --modules --json
```

Use `--modules` to also check for the files listed by `eagle guide`.
The extra `modules` list reports whether each expected Blood source and
test is a nonempty regular file inside the project. Those files belong
to the application. Edits are allowed and their contents are never read.
Moved or missing modules, empty files and links outside the project make
this optional check fail. Omit the flag if your project uses other names.

Run `doctor` in an existing generated project before changing its setup.
It validates the project in `eagle.json` and compares the exact file
contents that this generator expects for the ledger, package and workspace
declarations and each registry. A split layout checks both packages.
Matching files produce exit code 0. A mismatch, a missing file or an
unreadable declaration produces code 1 with a report. An invalid ledger
produces code 2. If the ledger is missing or unreadable, the command
reports an I/O error and exits with code 1 before comparing files.

The JSON report includes the project layout, revision, generator's Blood
version, declared migration sources, file statuses and a single `ok` flag.
It excludes source text. A mismatch can come from a manual edit or a
different generator version. Review the file in version control before
choosing how to reconcile it. Application-owned code, including edited
schema files, stays outside this comparison. The command never writes,
opens a database, invokes Blood or evaluates project code. Use
`eagle check --frozen` to verify actual dependencies and application code.

### Supplying project templates

```sh
eagle plan gen.resource Library Book books title
mkdir -p priv/templates
cat > priv/templates/pages.blood <<'END'
{{eagle.source}}

// Shared controls for {{eagle.model}} pages go here.
END
eagle plan --source gen.resource Library Book books title --templates priv/templates
eagle gen.resource Library Book books title --templates priv/templates
```

The plan names each eligible template in its `template` field. This list
depends on what the project already owns. A new JSON presentation for an
existing HTML resource exposes its new web files. Its existing data modules
stay untouched. An invocation without `--templates` uses only built-in
sources.

Supply one or more matching files in a directory. Each file may contain
the original generated module once using `{{eagle.source}}` or replace
the module completely. The other substitutions are `{{eagle.app}}`
(application or library name), `{{eagle.namespace}}` (destination package),
`{{eagle.model}}`, `{{eagle.key}}` (lowercase model identifier),
`{{eagle.context}}`, `{{eagle.plural}}` and `{{eagle.table}}` (SQL name).
A missing context or plural expands to an empty string. The original source
is inserted last. Template expansion executes no expressions.

The generator reads regular UTF-8 files up to 128 KiB each and 1 MiB in
total. It ignores unrelated files. Supplying a directory with no matching
template fails. Package manifests, the ledger, the registry and existing
files are never template targets. Use only templates you trust. They become
application code at build time. Review the plan and run the generated
tests. Changes to an applied migration can invalidate its checksum.

`python3 tests/generator/templates.py build/eagle` builds a split project
and exercises its custom page over HTTP.

## Updating translations

Run `eagle gettext.merge` from any directory. The input is a template from
the application's [message inventory](../../examples/languages/messages.blood).
One invocation covers one language and domain. It needs no project ledger.

```sh
build/languages template default > build/default.pot
eagle gettext.merge build/default.pot fr --po examples/languages/locales/fr/LC_MESSAGES/default.po --check
eagle gettext.merge build/default.pot fr --po examples/languages/locales/fr/LC_MESSAGES/default.po > build/fr.next.po
eagle gettext.merge build/default.pot ja --plural-forms 'nplurals=1; plural=0;' > build/ja.po
```

Normal output is the new PO text. Redirect it to a **different file**
and review the diff before replacing an input. The shell truncates a
redirected path before the command can read it. Supply `--po` for an
existing target. Omit it to create a blank catalog with the default
two-form rule or select the new language's rule with `--plural-forms`.
The tool accepts regular UTF-8 files up to 1 MiB and refuses symbolic links.

The merge keeps unrelated translations unless you choose
`--retire-unlisted` with a complete inventory. That option comments out
unlisted entries. A changed plural is always retired and replaced with
empty forms. The [merge contract](../../pkg/gettext/#update-a-translation-without-discarding-edits)
explains matching, fuzzy entries and the counts.

Use `--check` with `--po` to print the review as JSON without emitting
a draft. Exit status 0 means all selected entries are translated and no
entries need retirement. Incomplete coverage or pending retirement
returns 1 with a report. File I/O errors return 1 without a report.
Invalid command arguments, incompatible templates and invalid catalogs
return 2. Neither mode changes a file.

## Generating several features at once

A batch plans one file change set from literal JSON argument arrays. For
example, save this as `features.json`.

```json
[
  ["new", "catalog", "--split", "--typed", "--binary-id"],
  ["gen.context", "Library", "Book", "books", "title:unique", "--timestamps"],
  ["gen.resource", "Library", "Book", "books", "--no-context"],
  ["gen.json", "Library", "Review", "reviews", "book_id:references:books", "rating:int"],
  ["gen.logger"]
]
```

```sh
eagle plan batch features.json
eagle plan --source batch features.json
eagle batch features.json --dry-run
eagle batch features.json
cd catalog
eagle deps
eagle check --frozen
```

When the first row is `new`, the project goes in the directory named
after the application. To extend an existing project, omit that row and
run in the directory containing `eagle.json`. The remaining rows are 1 to
128 additive generators in declaration order. The JSON input must be a
regular UTF-8 file of at most 1 MiB. Each argument is a literal string,
with no shell parsing. A field or reference can depend on an earlier row.
A failed prerequisite or an output collision anywhere in the batch stops
the whole change before writing. An I/O error during installation triggers
the same best-effort file rollback as a single generator. Use a single
writer and review your diff before committing.

Use separate commands for an explicit `new --dir` target, custom
`--templates` files, migrations from SQL files, certificates, secrets,
retrofitting links and upgrading a release. A batch file cannot run commands
such as `deps`, `server` or `test`. For a new project only,
[`eagle batch features.json --install`](#installing-dependencies-at-creation)
also resolves the final dependency graph. The flag must appear on the
command line. It never regenerates application-owned
sources when adding later features. The shared registry, package files
and ledger are written at most once. Inspect a plan with `--source` only
when you want generated source included in the report.

## Choosing PostgreSQL

```sh
eagle new catalog --database postgres --typed --split
cd catalog
eagle gen.resource Library Book books title:unique rating:float
eagle deps
eagle test
eagle tables Book --sql
```

SQLite remains the default. `--database sqlite` gives the same application.
Choose `--database postgres` for a new application, library or workspace
member. Once a generated schema exists, the PostgreSQL application requires
`BLOOD_DATABASE_URL` for `migrate` and `server`. Supply a connection URL
as a private environment setting. Keep it out of source, shell history,
command lines, logs and container images. The URL is ignored by SQLite
applications. Missing or invalid settings fail startup. The PostgreSQL
server never falls back to a local file.

Run `eagle release.check` if you installed `gen.release`. An offline check
can validate the URL and other settings. It cannot verify permissions or
reachability. Back up the target database and review the SQL before
running `eagle migrate`. Server startup also applies outstanding migrations.
`eagle config` shows the selected driver without the connection string.

The generated provider uses Blood's `pg` and `sql.pg` packages. It requires
TLS by default, upgrading `sslmode=prefer` to `require`. An explicit
`sslmode=disable` is accepted only for literal `127.0.0.1` or `::1`.
Supply trusted certificate roots to the runtime for TLS. The connection
timeout must be 1–60 seconds. Default PostgreSQL startup options set a
two-second lock timeout and a five-second statement timeout. A URL's
`options` replaces those defaults unless you select a schema with
`--db-prefix`. Blood's TLS and SCRAM authentication remain experimental
and unaudited. Do not use them in production.

By default the application owns one bounded queue and opens one connection
at a time. This keeps domain commands serialized. Generated data packages
depend on `sql.Db` and receive the provider from the application. PostgreSQL
migrations use BIGINT identity or UUIDv7 keys, matching foreign keys,
native BOOLEAN and DOUBLE PRECISION columns, and TEXT for encoded arrays.
Generated tests use SQLite in memory, so they run without credentials.
Keep the database selection explicit when moving data between systems.
Changing a ledger entry cannot translate an existing database or its
migration history.

Use `eagle new catalog --database postgres --db-workers 4` to run up to
four database commands concurrently. Choose a ceiling from 1 to 16 when
creating a PostgreSQL web project. `BLOOD_DB_WORKERS` can lower it to a
minimum of one at startup. `config` prints the effective count. The HTTP
worker count is separate. Run enough HTTP workers to make use of multiple
database workers. Budget connections across all application instances.

The workers drain one shared bounded queue with room for 16 waiting
commands. They share a pool capped at the effective worker count. Each
worker runs a whole command and any transaction on that worker. Startup
migrates before serving. Shutdown drains the queue before closing the
pool. Another worker can respond during a lock wait, subject to database
locks and the configured limits. Keep version checks and SQL constraints
when enabling concurrency. Writes can commit out of ID order and a
cursor that advances during writes may miss earlier uncommitted IDs.
Use a single worker for code that requires strict serialization.
`python3 tests/generator/pooled.py build/eagle` exercises this behavior
on an isolated PostgreSQL cluster with a held lock.

For `--no-migration` tables, startup checks the PostgreSQL catalogs before
running migrations. The checks include column types, identity generation,
required defaults, ownership-aware unique indexes, and foreign keys on
the active search path. Keep that path restricted to trusted schemas.
Review application-specific checks, data policies and trigger behavior
separately.

Run `python3 tests/generator/postgres.py build/eagle` with `PG_BINDIR`
pointing at PostgreSQL installation binaries including `initdb`, `pg_ctl`
and `psql`. The test starts a fresh loopback PostgreSQL server with temporary
credentials and private storage. It exercises both integer and UUIDv7
applications and verifies account isolation, SQL errors, restarts and a
changed migration checksum. It never uses a caller's database URL.

### Selecting a PostgreSQL schema

```sh
eagle new reading --database postgres --db-prefix shelf_data --split
cd reading
eagle gen.json Library Book books title:unique
eagle tables Book --sql
```

Provision the schema separately. The application role needs access to
the schema and permission to create its tables. For a fresh development
database you control, one way is to connect as the application role and
run `CREATE SCHEMA shelf_data;`. The application does not create schemas
or grant privileges.

Use one lowercase identifier up to 48 characters. The generator rejects
lists, quoted names and system schemas. The chosen name is public in
`eagle.json`, `eagle config` and `eagle tables`. Manual table SQL qualifies
table names, foreign keys and index targets.

The application sets the search path on every connection, including
workers admitted after startup. The selected schema holds both generated
tables and the migration ledger. `migrate` and `serve` check the effective
path before using a table. A missing or inaccessible schema fails startup.
Supplying a nonempty URL `options` value also fails, so the URL cannot
select a different path. Keep the generated lock and statement timeouts
or change the application-owned configuration deliberately.

The option also works with `eagle new.web` on a PostgreSQL data workspace.
An independent library caller supplies its own database connection.
Choose the same path there to use the same data. Search path selection
controls unqualified SQL names. Database permissions still determine
which schemas a role can access. Review custom migrations for qualified
names and session changes.

The [integration test](../../tests/generator/prefix.py) uses a private
cluster. It creates unrelated tables with the same names in `public`,
migrates the selected schema, then checks concurrent HTTP reads and
verifies the original tables are intact.

### SQLite reader concurrency

Use `eagle new catalog --db-workers 2` to request one SQLite writer and
one read-only connection. A limit of `n` from 1 to 16 sets the database
worker ceiling and requests up to `n - 1` readers. `BLOOD_DB_WORKERS`
can lower this limit at startup. The generated server shares a single
adapter between scoped workers. SQL writes still use one connection.
Keep a single worker for strict command ordering.

Read concurrency depends on SQLite write-ahead logging and a local
file-backed database. Blood currently enables readers on Linux and
macOS, falling back to the writer if readers cannot be opened. Run
`eagle migrate` before the first server start to materialize the
database. Additional workers use memory for connections and statement
caches. Multiple writes can occupy all workers. This setting reserves
no dedicated read capacity.

`python3 tests/generator/readers.py build/eagle` uses an external SQLite
write lock to compare one and two workers, then checks the write after
shutdown.

### Limiting workers per route

```sh
eagle new shelf --route-workers 2
cd shelf
eagle gen.json Library Book books title
eagle deps
BLOOD_WORKERS=6 BLOOD_ROUTE_MAX_IN_FLIGHT=3 eagle config --explain
BLOOD_WORKERS=6 BLOOD_ROUTE_MAX_IN_FLIGHT=3 eagle inspect GET /api/books/7 --capacity --table
BLOOD_WORKERS=6 BLOOD_ROUTE_MAX_IN_FLIGHT=3 eagle server
```

Here two requests for `GET /api/books/:id` can use workers together,
even for different books. A third waits for that route. A fourth gets
503 with `Retry-After`. Another route can use the rest of the pool.
The limits apply to one listener across all its connections and HTTP
versions. The overall worker count and `BLOOD_MAX_IN_FLIGHT` still apply.
Several busy routes can fill that shared budget. No workers are reserved.

#### Inspect worker capacity

Run `eagle inspect GET /api/books/7 --capacity --table` in the
generated project with the same environment as the server. The method
and path pass through bounded route matching and the application's worker
classifier. For the example above, the application pool has six workers,
of which the selected key can use two, with three requests in flight
for that key. Omit `--table` for JSON.

- `lane` identifies inline responses and work sent to a pool.
  A missing path or wrong method runs inline and has no worker limit.
- `pool` selects the application or the Vitals reservation. `limit` is the
  size of that pool after the split. `per_key` applies within it when the
  classifier returns a key. The key and actual path captures stay private.
- `max_worker_delay_ms` is present for worker routes in projects generated
  with that control. Zero disables expiry.

This reports configured capacity. Use Vitals to see current activity.
The probe has no headers, query, body or connection. A classifier that
uses any of those may decide differently for real traffic. No handler
or middleware runs. This command needs a generated entry point with
`inspect.capacity` support. Older binaries still accept plain `inspect`.

#### Configure key limits

Use `--route-workers N` on `eagle new` or `eagle new.web`. Choose 1 through
65536. At startup, the default is the smaller of N and the actual worker
count. To override it, set `BLOOD_ROUTE_WORKERS` between 1 and
`BLOOD_WORKERS`. By default the listener declines extra work for a busy
route immediately. Set `BLOOD_ROUTE_MAX_IN_FLIGHT` to include waiting
requests, from the route worker limit up to `BLOOD_MAX_IN_FLIGHT`. A
backlog lets a short burst wait but consumes capacity while it waits.

The [keyed worker lane](../../pkg/endpoint/keyed/) asks the `RouteKeys`
layer in `app.blood` for a number after routing and before middleware.
Return the same number for routes sharing a slow dependency or return
`.None` to apply only the global limits. Use a cheap, trusted key.
Inline handlers such as `/health` bypass this step. Channel events have
their own [worker settings](#generating-sockets-channels-and-presence).
Omit the flag to keep the ordinary listener and omit both route settings.

Run `python3 tests/generator/route_workers.py build/eagle` to hold a
worker open and check another route, overload and eventual release.
Use `--sockets --docker` to repeat on the generated channel listener
with a container bind address. Add `--https` to verify that an HTTP/1.1
request and an HTTP/2 stream share a route's limit. Use
`python3 tests/generator/https.py build/eagle --layout combined --route-workers`
to check HTTP/2, linked reads and channel workers together. For a real
PostgreSQL lock, use `python3 tests/generator/linked_reads.py build/eagle --check --postgres --channels --route-workers`.
It checks that neither expired nor refused writes reach the database.

### Check what one busy route can occupy

```sh
eagle new shelf --route-workers 1 --max-worker-delay-ms 250
cd shelf
eagle deps
BLOOD_WORKERS=2 BLOOD_MAX_IN_FLIGHT=4 BLOOD_ROUTE_MAX_IN_FLIGHT=4 eagle config --explain
```

In the generated startup report, `http_budget.total` includes all HTTP
workers and slots. Subtracting any [Vitals reservation](#keep-vitals-reachable-during-a-burst)
leaves `application`. The `per_key` limit applies to one group returned
by `RouteKeys`. The report subtracts that limit from the application
budget to calculate `outside_one_key`.

| Limit in this example | Workers | In-flight slots |
| --- | ---: | ---: |
| Total and ordinary application | 2 | 4 |
| One busy key | 1 | 4 |
| Outside that key | 1 | 0 |

One running request plus three waiting on the same key can consume
every slot. A request to an unrelated worker route can get 503 even
with a worker idle. Set `BLOOD_ROUTE_MAX_IN_FLIGHT=2` to leave two
slots for other keys. The [listener test](../../tests/generator/route_workers.py)
checks this distinction with a held HTTP request.

These are startup limits. Several different keys can fill the pool.
A route that returns `.None` from the classifier uses the whole
application budget. `per_key` and `outside_one_key` are null when the
app has no classifier. `vitals` is null when diagnostics share the
ordinary pool or are absent. `max_worker_delay_ms` is omitted when the
setting is absent and zero when the setting is disabled. Inline routes
and channel event workers are outside this calculation.

New applications use startup template 3. Existing templates keep their
previous configuration output when you update the dependency pin.

### Refusing work that waited too long

```sh
eagle new shelf --max-worker-delay-ms 250 --db-wait-ms 3500
```

The first setting limits how old an HTTP request may be when a worker
takes it. In this example a request that waited 250 ms or longer gets
HTTP 503 with `Retry-After: 1` and `Cache-Control: no-store`. The worker
skips the action, so an expired write never reaches the database. Inline
routes such as `/health` still run while every worker is busy.

The listener measures age from its request timestamp. That can include
receiving the body. Workers check the age at dispatch. A per-route queue
can also [skip expired work](../../pkg/endpoint/keyed/#skip-expired-requests-when-a-slot-opens)
when the route gets a free slot. There is no timer to remove a waiting
request, so a caller may wait longer than 250 ms for the refusal. Once an action
starts, the limit leaves it alone. The independent 3500 ms budget applies
when the action waits for a database command.

Set `--max-worker-delay-ms` on `eagle new` or `eagle new.web`. Choose 1 to
60000 ms, or 0 to start with the check disabled. These apps let you
override the setting with `BLOOD_MAX_WORKER_DELAY_MS` at startup. Run
`eagle config --explain` to see which value won. Omitting the flag keeps
the existing listener defaults and leaves the variable unused.

### Bounding the wait for a database command

Add `--db-wait-ms N` to `eagle new` to set a fixed reply budget in
milliseconds for every generated context call. This applies to both
SQLite and PostgreSQL, including a separate data package or library.
Use 1 through 60000. `config` displays the chosen value for web apps.
The default keeps the original untimed calls.

For example, `eagle new catalog --db-wait-ms 750` generates a queue
wait of at most 750 ms after admission. The caller and owner share one
claim per pending command. When the caller withdraws a command, it
cannot execute. Its queue slot remains occupied until the owner can
dequeue it. When the owner already claimed the command, timing out
only releases the caller's wait. The owner might still commit a write.

| Domain result | HTTP response | Meaning |
| --- | --- | --- |
| `Failure.Withdrawn` | 503, `X-Command-Outcome: not-started` | Queue full, closed or expired before execution |
| `Failure.Unconfirmed` | 504, `X-Command-Outcome: unconfirmed` | Command claimed, result unknown |

These response headers describe this command only. Check current state
before retrying an unconfirmed write. One action may submit several
commands. A client or HTTP deadline may expire before any reply, with
no guarantee about effects. Keep separate statement and lock timeouts.
A worker blocked in a database call still holds its connection.

Run `python3 tests/generator/bounded.py build/eagle` with `PG_BINDIR`
configured to verify both outcomes against a real held database lock.

## Releasing the HTTP worker when a reader leaves

```sh
eagle new shelf --db-wait-ms 3500 --linked-reads
cd shelf
eagle gen.json Library Book books title:unique
eagle gen.logger
eagle deps
eagle server
```

A slow query can occupy an HTTP worker after the browser closes a
tab. With `--linked-reads` the buffered HTTP listener tracks each
worker GET and HEAD until completion. A generated repository call that
reads data checks the connection between wait slices of at most
10 ms, using the same admitted job and the original deadline.
Scheduling and disconnect detection can take longer. A departed
client frees the HTTP worker. An unclaimed read can be withdrawn.
A query already running keeps its connection until SQL finishes.

The listener maintains a bounded set of request identities and opens
a cancellation handle for a watched resource. This adds bookkeeping
on normal reads. Set `--db-wait-ms` explicitly to keep a time bound
when a disconnect goes undetected. Writes and Pulse events submitted
by POST keep their original deadline, including any reads within that
request. Signal handling cannot undo a database commit. Account
mail, static files and application-specific blocking calls have their
own policies.

The first database-backed JSON or HTML resource, including a Pulse
page, activates tracking. Add a socket before or after that resource.
The [shared listener](../../pkg/endpoint/channelhttp/) handles WebSockets
and long polls separately from HTTP work. A stalled query leaves the
inline health route and socket heartbeats available even with one HTTP
worker. A browser that closes a pending HTTP request keeps its other
socket connections and channel memberships. Use `--worker` on a channel
generator for application events that can block.

Use `eagle config` to check the policy and `eagle inspect GET /api/books
--locations` to find the generated `read_slice` function. With
`gen.logger` a reader leaving during a request records the internal
status 499 at `storage.abandoned`. No retry response gets sent to
that client.

The choice is part of `eagle new`. A separate library may select it
before adding the web application via `eagle new.web`. Library callers
bind the repository's second argument to a local, even for ordinary
deadlines. A `.Some(move source)` value enables cooperative reads. When
the resource uses `--scope` the verified account follows that option.

```blood
let watch: Option<std.tasks.CancelSource> = .None
defer { if move watch is .Some(stop) { stop.close() } }
provide { catalog.BookRepository(sender, watch) } {
    // Run a context call while the handle is alive.
}
```

Exercise standalone SQLite and a split PostgreSQL workspace as follows.
The second command uses the isolated cluster fixture and requires
`PG_BINDIR` or PostgreSQL programs on `PATH`.

```sh
python3 tests/generator/linked_reads.py build/eagle --check
python3 tests/generator/linked_reads.py build/eagle --check --postgres
python3 tests/generator/linked_reads.py build/eagle --channels --check
python3 tests/generator/linked_reads.py build/eagle --channels --check --postgres
```

## Checking one package and reusing a build

```sh
eagle deps
eagle check --frozen
eagle build --frozen
eagle routes --check --app ./build/catalog
eagle server --app ./build/catalog
```

Replace `catalog` with the generated application name. The build command
uses the same development target and output path as an implicit server
build. Run it again after an edit. Blood owns dependency tracking and the
compiler cache. Use `--app` to reuse an existing executable exactly as
built. This skips all freshness checks. Keep the lock under version
control and use `--frozen` in CI.

In a split workspace, scope checks and tests to the package you changed.

```sh
eagle check --data
eagle test --data --filter "Book validates"
eagle check --web
eagle test --web --dry-run
```

The data package has no dependency on the web package. A web check also
checks its dependencies. The filter is one argument to Blood's `-k` flag.
`--dry-run` prints a JSON argument array without starting the compiler.
For a complete check before publishing, run `eagle check` and `eagle test`
across the project. The release bundle still uses `eagle release`.

Run `python3 tests/generator/incremental.py build/eagle` for a package
isolation check and two development builds with an intervening source edit.

## Creating applications

`eagle new APP` writes an independent package. Use a lowercase Blood
identifier. `--dir PATH` chooses the output directory. For a hyphenated folder,
run `eagle new my_app --dir my-app`. `--workspace` creates
an independent workspace with `apps/APP` and root grants. Both use a pinned
Git revision of Blood Eagle and the Blood 0.0.25 toolchain packages. Pass
`--rev COMMIT` with a full lowercase Git commit ID to pin another compatible
revision. `eagle version` prints the default revision. Add `--typed` to
[describe the JSON fields](#typed-openapi-documents) for generated API resources.
Add [`--binary-id`](#using-uuidv7-resource-ids) when creating a project
to choose UUIDv7 resource IDs and references throughout.
Use [`--library`](#generating-a-reusable-data-library) to expose a reusable
data package that has no HTTP listener. To create a web application
and its data package together, choose
[`--split`](#generating-a-web-application-and-a-separate-data-package).

`--member` writes a package intended for the Blood Eagle source workspace.
Add its directory to the enclosing `workspace.blood` and run `blood pkg lock`
at the workspace root. This mode deliberately resolves the framework from
the same checkout.

By default generation writes local files without executing them or
contacting a remote. Use `--dry-run` to list the planned changes. The CLI checks the
whole plan for conflicts before writing and refuses to replace an existing
application. New files use exclusive creation. Managed updates compare
against the expected previous text. Rollback after an I/O error is best
effort and can leave directories behind. Run one generator at a time in
a trusted checkout and commit before generating more code.

See [resource paths](#choosing-resource-paths) for versioned APIs and web namespaces.

## Installing dependencies at creation

Use `--install` to create a package lock as part of `new` or a batch
starting with `new`. An installer can fetch packages through the Blood
compiler. Use `--install --offline` to require cached packages. Omitting
`--install` or passing `--no-install` leaves resolution for `eagle deps`.

```sh
eagle plan new catalog --split --install
eagle new catalog --split --install
cd catalog
eagle check --frozen
```

Only the final package and workspace declarations enter a temporary
private directory. Eagle checks the compiler version, runs `blood pkg
lock` there, verifies the selected framework and toolchain revisions
when present, then creates the project files and lock together.
It does not build the application, start a listener or run migrations.
The output directory may contain other files. Existing package or
workspace manifests and a preexisting `package.lock` block installation.
A resolver failure leaves no new files in the target directory.
A later filesystem error uses the normal best-effort rollback.

Use `eagle batch features.json --install` to lock the dependencies after
applying all declarations in a new batch. Installation options inside
the JSON file are rejected. An existing project must use `eagle deps`
in its own directory. A `--member` project inherits its enclosing
workspace lock and cannot install independently.

Neither `--dry-run` nor `eagle plan` starts the compiler. With
`--install`, the plan's optional `resolution` field names the lock path
and compiler arguments. The file list contains only known source files.
The lock bytes are available after successful package resolution.

For an existing checkout, choose the dependency operation explicitly.

| Command | Effect |
| --- | --- |
| `eagle deps` | Resolve declarations, populate the cache and write `package.lock` |
| `eagle deps --offline` | Resolve and write the lock using cached packages |
| `eagle deps --fetch` | Fetch the packages in the existing lock, leaving that file alone |
| `eagle deps --frozen` | Check the lock against the project and cache without updating either |

For a clean build machine run `eagle deps --fetch`, then
`eagle deps --frozen` and `eagle check --frozen`. For a machine with a
prepared cache, start at the frozen check. Add `--dry-run` to print the
compiler arguments as JSON without running them. The compiler owns
dependency validation and returns a nonzero status for missing packages
or a stale frozen graph.

`python3 tests/generator/install.py build/eagle --check` compares the
generated locks for applications, split workspaces and libraries with
an ordinary `eagle deps` and checks a split project with `--frozen`.

## Upgrading a generated project

For projects with existing `gen.live` features, follow the [Pulse upgrade](../../docs/pulse-upgrade.md) even on Blood 0.0.25. The migration changes the UI dependency, qualified names and feature records. Your existing URLs, handler names and client code stay in place. Review hand-written uses of the former monitoring package separately.

For projects on Blood 0.0.23 or 0.0.24, install Blood 0.0.25 and build
this version of Eagle first. Preview the upgrade in the directory
containing `eagle.json` and review the listed files before applying it.

```sh
eagle upgrade --dry-run
eagle upgrade
git diff
eagle test
```

The preview is local and read-only. The upgrade checks every generated
package declaration, the workspace if present and the manifest against
the old templates. It refuses missing or changed files, including changes
to the data package in a split workspace. An enclosing workspace owns the
compiler and lock for `--member` projects. To migrate just the reactive UI
inside one such project, preview `eagle upgrade --member --dry-run` from
its directory. Then run `eagle upgrade --member`. The [member guide](../../docs/pulse-upgrade.md#workspace-members)
lists the files it changes. The workspace owner provides Pulse and Vitals,
updates the compiler and resolves the lock from the workspace root.

Eagle updates the compiler pin to 0.0.25 and the framework pin to
`eagle version`. Pass `--rev COMMIT` to select another full commit that
supports 0.0.25. Eagle runs `blood pkg lock` in a private temporary
directory containing only the proposed package declarations. This step
can fetch dependencies. If the compiler or resolver fails, the project
stays unchanged. On success Eagle checks the inputs again, saves any
existing lock as `package.lock.0.0.23` or `package.lock.0.0.24` to match
the previous pin, then installs the new lock with the pin changes.
A Pulse migration on Blood 0.0.25 uses `package.lock.pre-pulse`.
Eagle refuses to overwrite an existing backup. Compare the locks before
removing the backup.

Without legacy UI features the command preserves the application source,
route options, ledger format and startup version. It updates the top-level README only
if the original template is intact. For projects on 0.0.23, review local code for the
[0.0.24 changes](https://github.com/anomalyco/blood/releases/tag/v0.0.24).
Blood documents no further breaking changes in the
[0.0.25 release notes](https://github.com/anomalyco/blood/releases/tag/v0.0.25).
For future framework updates on the same toolchain, use `eagle pin`
followed by `eagle deps`.

The [upgrade integration test](../../tests/generator/upgrade.py) covers
the package layouts, changed declarations, a failed resolver, concurrent
edits and HTTP after migration. Run
`python3 tests/generator/upgrade.py build/eagle` from this checkout.
By default the test reconstructs the previous declarations with the
current CLI. Set `EAGLE_23` and `EAGLE_24` to archived CLIs to generate the
fixtures with their original tools. Use `BLOOD_23` and `BLOOD_24` for the
matching compiler executables if they live outside the toolchain manager.

### Applications generated before durable account storage

A project from the first account generator at `8c4a672` can still have
`auth.Accounts.logout(token)` calls that assume revocation always succeeds.
That API now raises `auth.Error` if storage fails. The compiler reports
`unhandled_failure` at these calls. This is a framework API change
independent of the Blood compiler update. The upgrade keeps the original
application code intact.

In the generated account action, propagate failure with
`let _ = auth.Accounts.logout(token)?` before discarding browser state.
In its sign-in test, use `assert auth.Accounts.logout(token)?`.
For the helper that installs a new grant, add `auth.Error` to its
`fails` row. Replace the old reset and revocation block with the
following, preserving the application’s redirect after `state.put`.

```blood
let previous = state.clone()
state.reset() ?? {
    let _ = auth.Accounts.logout(grant.token)?
    fail session.Error.Unavailable
}
if previous.get("account_token") is .Some(old) {
    let _ = auth.Accounts.logout(old) catch {
        err => {
            state = move previous
            let _ = auth.Accounts.logout(grant.token) ?? false
            fail err
        },
    }
}
state.put("account_token", move grant.token)
```

This preserves the previous browser state when revocation fails and
attempts to retire the unused grant. Review the
[current account template](../../pkg/generator/accounts.blood) if you
changed the session key or the grant flow, then run `eagle test`.

## What each command runs

Run the project commands in the directory containing `eagle.json`.
`eagle deps` runs `blood pkg lock` and fetches dependencies as required.
Review and commit `package.lock`. `eagle test` runs `blood test`.
`eagle routes`, `inspect`, `openapi`, `config` and `server` build
`APP.main` in development mode and invoke the application. For an existing
binary, use `eagle inspect GET / --app ./build/bookshelf` or add
`--app PATH` to another of these commands. The tool invokes the executable
directly. Only run trusted projects and binaries. On POSIX systems,
`eagle server` forwards SIGINT and SIGTERM to its worker process and
waits for it to drain before exiting.

Routes, individual matches, OpenAPI 3.1 documents and effective settings
are emitted as JSON by the application. Inspection uses the same
declarations as HTTP. A match shows the handler, middleware, services,
source, focused test and worker policy. A miss returns a 404 or 405
description. Parameters and query strings stay out of the report.

### Inspecting configuration sources

```sh
eagle config
BLOOD_WORKERS=3 eagle config --explain
eagle config --app build/shop --explain
```

`config` prints the application's effective values as before.
`--explain` asks the compiled application for its transport, database,
linked reads and selected inputs. Numeric controls such as `BLOOD_WORKERS`
show the resolved number and whether a default or the environment supplied
it. The in-flight default accounts for the chosen worker count.

A key, email, URL, address or filesystem path always has a null value
and `redacted: true`. A source of `environment` means the variable
is present, even if empty. For an absent variable the source describes
the fallback. For example, the development session key is `generated`,
an unset dashboard operator leaves access `disabled`, and a TLS key is
`required`. Only services in this build contribute inputs.

The report runs in a new process with the current environment. It
validates the numeric settings without reading private files or contacting
a database. Use `release.check` for deployment checks. The application
must include the new `config.explain` command in its generated registry.
An older executable can still run `config`.

### Finding an action and running its tests

```sh
eagle routes --table
eagle routes --info 'https://example.test/api/books/4' --method patch
eagle inspect GET /api/books/4 --table
eagle test --route GET /api/books/4 --dry-run
eagle test --route GET /api/books/4
```

`routes --info` selects a single local action. The default method is
GET. Both forms accept an absolute path or an HTTP(S) URL. Matching
preserves percent-encoded path segments and ignores the host, query and
fragment. The CLI never contacts that URL. Avoid sensitive values in
command lines, which may remain in shell history.

`--table` prints the method, path, handler, execution lane and source.
A single match includes middleware, services, source symbols and its test hint.
See [Formatting route output](#formatting-route-output) for JSON and
terminal options. For WebSocket and long-poll paths, use the separate
[transport inspection commands](#inspecting-socket-mounts).

`test --route` reads the selected action's `focused_test` hint and runs
Blood with separate arguments. A short hint like `welcome` becomes
`blood test -k welcome`. The explicit form supports `blood test` followed
by a project-relative test path, a `-k` name filter, or both. Paths use
ordinary relative components. Filters accept ASCII words, spaces,
underscores, dots and hyphens. A missing match or unsupported hint exits
with status 2. No hint is evaluated by a shell.

Add `--dry-run` to print the argument vector as JSON. This still invokes
the project for inspection. Add `--app ./build/shop` to use an existing
application binary and skip the development build.

### Formatting route output

```sh
eagle routes
eagle routes --json
eagle routes --pretty > routes.json
eagle routes --table --no-icons
eagle routes | jq .
```

![Route tables and formatted JSON for the example catalog on dark and light terminals](../../docs/routes-terminal.png)

In a terminal, `eagle routes` indents the application's JSON by two spaces
and colors methods, paths, handlers and source locations. A short heading
above it gives the number of routes and a color key. The JSON starts on its
own line, so you can copy it without the heading.

Pipes and redirects receive the application's exact bytes, with no heading
or color. `--json` does the same in a terminal. `--pretty` indents the JSON
anywhere and adds the heading and color only in a terminal. Choose one of
`--table`, `--json` or `--pretty`. They also work with `--info`, `--check`,
`--examples` and `--transport`, and leave exit codes unchanged. `eagle
inspect` still writes plain JSON.

The terminal table marks handlers with `↳` and source locations with `•`.
When a row is wider than the window, each route becomes a labeled block.
Long values are never shortened.

| Setting | Effect in a terminal |
| --- | --- |
| `--no-icons` | Text labels only |
| `NO_COLOR=1` | No color, icons stay |
| `TERM=dumb` or unset | No color or icons |

Formatted output shows control characters and bidirectional overrides as
`\u` escapes, so a route cannot move the cursor or reorder the line. The
JSON still decodes to the same values. Color uses the red and brass of the
[Eagle theme](../../pkg/views/eagle.blood) when `COLORTERM` reports 24-bit
support, and the nearest terminal colors otherwise.

### Finding the local declaration for each stage

```sh
eagle inspect GET /api/books/4 --locations
eagle routes --info /api/books/4 --locations --table
```

The compiled application selects the action. The CLI then reads only
the indicated Blood files in the project, once per file. It reports
one-based declaration lines for each stage, including validation and
storage in split packages. An explicit `--app EXECUTABLE` still resolves
against today's local source. This can expose a stale build after a
file was moved or a function was renamed.

The JSON wrapper keeps the original `route`, adds `locations` and provides
`test_args` as a validated argument vector. The command never runs the
suggested test or prints the contents of the source files. An unsuitable
hint or missing route returns an empty argument list.

Each location contains a stage, project-relative file, symbol and status.
`located` gives a single matching declaration. `file` records a path with
no symbol. `ambiguous_symbol`, `missing_symbol` and `unreadable_source`
explain unavailable lines. This uses the same line scanner and 4 MiB
per-file cap as `routes --check`. It recognizes ordinary declarations on
one line. Multi-line headers, comments or raw strings can mislead this
scanner. Compile the project to validate Blood code.

### Building a path from a route ID

```sh
eagle routes --table
eagle path 2
eagle path 42 --param id=7 --query 'tag[]=north hall' --query 'tag[]=blue' --fragment 'read now' --json
eagle path 123 --host staff.example.org --param 'file=guides/first page.pdf' --app build/site
```

Substitute an ID from the compiled inventory. Pass decoded values. The
link codec escapes path segments, preserves the hierarchy of a wildcard
capture, and encodes query pairs in order, including repeated keys.
The plain result is a path with optional query and fragment. `--json`
includes the handler, method, pattern, host pattern and ID. A route needs
all and only its named captures. Generation fails if another declaration
would take precedence, such as a `new` literal ahead of a captured ID.

Apps with host declarations require `--host`. Host matching chooses the
table used to verify the path. The output never contains a scheme or
authority. To create an absolute URL use the application's configured
[origin allowlist](../../pkg/routes/README.md). The CLI invokes only the
application's `routes` command and passes it none of the input values. Use
sample values since arguments and results may remain in shell history.

### Previewing generated resource links

```sh
eagle routes --examples https://example.test --table
eagle routes --examples http://localhost:4000 --app ./build/shop
```

The compiled application calls the same [typed helpers](#linking-to-generated-resources)
as application code. The table shows the route ID, method, helper variant
and absolute URL. JSON also includes the local path. Supply an HTTP or
HTTPS origin with an optional port and trailing slash. Paths, credentials,
queries and fragments are rejected. The command runs locally without
serving requests, reading records or contacting the origin.

Each HTML, JSON or Pulse presentation with link helpers contributes its
enabled actions. Index and Page share an ID and demonstrate a plain list and a
cursor. The example key is 7 for integer resources or a fixed UUIDv7
for binary IDs. A matching record need not exist. Use `eagle path` for
your own values and `eagle routes` for all registered paths.

New applications include the `routes.examples` command in startup version
2. Updating the CLI leaves existing application entry points unchanged.
An older binary can still use `eagle routes --check`.

### Checking the route inventory

```sh
eagle routes --check
eagle routes --check --table --app ./build/shop
```

The default output is JSON with counts for `checked` and `verified`,
plus arrays of `errors` and `warnings`. Errors return status 1. Warnings
leave the status at 0. The optional table displays the same findings.
A route without a source or a focused test hint produces a warning.

The command obtains the local application's route inventory, groups
declarations by host, compiles each routing table and asks the links
package to construct a representative path. It checks that the route
ID is unique and the generated target resolves to that action. A literal
route may shadow a sample. The checker tries alternate values before
reporting an unverified link.

For each named stage the checker looks for its declared symbol in the
specified Blood source. Source files must be readable, at most 4 MiB
and inside the project directory. This is a line-based check for
conventional Blood declarations. It does not type-check a symbol or
prove the application calls it. Supported test hints are checked for
a valid argument list without running the tests.

Use the default development build to check current code. With `--app`,
the inventory comes from the supplied binary while the source check
reads the current checkout. This can catch stale binaries or renamed
files. Run `eagle test --route METHOD PATH` to execute the selected test.

### Checking concrete paths

Put examples in a local JSON file and run `eagle routes --check --cases
routes.json`. The CLI requests the application's route inventory once.
It tests every case against the compiled table locally. No request,
capture or query enters the application process. No handler runs.

```json
[
  {"path": "/books/new", "handler": "books.new", "params": []},
  {"path": "/api/books/42", "method": "HEAD", "handler": "books.show", "params": ["42"]},
  {"path": "/books/42", "method": "OPTIONS", "status": 405},
  {"path": "/retired", "status": 404}
]
```

A case uses GET and routing status 200 unless specified. A match
requires the expected `handler`, numeric `id` or both. Add `params` for
an exact ordered list of the percent-encoded path captures. A match
says which declaration would run. For example, a UUID controller
might still reject the value after routing. Status 404 checks a miss
and 405 checks a method mismatch, optionally with the exact `allow`
string. Use local absolute paths of at most 8,192 bytes. Query and
fragment text do not affect selection.

If the inventory has named hosts, specify an authority in `host` on
every case. Wildcards and the default table participate in selection.
Use `sni` to supply the TLS server name and 421 to expect a mismatch.

A file contains 1 to 4,096 cases and must fit in 1 MiB. Invalid fields
or options fail before compilation. The report gains a `cases` object
with `checked` and `verified` counts. Each failure identifies the
one-based position without echoing the supplied path or captures.
Use `--table` for a text report or `--app EXECUTABLE` for an existing
build. A failed check returns exit status 1.

### Generating a secret

`eagle gen.secret [LENGTH]` writes a URL-safe string from the system random
source. The default is 64 characters and the range is 32 to 4096 inclusive.
The default encodes 48 random bytes in unpadded URL-safe base64. A
length with remainder 1 after division by 4 can only represent an
opaque random string. Choose another length for a base64 decoder.
Keep secret values out of version control and logs.

## Changing the application

Edit `app.blood` to add routes, middleware or handlers and `main.blood` to
customize startup. Generated route IDs begin at 100. The application owns
its declarations, and can run without the generator installed. The
[generator package](../../pkg/generator) supplies a pure plan for editor
integrations or a different filesystem adapter.

## Verification

```sh
blood test pkg/generator tools/eagle
blood build eagle.main --dev -o build/eagle
python3 tests/generator/fresh.py build/eagle
```

The optional Python test harness uses the standard library. It creates
fresh standalone and workspace projects outside the checkout, resolves
the actual published dependency graph, builds and tests each application,
inspects its route table and exercises a live listener.

The command names follow the [Phoenix 1.8 generator tasks](https://github.com/phoenixframework/phoenix/tree/v1.8.19/lib/mix/tasks).
The file layout, effects, templates and compilation model use ordinary
Blood packages.

## Generating data modules

From a generated project, choose an embedded value for validation without
a database, a persisted schema with a migration, or a context that
supplies operations and a bounded database owner.

```sh
eagle gen.embedded Address street postal_code
eagle gen.schema Book books title published:boolean year:integer price:float
eagle gen.context Library Book books
eagle gen.context Library Author authors name
eagle deps
eagle test
eagle migrate
eagle server
```

Each generator supports `--dry-run`. A context with fields creates a missing
schema in the same plan. When a schema exists, omit the field list or
supply exactly the same fields. Generated source and tests are yours to
edit. The CLI updates `eagle.json` and `registry.blood` and may update
compiler manifests as dependencies change. A local edit to an affected
managed file stops generation before any writes. Resolve and reapply
manual changes through version control.

### Requiring an existing schema or context

When a step must reuse existing application modules, make that a
precondition of the generation plan. This catches wrong names before
the generator creates unrelated files.

```sh
eagle gen.schema Book books title
eagle gen.context Library Book books --no-schema
eagle plan gen.resource Library Book books --no-context
eagle gen.resource Library Book books --no-context
```

`--no-schema` requires a matching schema declaration for `gen.context`,
`gen.html`, `gen.json`, `gen.pulse` or `gen.resource`. Each web generator also
accepts `--no-context`, which requires the existing context and its schema.
These checks use `eagle.json`. The generator leaves existing modules alone
even after application edits. Handwritten code without a declaration
cannot satisfy this check. Use `--templates` when introducing a custom
implementation, then run `eagle check` to validate its API.

`--no-merge-with-existing-context` requires a new context name. By
default, another model can share an existing context name. To choose
that behavior explicitly, pass `--merge-with-existing-context`. Generated
models in the same context use separate files. Both merge flags are
incompatible with `--no-context`.

### Choosing field names and types

Use UpperCamelCase for the context and model and lowercase identifiers
for fields and the table. SQL keywords, duplicate names and reserved
fields such as `id` and `version` are rejected. Supply 1 to 32 fields.

| Input type | Blood type | Validation |
| --- | --- | --- |
| `string`, `text`, `str` or omitted | `str` | Trimmed, 1 to 255 Unicode scalar values |
| `integer`, `int`, `i64` | `i64` | Signed 64-bit integer |
| `boolean`, `bool` | `bool` | `true` or `false` |
| `float`, `f64` | `f64` | JSON number |
| `array:string`, `array:integer`, `array:boolean`, `array:float` | `Vec<str>`, `Vec<i64>`, `Vec<bool>`, `Vec<f64>` | JSON array with up to 64 typed items |
| `uuid` | `str` | Hyphenated UUID, stored lowercase |
| `date` | `str` | Checked calendar date |
| `utc_datetime` | `str` | RFC 3339 timestamp normalized to UTC |
| `enum:draft:active` | `str` | One declared value |
| `references:authors` | `i64` or `str` | Positive integer or canonical UUIDv7 from an accessible parent |

Use `:unique` on a stored field for database-enforced uniqueness.
[Typed fields and references](#typed-fields-unique-values-and-references)
covers declaration syntax, validation and tenant isolation.
Fields are required by default. Use `notes:optional` for text or put
`optional:` before the type, for example `score:optional:integer`.
See [Optional fields](#optional-fields) for edit and storage semantics.

The example creates `book_schema.blood` with editable fields, validation
and an initial migration. `library_books.blood` supplies the shareable
`LibraryBookStore` service. Its operations submit typed commands to one
SQLite owner with up to 16 waiting jobs. The owner receives only owned
values. A version predicate on updates and deletes detects stale writes.
A full queue reports unavailability. A slow database operation can delay
other commands using the same owner.

The server applies pending migrations before accepting traffic. Run
`eagle migrate` for an explicit migration step. `BLOOD_DB_PATH` selects the
SQLite file and defaults to `APP.sqlite3` in the working directory.
Migration versions follow the manifest's insertion order. Keep prior
migration text unchanged once applied. The SQL layer checks it on the
next run. Add a new migration for subsequent changes.

`eagle pin [COMMIT]` updates external framework dependency declarations.
Without a commit it pins the revision printed by `eagle version`. Use
`eagle pin --dry-run` to preview, then `eagle deps` to update the lock.
Pinning retains generated application source. It does not reapply new
templates to previously generated modules.

The JSON, browser, Pulse page and account templates reuse a validated
query for negotiation and cursor or confirmation fields. If a project
predates [the query API](../../pkg/controller/#negotiate-and-paginate-from-the-same-query),
run `eagle pin` and `eagle deps` before adding these handlers. Existing
actions using `controller.accepts` continue to work.

Run `python3 tests/generator/features.py build/eagle` from the framework
checkout for the external generated-module checks.

### Using existing SQLite tables

Choose the route plural and SQL name independently. Here `/api/books`
reads from `catalog_volumes`, and `/books` renders the same records.

```sh
eagle new archive --typed
cd archive
eagle gen.schema Author authors name:unique --table catalog_people --primary-key person_pk --no-migration
eagle gen.json Library Author authors
eagle gen.resource Library Book books title author_id:references:authors --table catalog_volumes
eagle tables
eagle tables Author --sql
```

By default the generator creates a migration. `--table NAME` selects the
physical table for that migration and every SQL operation.
`--primary-key NAME` selects the SQL key column. `--no-migration`
leaves provisioning to your application. All three flags work on `gen.schema`,
`gen.context`, `gen.json`, `gen.html`, `gen.pulse` and `gen.resource`.
Once a schema exists, later presentations inherit the choice. To prevent
accidental retargeting, the generator rejects conflicting options.
A reference may use either an earlier schema's plural or its SQL name.
The generator reserves both names to keep lookups unambiguous.

In this example SQLite stores an author's key in `person_pk`. The
generated row maps this column to `id`. Context methods, routes and JSON
keep their existing public names. The books table's `author_id` column
targets `catalog_people(person_pk)`. One project's records and references
still use the same integer or UUIDv7 key type. The SQL key must be
distinct from every editable field and `owner_subject`.

`eagle tables` reads the declaration ledger and prints JSON without a
build or database connection. Each entry lists its model, public plural,
physical table, primary key, ID type, ownership, fields, resolved references, schema
source file and migration version. A null version means external storage.
`eagle tables Book` selects one model. `eagle tables Author --sql` prints
example SQLite statements, including constraints. These commands describe
generated declarations. Later edits to application source and database
changes are outside the ledger.

For the example above, first provide an existing `catalog_people` table
or create one in your own deployment tooling using the sample SQL.
Then set `BLOOD_DB_PATH` to the SQLite file and run the application.

```sh
export BLOOD_DB_PATH=/path/to/archive.sqlite3
eagle deps
eagle test
eagle migrate
eagle server
```

The test suite creates a representative schema in memory. The server
and `eagle migrate` check SQLite metadata before applying migrations.
A missing table, incompatible column or missing declared key stops startup.
Only `catalog_volumes` gets a new migration in this example. If every
table uses `--no-migration` the app skips creation of the migration
ledger too. Opening a database may still create a file or journal.
The application needs write access for normal CRUD operations.

Use this contract when attaching to an existing table.

- Substitute the chosen SQL key name for `id` in the following rules.
  Use an auto-assigned `id INTEGER PRIMARY KEY` or, with `--binary-id`,
  an `id TEXT NOT NULL PRIMARY KEY` containing canonical lowercase UUIDv7.
  Reference fields use the corresponding `INTEGER` or `TEXT` declaration.
- Declare required fields `NOT NULL`, allow SQL `NULL` for optional fields,
  and use `version INTEGER NOT NULL DEFAULT 1`.
  Use `TEXT` for string-like values, `REAL` for decimals and `INTEGER` for
  integers and booleans. Extra columns must be nullable or have defaults.
- For `--scope`, supply `owner_subject TEXT NOT NULL`. Use the binary
  collation for account and record IDs. A private unique field needs
  `UNIQUE (owner_subject, field)`. Any referenced private parent needs
  `UNIQUE (owner_subject, id)`. Provision this index yourself whenever an
  external child references an existing managed parent.
- Match the declared foreign keys exactly. Private foreign keys use
  `(owner_subject, field)` and target `(owner_subject, id)`. Use
  `NO ACTION` or `RESTRICT` for updates and deletes. Keep unique keys
  nonpartial, with simple identifier names for SQLite introspection.

Metadata checks do not scan stored rows, test triggers or validate
every domain constraint. Ensure existing records, collations and
application-specific rules are compatible. For a generated data library,
call `verify_storage()?` on your SQLite connection before `migrate()?`.
A returned message identifies a schema mismatch. Split applications
already perform both steps.

Run `python3 tests/generator/tables.py build/eagle` to test integer and
UUIDv7 references against independent SQLite files, including mixed
storage, cross-account failures and server restarts.

### Using UUIDv7 resource IDs

New projects default to positive integer IDs. Choose `--binary-id` on
`eagle new` to use UUIDv7 for every generated resource and reference.
The same choice applies to a standalone application, a library, or
both packages of a split workspace.

```sh
eagle new shelves --split --typed --binary-id
cd shelves
eagle gen.json Library Author authors name:unique
eagle gen.resource Library Book books title year:integer author_id:references:authors
eagle gen.pulse Library Book books
eagle deps
eagle test
eagle server
```

POST an author at `/api/authors` and pass its returned `id` as a JSON
string in `author_id` when creating a book. A record URL looks like
`/books/018f3c77-253c-7441-92e1-264171580006`. JSON, browser forms
and SQLite rows use lowercase UUID text. A valid uppercase input
normalizes to lowercase. Fields declared `:integer`, optimistic versions
and framework route IDs keep their original types.

The generated context methods and link helpers require `std.Uuid`.
For a row read from the example data package, use its checked parser.
The first page starts at `std.Uuid.nil()`. Subsequent requests can pass
the last visible ID as the `after` cursor. Nil is invalid as a member ID.

```blood
let id = shelves_data.parse_resource_id(row.id)?
let path = BookHtmlRoute.Show(id).to_path(links)?
let more = BookJsonRoute.Page(id).to_path(links)?
let same = shelves_data.LibraryBookStore.get(id)?
```

The database owner generates IDs with `std.uuid.Sequence` using
`std.sys.Clock` and `std.sys.Random`. One owner issues keys in increasing
order, including within one millisecond. A restart or a different owner
can change that ordering. The UUID contains a timestamp and the text
index uses more space than an integer index. Treat the key as public.
Use [`--scope`](#private-resources-and-channels) to enforce ownership.

Choose the strategy before adding resources. Mixing key types or changing
an existing database in place is unsupported. Keep `id_type` in `eagle.json`
unchanged. The [integration test](../../tests/generator/binary.py) covers
creation, edits, stale writes, scoped references, pagination, OpenAPI and
an authenticated restart.

### Generating a reusable data library

Use `--library` for a Blood package that exposes domain operations to
other packages. An application using the library chooses the listener,
if any. The library has no HTTP endpoint, rendering engine, session
middleware or server entry point.

```sh
eagle new catalog --library --workspace
cd catalog
eagle gen.embedded Address street city
eagle gen.context Library Book books title code:unique
eagle deps
eagle test
```

Without `--workspace` the package fills the new directory. With it,
the package lives under `pkg/catalog`. The workspace can hold independent
frontends and background workers that depend on `catalog`. Use
`--member` to add the package to the Blood Eagle source workspace.

The generated library exports the record, its validator and a typed
service. Draft fields for persisted records are private. A caller supplies
input pairs to `validate_book` and passes the accepted draft to
`LibraryBookStore.create`. Use `draft.fields()` to inspect or
serialize the accepted values. The returned `BookFields` can be edited
or decoded from JSON, but cannot be used as a validated `BookDraft`.
The service layer sends one command to the
bounded database owner. The owner's task is the only one that requires
the connection.

```blood
provide { std.sys.Clock.Live, std.tasks.PoolTasks, sql.sqlite.Memory } {
    let _ = catalog.migrate()?
    let db = catalog.Owner.new(8)?
    defer db.release()
    let sender = db.sender()
    defer sender.release()
    scope {
        let worker = fork { db.run() }
        defer { db.close(); std.tasks.Task.join_ok<()>(move worker) }
        provide { catalog.BookRepository(sender) } {
            let fields: Vec<(str, str)> = [("title", "Notes"), ("code", "A1")]
            let .Ok(draft) = catalog.validate_book(fields) else {
                fail catalog.Failure.Unavailable
            }
            let row = catalog.LibraryBookStore.create(draft)?
            assert row.title == "Notes"
        }
    }
}
```

The data package uses the SQL service and declares the SQLite adapter
only under test dependencies. A standalone library also lists the
underlying `bsqlite` driver there. A transitive package grant would
require filesystem and standard I/O capabilities at runtime. In a
workspace, the root provides that grant instead. The emitted queries
and migrations use SQLite syntax. The consumer above needs direct SQL and SQLite dependencies.
Supply a persistent SQLite layer in place of `sql.sqlite.Memory` to
keep the data. Close the owner before joining its task, then release
the sender and owner. For a scoped context use
`catalog.BookRepository(sender, verified_scope)`. The caller obtains
the `auth.Scope` through its own account service. The library scopes
reads and writes to that account's subject. The caller must verify the
grant before supplying a scope. A record alone carries no proof of login.

A library accepts `gen.schema`, `gen.embedded` and `gen.context`.
The executable that imports the package owns HTTP routes, authentication,
configuration, migrations, shutdown and release packaging. See the
[consumer test](../../tests/generator/library.py) for an independent
package using the public API.

### Adding a web application to an existing data workspace

Start with a workspace created by `eagle new --library --workspace`.
Its context package may already contain migrations, records, tests
and application changes.

```sh
eagle new archive --library --workspace --binary-id
cd archive
eagle gen.context Library Book books title:unique
eagle plan new.web catalog --typed
eagle new.web catalog --typed
eagle gen.json Library Book books --no-context
eagle deps
eagle test --data
eagle check --web
eagle build
eagle routes --check
```

`new.web` adds `apps/catalog` alongside `pkg/archive`. The web package uses
the existing public context API. `eagle.json` now records `catalog` as the
app name and `archive` as `context_app`. Commands such as `eagle test --data`,
migration inspection, route inspection and subsequent generators use those
names. `--api-prefix PATH` selects a JSON mount. `--db-workers N` limits
the application database workers. [Per-route HTTP worker limits](#limiting-workers-per-route)
apply only to the new web application. The framework revision, ID type, database,
repository wait setting and migration positions come from the library.

If the existing library has scoped records, provide the account service
in the same command. This keeps every migration in place and ensures that
authorization is configured before installing the first private handler.

```sh
eagle new.web portal --auth Accounts User users --persistent
eagle gen.resource Library Book books --no-context
```

Run both commands from the existing library workspace root. Choose the
second example for a library with a private `Book` context. `--persistent`
opts into the [durable account store](#persisting-generated-accounts).
Before adopting existing records, make sure their owner subjects correspond
to accounts in the selected directory. Adding a web package does not
create accounts or transfer ownership of existing rows.

The command checks generator-managed files before installation. It creates
a guide in `apps/catalog/README.md` and leaves the root guide, lock and all
data package files alone. Review and refresh the lock with `eagle deps`.
Standalone libraries and members of an independently maintained workspace
keep their existing layout. This command never moves their files or takes
over another workspace.

### Generating a web application and a separate data package

Use `--split` when you want the web application, database code and
generated tests in one workspace, with a data package that other
programs can also import.

```sh
eagle new shop --split --typed
cd shop
eagle gen.auth Accounts User users
eagle gen.resource Library Book books title code:unique --scope
eagle deps
blood test pkg/shop_data
blood test apps/shop
eagle routes --check
eagle inspect GET /api/books --table
```

Run generators at the workspace root. `eagle.json` keeps the feature
order and Git revision for both packages. A schema or context goes in
`pkg/shop_data`, while handlers, pages and link helpers go in `apps/shop`.
The web application owns the SQLite connection, applies the data
package's migrations, starts the bounded database owner, then shares
the sender with request handlers. Its startup code closes the queue
before joining the owner at shutdown.

For scoped resources, request authentication produces an `auth.Scope`.
The web application supplies it to the data package's repository on
every request. The repository uses that account's immutable public
subject for its SQL predicates and constraints. The service cannot
see incoming cookies, request headers or form data.

The route inspector traces requests across the package boundary. For a
book request, the dispatch stage is in `apps/shop/books_json.blood`,
validation is in `pkg/shop_data/book_schema.blood`, and storage is in
`pkg/shop_data/library_books.blood`. Inspect the generated code and
commit the package lock along with both directories.

`--split` implies a workspace and accepts `--typed`. Choose `--library`
instead if you need only the data package. See the
[integration test](../../tests/generator/split.py) for independent
account ownership checks and package update conflicts.

## Generating resource actions

```sh
eagle gen.resource Library Book books title published:boolean year:integer price:float
eagle deps
eagle test
eagle routes
eagle inspect GET /api/books/42
eagle server
```

`gen.resource` creates both presentations, their shared context, migration
and schema. Choose `gen.json` or `gen.html` with the same arguments for a
single presentation. Add the other presentation later with the context,
model and table names only. `eagle gen.html Library Book books` reuses
the example's existing data layer. Generated modules are ordinary Blood
source under the application package. Inspect a route to follow its
dispatcher, allowlist and repository file.

### Choosing the list size

```sh
eagle gen.context Library Book books title photo:binary --page-size 8
eagle gen.resource Library Book books --uploads photo
eagle gen.pulse Library Book books
eagle guide Book --json
```

Set `--page-size N` when creating a context, including a context created
implicitly by `gen.json`, `gen.html`, `gen.resource` or `gen.pulse`. The
range is 1 to 50 visible records. The default is 50. A smaller value can
reduce work for the first page of large records. It also means additional
round trips to browse the whole collection.

The context records the choice once in `eagle.json`. Later presentations
inherit it. An explicit different value fails before writing files.
The project guide reports `page_size` on the context and each index.
Generated code belongs to the application. Changing a manifest alone
will leave already generated modules using their original sizes.

The list query fetches one extra record to detect another page. JSON,
HTML and Pulse return the last visible ID as the next cursor and start
the next page strictly after that ID. A preloaded list removes the
lookahead before loading its parents. Try
`python3 tests/generator/parent_labels.py build/eagle --check` for a
scoped list with UUIDv7 keys and two parent references.

### Reading fewer fields for browser lists

The ordinary list query loads the complete record. Choose a label with
`--summary FIELD` to fetch a compact row for the HTML and Pulse lists.
For example, a document index can show titles without reading file data.

```sh
eagle gen.resource Library Document documents title scan:binary notes:optional --uploads scan --summary title
eagle gen.pulse Library Document documents --javascript --forms
eagle guide Document --json
eagle inspect GET /documents --locations
```

Choose one public scalar field on a new `gen.context`, `gen.resource`,
`gen.html` or `gen.pulse` declaration. Redacted values, maps, arrays and
binary fields cannot be labels. A missing optional value displays the
record ID. A later browser presentation automatically uses the same
field. Each summary contains the key, version, selected field and any
reference keys declared with `--preload`. The SQL selection skips other
columns. Selecting a label does not change JSON, detail pages or edit
forms. They continue to use the original record and visibility rules.

The generated context keeps its `list` and `get` operations and adds
`summaries` with the same cursor and one extra row for pagination.
With parent lookups, `summaries_with_parents` returns visible child
summaries, the next cursor and, by default, the same full parent maps
as `list_with_parents`. Keep those maps in the domain layer and choose
the display fields with `--labels`. Both summary reads share ownership
checks and deadlines with ordinary reads. If you implement the store
yourself, implement each additional read in your replacement as well.

The [SQLite comparison](../../bench/generator/PAGE_SIZES.md#read-only-the-columns-shown-in-the-browser)
used 50 titles per page. It measured shorter first-page times with
12 KiB photos and mixed results with 12-byte fields.

### Choosing resource paths

Use `--api-prefix` on `new` to set a project default for JSON resources.
The default path is `/api`. A JSON or resource generator can override
that prefix for its own API. Pass `/` to start at the root.

```sh
eagle new office --workspace --typed --api-prefix /api/v2
cd office
eagle gen.json Library Book books title --web Studio.ReadingRoom
eagle gen.resource Library Book books
eagle gen.pulse Library Book books --javascript
eagle gen.json Reports Archive archives title --api-prefix /v1 --web /public-data
eagle deps
eagle routes --check
eagle inspect GET /api/v2/studio/reading_room/books/1 --table
```

The `--web` option adds literal path segments to a presentation.
`Studio.ReadingRoom` becomes `/studio/reading_room`. To choose the
exact spelling, supply an absolute path like `/public-data`.

| Presentation | Collection path |
| --- | --- |
| Books API | `/api/v2/studio/reading_room/books` |
| Books HTML | `/studio/reading_room/books` |
| Books Pulse page | `/studio/reading_room/pulse/books` |
| Archive API | `/v1/public-data/archives` |

The JSON generator takes both options. The HTML, Pulse and auth generators
take `--web`. The combined resource generator accepts both options and
stores the resolved web path on each presentation. When it completes
an existing resource, it inherits the other presentation's namespace.
A Pulse page always uses the same web path as its HTML presentation.
To choose separate JSON and HTML namespaces, generate them individually.

Each segment starts with a lowercase letter. Use lowercase ASCII letters,
digits, hyphens and underscores. There are at most 64 bytes per segment
and 256 bytes per prefix. Numeric captures, query values, escaped
components and host names belong outside these path declarations.

The generator checks known path collisions before writing. Use
`eagle routes --check` to check the compiled table including handwritten
routes. Reverse links, redirects, form actions, generated tests, Pulse
events, client script URLs and OpenAPI paths all use the mounted routes.

A namespace changes paths. It grants no authority. Use `--scope` for
account ownership. Existing handler files, database table names,
package names and route IDs stay in place. Generating a missing
presentation never moves one that is already installed.

Account paths can use a separate namespace. Choose it on the original
auth command, before generating any scoped presentations. When adding
a web application to an existing library, `eagle new.web office --auth
Accounts User users --web Staff.SignIn` makes the same choice.

```sh
eagle gen.auth Accounts User users --web Staff.SignIn --persistent
eagle gen.json Library Book books title --scope
```

This puts the login form at `/staff/sign_in/users/log-in`. Confirmation
and verification emails use links from the compiled route table.
Settings, redirects, sign-out and the optional `/staff/sign_in/users/scope`
follow the same path. The private API stays at `/api/books` with the default
JSON prefix. The namespace adds no aliases and keeps one account service
and session cookie for the application. The handler names stay stable, so
`eagle inspect GET /staff/sign_in/users/confirm` reports `users.confirm_form`.
See the [account route test](../../tests/generator/auth_mount.py) for the
full sign-in, verification and email change sequence.

### Making account ownership the default

Use `--default-scope` when creating the account service to protect future
resources and sockets. It also works with `eagle new.web --auth`.
For example, this application serves private books and public notices.

```sh
eagle gen.auth Accounts User users --persistent --default-scope
eagle gen.json Library Book books title
eagle gen.json News Notice notices message --no-scope
eagle gen.html News Notice notices --no-scope
eagle gen.presence Room --worker
```

The generator stores the default on the auth declaration. Each future
request chooses ownership before generating its schema or socket. A batch
makes the same choice, in command order. The account scope applies to
references, query filters, forms, APIs and subscription checks exactly
as if the generator received `--scope`. Existing declarations stay unchanged.
For an existing public model or socket, supply `--no-scope` on each addition
when the default is private. An implicit request fails if the existing
declaration is public. A public opt-out fails on an existing private
declaration. All channels on a socket share its ownership policy.

Without `--default-scope`, new schemas and sockets retain their original
public default. Existing private schemas and sockets continue to protect
later additions. Account policy never changes a resource's web prefix or
converts an existing database table.

### Linking to generated resources

A generated `Book` resource includes `BookHtmlRoute` and `BookJsonRoute`,
typed route choices for the two presentations. Each helper receives
the application's compiled `routes.Links` table. The framework
checks the route ID, method and captures when it builds the target.

```blood
let edit = BookHtmlRoute.Edit(book.id).to_path(links)?
let location = BookJsonRoute.Show(book.id).to_path(links)?
let page = BookHtmlRoute.Page(50)
let more = page.to_path(links, [("tag", "one & two"), ("tag", "a+b")], "results")?
let origin = routes.Origin.parse("https://example.test")?
let absolute = BookJsonRoute.Index.to_url(links, origin)?
```

A Pulse list adds `BookPulseRoute` with `Index`, `Page` and `Events`.
The last is a POST target. It still needs the session's form fields.
`--javascript` adds `Client` for the script. [`--pages`](#bookmarking-a-pulse-page)
adds the three bookmark variants. Each helper uses the list's web prefix
and the resource's configured key type.

```blood
let show = BookPulseRoute.Show(book.id).to_path(links)?
let editor = BookPulseRoute.Edit(book.id).to_path(links, [("return_to", "show")])?
let add = BookPulseRoute.New.to_url(links, origin)?
```

`Page(50)` uses an exclusive `after=50` cursor. The remaining pairs are
decoded values. The example produces
`/books?after=50&tag=one%20%26%20two&tag=a%2Bb#results`. Use a trusted
origin from application configuration for absolute URLs.

Both presentations support `Index`, `Page(cursor)`, `Create`, `Show(id)`,
`Put(id)`, `Patch(id)` and `Delete(id)`. HTML adds `New`, `Edit(id)` and
`Mutate(id)`. The last variant addresses the POST used by forms with a
method override. Member IDs must be positive. Cursors must be nonnegative.
Passing a second `after` in a list query fails.

`eagle inspect GET /books/7 --table` shows where the application builds
links. To add missing helpers to a project generated with an earlier
CLI, run the following commands from its root.

```sh
eagle gen.links Book --dry-run
eagle gen.links Book
eagle test --route GET /books/7
```

This creates missing helpers and tests for that model’s HTML, JSON and
Pulse presentations. It updates `eagle.json` and the compiled URL inventory
when needed. It leaves older `/live` pages as they were. Existing
handlers and routing declarations stay unchanged. Adopt the methods
in your code where you need them. If your application has changed the
original resource paths, update the generated path expectations to match.

### Choosing which JSON actions to publish

```sh
eagle gen.json Catalog Book books title code:unique --only index,show --conditional
eagle gen.json Inbox Submission submissions body --only create
eagle gen.json Editorial Note notes title --except delete
```

`--only` selects operations. `--except` removes them from the full set.
Use one comma-separated list. Leave both out for ordinary CRUD.
Use these options separately on `gen.json` and `gen.html` to give the
two presentations different operations on the same context.

| Action | HTTP method | Example |
| --- | --- | --- |
| `index` | GET | `/api/books?after=7` |
| `create` | POST | `/api/books` |
| `show` | GET | `/api/books/7` |
| `update` | PATCH and PUT | `/api/books/7` |
| `delete` | DELETE | `/api/books/7` |

The route table, generated link variants, JSON handlers and OpenAPI
document all follow the selection. Enabling a subset keeps the original
numeric ID of each action. `update` includes both partial updates and
full replacement. `--conditional` applies to member routes and requires
at least one of `show`, `update` or `delete`. With no creation or update
action these routes accept no request body.

A successful `create` returns the representation and its ETag. If the
client cannot fetch a member because `show` is disabled, the response
omits `Location`. A client of an update-only or delete-only API needs
another source of the current ETag. Add `show` to let clients fetch it.

The context retains its full data operations. Account access still
requires `--scope`. Restricting JSON routes has no effect on an installed
HTML or Pulse presentation. Repeating a generator cannot silently add a
missing action. To change a published contract, review the generated
source and tests in your application.

Run `python3 tests/generator/actions.py build/eagle --check --test` to
build a split UUID application, execute its generated tests and check
the selected operations over HTTP. Add `--postgres` to exercise the
same operations on a disposable local PostgreSQL cluster.

### Choosing browser actions

```sh
eagle gen.html Catalog Book books title --only index,show
eagle gen.json Catalog Book books --no-context --only create
eagle gen.pulse Catalog Book books --no-context
eagle gen.html Editorial Article articles title --except delete
```

The first three commands give the same records a public list and detail
page, a JSON endpoint that accepts submissions, and a Pulse list with a
manual refresh form. No browser write routes are installed for books.
Choose `--scope` on the initial resource when the records should belong
to the signed-in account. Authentication must already be configured.

For the same subset on both presentations, run one command.

```sh
eagle gen.resource Catalog Guide guides title --only index,show --conditional
```

Both route sets contain only the list and detail pages. The JSON side
also checks HTTP preconditions. A shared selection requires two new
presentations. Use `gen.json` or `gen.html` to add a missing one without
changing an existing one.

Browser selectors take the same five actions as JSON. Selecting `create`
also generates the new form. Selecting `update` includes the edit form,
PATCH and PUT. A deletion needs either `show` for a detail form or `index`
for a form beside each list entry. A Pulse list needs an HTML index. It
links only to installed pages.

Forms share a POST override route on the member URL whenever updates or
deletions are enabled. The controller checks the forgery token first and
returns 405 with the allowed methods if the submitted override requests
a disabled operation. The corresponding direct method is also absent
from the router. An index or detail page without any write actions
accepts no request body.

Successful saves redirect to the detail page when present, then prefer
the index, edit or new page in that order. Removing a row returns to the
index or the app home page.

Run `python3 tests/generator/browser_actions.py build/eagle --check --test`
for a fresh split app with two users, separate HTML and JSON choices, Pulse
navigation, redirects and protected method overrides. Add `--postgres` for
a local disposable PostgreSQL cluster.

### JSON requests

The JSON actions live at `/api/books`. List results contain `entries` and
a nullable `next` cursor. Send the cursor as `?after=ID`. Each page has up
to 50 entries by default. A [context can choose a smaller page](#choosing-the-list-size).
For a new record, POST a JSON object containing the editable
fields. A success returns 201, the record, a `Location` and a versioned
`ETag`. Invalid fields return 422 with per-field issues.

```sh
curl -i -H 'Content-Type: application/json' -d \
  '{"title":"Dune","published":true,"year":1965,"price":9.99}' \
  http://127.0.0.1:4000/api/books
curl -i http://127.0.0.1:4000/api/books/1
```

Use the exact current `ETag` from the response in `If-Match` for a PUT,
PATCH or DELETE of that record. Missing and stale preconditions return
428 and 412 respectively. PUT requires a complete replacement. PATCH
preserves omitted values and validates explicit nulls as blanks. A GET
with a matching `If-None-Match` returns 304. These actions use optimistic
locking. The default routes are public. Use
[account scopes](#private-resources-and-channels) on new resources, or
supply the authorization required by your application.

#### Conditional HTTP requests

Use `--conditional` on a new JSON presentation to handle repeated field
lines, comma-separated entity tags and weak cache validation. This requires
a controller revision that provides
[`preconditions`](../../pkg/controller/README.md#conditional-requests).
Check `eagle.json` and run `eagle pin` and `eagle deps` before adding this
option to an older project. A new generator command leaves existing
handlers untouched. A combined `gen.resource --conditional` request adds
the policy only to its JSON routes.

```sh
eagle gen.json Shelf Edition editions name --conditional
eagle deps
eagle test --route GET /api/editions/1
```

After authorization, the handler loads the record and checks its quoted
version tag. `If-Match` is evaluated first. A strong current tag can match
any member of a list. A weak tag cannot authorize a write. A missing
`If-Match` or `If-Match: *` on PUT, PATCH or DELETE returns 428 because the
action requires a specific version. The database compares the version
again when changing the row.

A matching `If-None-Match`, including a weak tag or a wildcard, returns 304
for GET and HEAD or 412 for a mutation. Malformed conditions return 400.
The OpenAPI document lists both request headers on the member paths.
The collection and browser handlers keep their existing contracts.

### Browser forms

Open `http://127.0.0.1:4000/books` to list, create, inspect, edit and
delete records using native forms. Forms preserve submitted fields on
validation errors, protect mutations with a session token and pass a
version to the repository. A stale form returns 409. A successful write
redirects to a GET and displays a one-request notice.

The session cookie holds encrypted state. By default, the server
generates a temporary key for local development. To keep sessions across
restarts, set `BLOOD_SESSION_KEY` to a private value from
`eagle gen.secret` using the default length. `BLOOD_PUBLIC_ORIGIN`
defaults to the loopback URL for the selected port. Set it to your
canonical origin when using a different hostname. HTTPS enables secure
cookies. Plain HTTP is limited to local origins with an explicit port.

`python3 tests/generator/resources.py build/eagle` exercises both
presentations on a fresh workspace and verifies persistence after restart.

### Uploading small files from an HTML form

A `binary` schema field stores a validated Base64 string. Add
`--uploads FIELD[,FIELD...]` to `gen.html` or `gen.resource` to present up
to four such fields as native browser file inputs.

```sh
eagle new records --split --typed
cd records
eagle gen.auth Accounts User users --default-scope
eagle gen.resource Archive Card cards title photo:binary proof:redact:optional:binary --uploads photo,proof
eagle deps
eagle server
```

Submit `/cards/new` with a file selected. The generated editor sets
`multipart/form-data`. The controller checks the bounded multipart
index, extracts bytes from the original request and encodes them as
Base64 before passing the fields to the same context as the JSON
endpoint. Browser session and form forgery checks apply to every write.
Only the selected fields accept file parts. Duplicate files, empty
named files and text under the same key fail with 400. A file of
12,289 bytes fails with 413. The whole form, including its headers
and text fields, must fit in 65,536 bytes.

Run `eagle inspect POST /cards --locations` to find the decoder.
`eagle openapi` describes each file as binary with `x-min-bytes` and
`x-max-bytes`. A required file makes creation multipart-only. Editors
also accept URL-encoded requests when the current file is retained.
Older projects need a framework revision with `routes.FormPart`
before enabling file controls.

On edit, leave a file control blank to retain its current value. Check
the remove box to clear an optional field. A replacement file and a
remove request on the same field conflict. The ordinary record version
check still rejects stale edits. If validation fails, choose the file
again. Browsers do not let the server repopulate file inputs.

The generated HTML omits file contents from lists, forms and detail
pages. No submitted filename or media type is used for storage.
The JSON endpoint still accepts and returns the usual Base64 string
unless the field is redacted. A redacted field accepts writes and
stays out of responses.

### File inputs in a Pulse editor

Use the same HTML resource for the native form and the HTTP Pulse editor.
After generating `Card` above, the following command inherits the file
controls already chosen on the HTML form.

```sh
eagle gen.pulse Archive Card cards --javascript --forms --pages --validate-on-change
```

For a new model, one command installs both presentations.

```sh
eagle gen.pulse Archive Scan scans title sheet:binary --javascript --forms --uploads sheet
```

The HTML presentation owns the choice of fields. If one already exists,
omit `--uploads`. Use `eagle guide Card --json` to check which fields
are files and which receive draft validation. The HTTP client sends
the selected bytes only when you save. The browser builds the multipart
body from the page's stream and forgery controls plus the editor's row
version, fields, files and optional removal flags. The event handler
uses the same bounded decoder as HTML. A refresh keeps a pending file
selection in the browser. A rejected save that replaces the editor
requires a fresh selection. File values stay out of the rendered page,
history and draft checks.

`eagle inspect POST /pulse/cards/events --locations` reports the HTML
decoder and Pulse writer. This route also accepts URL-encoded events
for reads and ordinary edits. The event type determines which fields
are required. With scripts disabled, the same controls submit to the
ordinary HTML endpoint.

For the stock LiveSocket client choose `--phoenix` when installing the
Pulse editor. For example, in a fresh application run the following.

```sh
eagle gen.pulse Archive Scan scans title sheet:binary proof:redact:optional:binary --javascript --forms --uploads sheet,proof --phoenix --pages
npm --prefix pulse_client ci --ignore-scripts
npm --prefix pulse_client run build
eagle guide Scan --json
```

Each control accepts one file. A change sends selection metadata for
that control on the page channel. It leaves the other inputs in the
browser. Check the byte count and use **Unselect** to discard a pending
file without removing the stored value. Save requests a single-use grant
for each selected file. The stock client sends up to 12,288 bytes in one
chunk on a separate `lvu:` channel. Clients can also send smaller chunks.
See the [file submission benchmark](../../bench/generator/FILE_SUBMIT.md).
The upload handler owns the `lvu:` prefix while the editor is installed.
`eagle guide` lists the fields and both topic patterns. Look in
`registry.blood` for the page owner, membership checks and transfer
limits, and in `scans_pulse_forms.blood` for selection and save policy.

#### Preview a selected image

Add `--image-previews sheet` to the command above to see the chosen
sheet before saving. Use one or more comma-separated fields from the
HTML file controls. For an existing HTML editor, omit `--uploads` and
name its controls directly. Check `image_previews` in `eagle guide Scan
--json`. Older projects need `eagle pin` and `eagle deps` to pick up
`FileState.preview_attrs` before using this option.

The stock LiveSocket hook displays a local image for a selection
reported as PNG, JPEG, GIF or WebP. Changing or unselecting the image
releases its browser URL. The preview uses the field label for alt text.
It sends the usual selection metadata and waits until **Save** for file
bytes. If you set a content security policy, allow `blob:` for images.
Without JavaScript the regular HTML file input still works.

A browser's reported type is only a display hint. This option leaves the
accepted file types and storage rules unchanged. Validate the bytes in
your application before treating an upload as an image.

#### Transfer lifetime

The server keeps the bytes in memory for the current peer and editor.
A transfer can expire after 30 seconds of inactivity. If the connection
drops, a transfer expires or the server replaces the editor after a
failed save, reselect the files. A refresh leaves the draft intact.
The writer sees all completed fields together and uses the same context
and record versions as the native form. With JavaScript disabled the
file inputs still belong to that form. The HTTP event route handles
refresh and close. Files use the ordinary HTML action or the socket.

Custom pages can use the [individual control](../../pkg/pulse/phoenix/FILE_INPUT.md)
or [grouped controls](../../pkg/pulse/phoenix/FORM_FILES.md).

These controls suit small, bounded values. For larger submissions,
custom storage or an incremental reader, see the [upload
package](../../pkg/uploads/). Run `python3 tests/generator/uploads.py
build/eagle --check` for a generated, account-scoped application.
Set `EAGLE_BROWSER=1` to submit the create-only resource and both Pulse
forms in Chromium. The test uses `playwright-core` from `examples/client`
and checks all 12,288 stored bytes with scripts off and on. Use `CHROMIUM_PATH`
to choose a different Chromium executable.

## Generating sockets, channels and presence

```sh
eagle gen.socket User
eagle gen.channel Room
eagle gen.presence Room
eagle deps
eagle test
eagle channels
eagle server
```

The application accepts Phoenix Socket v2 connections and ordinary HTTP
on one loopback port. Either use WebSocket at
`/socket/websocket?vsn=2.0.0&name=reader` or use the Phoenix long-poll
transport at `/socket/longpoll`. `eagle channels` lists topic patterns,
presence support and source files. `eagle routes` continues to describe
ordinary HTTP declarations. The combined socket transport puts ordinary
HTTP on bounded workers, including the health handler. Socket callbacks
stay on the transport owner. Keep them short.

The default socket checks a display name. It **does not authenticate
the client**, including when account routes are present. For private
events, create a [scoped socket](#private-resources-and-channels) or
implement your own session and topic checks. The public room example
supports these decoded Phoenix messages.

```json
["1","1","room:books","phx_join",{}]
["1","2","room:books","message",{"body":"Hello"}]
["1","3","room:books","status",{"status":"away"}]
```

A joined client receives broadcasts on its own topic. With `gen.presence`,
the join also returns a presence snapshot, and membership or status changes
produce diffs. Status accepts `online` and `away`. Adding a channel installs
a default `User` socket when needed. `gen.presence` adds a missing channel
and defaults to `Room`.

### Inspecting socket mounts

A socket has transport paths and channel topics. A client first reaches a
WebSocket or long-poll path, then asks to join a topic. Use `eagle channels`
for topics. To inspect the first step, enable named transport declarations.

```sh
eagle gen.socket User --mounts
eagle deps
eagle routes --transport --table
eagle inspect WS /socket/websocket --transport
eagle inspect POST /socket/longpoll --transport --table
```

Use the same command to enable this on an existing socket. Supply its
actual name, including `User` for one installed by `gen.channel`. The
addition preserves the handler, scope, topic order and worker settings.
It creates `socket_mounts.blood` and adds a `transports` command to
`main.blood`. Preview with `eagle plan --source gen.socket User --mounts`.
An edited entry point stops installation before any files are written.
Older projects need the current startup contract and a framework revision
with [named socket paths](../../pkg/channels/socket/README.md#named-socket-paths).
Rebuild any executable used with `--app`.

Without `--mounts`, generated sockets keep two literal path comparisons
and their original entry point. With it, the listener compiles the mount
table once at startup and the connection callback receives the mount
name `main` on the usual `/socket` paths. No new package or capability is
required for an existing socket. Edit `socket_mounts.blood` to change
the path list, for example to add a polling-only transport.

```blood
priv fn socket_mounts() -> Vec<socket.Mount> {
    [
        socket.Mount.at("main", "/socket"),
        socket.Mount { name: "inbox", longpoll: "/messages/{recipient}" },
    ]
}
```

`eagle inspect GET /messages/42 --transport` now reports `inbox` and
`/messages/{recipient}`. The CLI passes only the encoded path and the
uppercased verb to the compiled application. Its `transports` command
compiles the same declarations as the listener, resolves the path and
prints the declared pattern, mount, transport, verbs, callback and source
files. Neither JSON nor `--table` includes the actual capture, query,
fragment or host. Keep sensitive inputs out of command lines and shell
history. Inspection never starts a listener or runs connection or topic
callbacks. Keep the declaration function pure.

- `WS` denotes a WebSocket upgrade. A plain `GET` does not express an upgrade.
- `GET` and `POST` denote long polling. An `OPTIONS` lookup on a poll
  mount reports `preflight` without adding a fourth inventory row.
- The other `result` values are `match`, `method_mismatch` and `unmatched`.
  A mismatch keeps the selected mount and lists its protocol verbs. These
  results say nothing about headers, allowed origins, authentication or
  the eventual HTTP status.

`eagle routes --info /messages/42 --transport` defaults to `GET`. Use
`--method WS` for an upgrade. `--check`, `--locations` and focused tests
remain HTTP-only. A matching socket path reserves every method before
HTTP dispatch, even when the transport rejects that method. Check custom
paths for overlap with ordinary HTTP declarations. Generator checks can
reserve the conventional paths but cannot see later application edits.
Keep `/socket` for generated Pulse clients that still use it. Mounts share
one callback and topic namespace. Authorize captures and topics in the
application before exposing private events.

## Generating account access and delivery

```sh
eagle gen.notifier Accounts User welcome verify_address
eagle gen.auth Accounts User users
eagle deps
eagle test
eagle server
```

Open `/users/log-in` to request a link. By default the development adapter
writes one local JSON file per delivery under `build/mail`. No email leaves
the server. Read the `body` in the newest file for a test account to open
its confirmation page. Treat the files as private credentials. Never
serve the outbox as public content. Set `BLOOD_MAIL_PATH` to relocate it.
The adapter refuses paths under `priv/static`. On POSIX systems it
creates the mail directory with mode `0700` and messages with mode
`0600`, subject to the process umask. An existing directory with group
or other permissions causes delivery to fail. Use a trusted parent
directory and remove old test messages when finished.

The notifier generator also works separately. It emits one typed
shareable service, a local adapter and named event functions for your
application. The auth generator installs a missing notifier automatically.

An existing 0.0.25 project can run `eagle pin --dry-run`, `eagle pin` and
`eagle deps` to select a framework revision that includes the
[mailer package](../../pkg/mailer/). Use `eagle upgrade` first for projects
still pinned to an earlier compiler.

For private MIME previews in a new application, use this sequence.

```sh
eagle gen.auth Accounts User users --mailer
eagle deps
eagle test
eagle server
```

For a library workspace, `eagle new.web office --auth Accounts User users
--web Staff.SignIn --default-scope --mailer` installs the same preview
in the web application. Account links use the mounted path. The existing
data package has no dependency on mail delivery.

This installs an application-owned `AccountsUserMailer` layer between
the account service and `mailer.Adapter`, the submission interface. A
sign-in request supplies the reader address and link. The layer builds a
plain text message with a new delivery ID and timestamp. The installed
`AccountsUserPreview` adapter writes the wire image to a private `.eml`
file in the same directory. Open it with a mail reader. The sender
defaults to `noreply@example.test`. No network adapter is installed.

`eagle gen.notifier Accounts User welcome verify_address --mailer`
selects the same layers for an independent notifier. A later
`gen.auth Accounts User users` reuses that selection. An existing JSON
notifier is application-owned. The generator refuses to silently change
its delivery service. Different notifiers may use different formats.

Use `mailer.Memory` in tests or supply another adapter at startup. The
generated tests exercise both the development preview and an in-memory
inbox. For durable jobs, persist a unique key, time, sender and original
message and pass them to the generated `accounts_user_prepare_mail`
function. Sending a fresh notification generates a new key. An uncertain
handoff must be reconciled before another attempt. The
[account integration test](../../tests/generator/mailer.py) parses real
previews and uses the links for sign-in and an email change.

The generated [account flow](../../pkg/auth) requests and confirms
single-use links, signs in with an existing password, and exposes session
rotation, password setup, confirmed email changes, sign-out and sign-out
everywhere at `/users/settings`. Following a link displays a confirmation
form. Only a protected POST consumes a proof. Successful sign-in resets
browser state and stores an opaque grant in an encrypted cookie. Use
`current_user(state, now)` to look up the server-side scope on each
protected action. Use the immutable `scope.user.subject` for private
resources. A local numeric user ID can repeat across account directories.
Existing public resources retain their policy when auth is added.

The default directory keeps accounts, grants and proofs in memory in
one process. They disappear on restart. Choose [persistent storage](#persisting-generated-accounts)
when generating auth for a durable directory. Replace `AccountsUserOutbox`
before external use and configure application-specific abuse controls.

A proof URL must stay out of referrer headers. The generated account
pages use `Referrer-Policy: strict-origin`, so the path and query stay
private and browser forms send the real origin on POST. Chromium sends
an opaque origin under `no-referrer`, which the session checker rejects.

### Confirming recent account access

Changing an email address or password requires a recent sign-in. After
twenty minutes by default, the action returns HTTP 403 with forms to
verify the current account by password or email. Open
`/users/reauthenticate` directly to verify in advance. Successful
verification rotates the grant and browser state, then returns the user
to settings. Repeat the change there. The server never saves an attempted
password for later submission.

The verification form gets its address from the current account. An email
verification uses an ordinary one-use sign-in link. Open that link in the
browser that requested it. The verification handler checks a digest from
the encrypted browser session before consuming the link, checks the
returned subject, then retires the previous grant. Treat the proof like
a sign-in credential. Following a link alone never confirms an action.

At `/users/settings`, enter the new password twice. Confirm an email
change using the link sent to the proposed address. Either change retires
other active grants, keeps the same account subject and preserves access
to scoped records. Rotating a token alone does not count as signing in
again. Signing out everywhere also revokes pending links.

On a new project that combines authentication and sockets, `eagle config`
shows an HTTP `response_ms` deadline of 120,000 ms. Socket projects
without authentication retain the 15,000 ms deadline. Applications
using the ordinary endpoint report `null` because this option belongs
to the shared socket listener. Override `BLOOD_RESPONSE_MS` with 1 to
300,000 ms on that listener. Existing applications keep their original
startup code when another feature is added.

In a busy debug build, the ordinary deadline expired during password
setup. The browser received 504 while the worker was still running.
A longer deadline retains the connection longer. It does not increase
the pool size or admission limits. A proxy or client timeout can still
expire first. Allow time for the configured password work throughout
the request path. Check account state before retrying a timed-out
change, because an operation already in progress can commit.

If a handler exhausts its full time budget or cannot seal the cookie,
it asks the account store to revoke a newly issued grant. The handler
cannot detect an earlier client disconnect, time spent waiting in the
queue or a response lost during transmission. Undelivered grants in
those cases remain subject to normal expiry, session limits and
revocation. The server keeps account storage open until workers drain.

For a generated `User`, the handlers and tests live in
`user_verification.blood` and `user_verification_tests.blood`. The native
tests advance a test clock through the recent-access limit. The scoped
browser test uses two JavaScript-disabled browser contexts to exercise
both verification methods, email changes and revocation. No service
outside the disposable project receives mail.

## Packaging a release

```sh
eagle gen.release
eagle deps
eagle test
eagle release
```

The optional generator writes `RELEASE.md`, an application-owned settings
check and a test. With or without those files, `eagle release` compiles a
native executable under `build/release` and packages the project manifest
and dependency lock beside it. Review the bundle and copy it to a
compatible host. The application runs without Eagle installed. Supply
settings separately. Never package an environment file or local outbox.

For an app named `messenger`, run `./messenger release.check` inside
the bundle before serving. The generated check covers persistent database
paths for SQL applications and HTTPS origins and session key lengths for
applications with cookies. It cannot establish production readiness.
Adapt `release.blood` to enforce your deployment requirements.

Run `python3 tests/generator/extras.py build/eagle` from the framework
checkout for release, notification, account and channel checks.

### Adding a container image

```sh
eagle gen.release --docker
eagle deps
eagle test
eagle release
docker build --network=none -t messenger:local .
docker run --rm --network=none --read-only messenger:local config
```

Generate the recipe on its own or add it to an existing `gen.release`
installation. The latter retains your settings check and release guide.
The project must use the current generated runtime. The commands through
`eagle release` require no Docker installation. Build on Linux with an
architecture and C library compatible with the target runtime. The default
base is `debian:trixie-slim`. Set the build argument `RUNTIME_IMAGE` to a
reviewed digest for a repeatable base.

The generated `.dockerignore` admits only the native executable and public
assets from the release bundle. The process runs as user and group 65532.
The binary binds to loopback unless `BLOOD_BIND=0.0.0.0` explicitly selects
all container interfaces. Invalid or empty settings fail `release.check`
and server startup. The generated `CONTAINER.md` shows private storage,
migration, signal handling and a host loopback port mapping. Keep account
data, database files, secret keys and mail outside the image.

Run `python3 tests/generator/deploy.py build/eagle` to exercise the plain,
database and socket startup paths without Docker. Set `EAGLE_DOCKER_TEST=1`
to also package a native release and run an isolated, read-only container.
The optional check pulls the base image when needed. It publishes no ports
and removes the temporary image and container afterwards.

## Generating Pulse lists

Use `gen.pulse` for a new list. The CLI still accepts `gen.live` in older scripts. New applications get `/pulse` URLs. The [upgrade guide](../../docs/pulse-upgrade.md) covers apps that already serve `/live` URLs, including how to preview changes and preserve existing routes.

```sh
eagle gen.pulse Library Book books title --javascript
eagle deps
eagle test
eagle server
```

Open `/pulse/books`. Each page renders up to 50 records and a link to the next
page. Add a record at `/books/new` in another tab. `gen.pulse` creates the
HTML forms, context and schema if needed. Omit the field definitions when
reusing an existing schema.

By default the form button posts to `/pulse/books/events` and redirects
back to an updated list. With `--javascript` the generated application
also serves a small script. It asks for changed regions every five seconds
while the page is visible and on manual refresh. Each request uses the
session's forgery token and a random stream ID. A stale revision receives
a complete snapshot. Matching revisions transfer only changes to the
[rendered list](../../pkg/pulse). These are HTTP requests. The page works
without a channel or browser package.

The generated registry holds up to 128 streams per resource in the local
process. One in-flight request owns a stream while it renders. A second
request for that stream receives 503. Other tabs can render independently. Each stream has five minutes of idle lifetime. Reopening a
page mounts a fresh stream. At capacity the server reclaims expired
streams and returns 503 if all remaining streams are busy. Each refresh
queries the database, even if nothing changed. Choose the interval and
limits for the application. [Enable push](#refreshing-a-pulse-list-after-a-write)
when a five-second delay or redundant queries are costly.

Run `python3 tests/generator/pulse.py build/eagle` for HTTP checks on an
independent application. Set `EAGLE_BROWSER=1` to also drive Chromium with
JavaScript disabled and enabled. This optional test uses `playwright-core`
from `examples/client`. Set `CHROMIUM_PATH` if needed.

### Using the Phoenix LiveSocket client

Choose this when the browser should receive changed rows on a channel.
The generated application owns the JavaScript, its npm lock and the
two modules it serves. The framework and server use Blood only.

```sh
eagle gen.pulse Library Book books title --javascript --phoenix --push
eagle deps
eagle test
npm --prefix pulse_client ci --ignore-scripts
npm --prefix pulse_client run build
eagle server
```

Visit `/pulse/books` at `BLOOD_PUBLIC_ORIGIN`. Open `/books/new` in
another tab and save a book. The database owner signals `pulse/book`.
The first tab requests a refresh on its own `lv:eagle-…` channel, a
bounded worker reads the page through the repository, and the browser
receives a LiveView diff. WebSocket and long polling share this path.
One connection carries both memberships. `eagle channels` lists both
topics. `eagle guide Book` points to the page, browser source and
`PULSE_CLIENT.md`.

Without `--push`, a visible list requests a refresh every five seconds.
With it, a one-minute check reconciles missed notifications. The Refresh
button also works when scripts are disabled or the modules are absent.
It submits a protected POST and follows a redirect to the current cursor.
The generated list uses HTML resource links for new and existing rows.

Add `--forms` at generation time for an [inline editor](#editing-on-the-pulse-page).
For example, in a new application run the following before the dependency
and asset steps.

```sh
eagle gen.pulse Library Book books title:unique notes:optional --javascript --phoenix --forms --push
```

Add and Edit open a form on the same page. The channel worker remembers
the selected row. Save and Delete carry a forgery token, the editor's
revision and the version of the row. A refresh replaces changed rows
and keeps the editor. A validation error replaces the form and advances
its revision. A second submit from the old form cannot repeat the write.
A conflicting edit from another tab requires reopening the row.

The server retains the last rendered form for a reconnect. Unsaved
keystrokes can be lost. After an interrupted save, check current data
before submitting again. This protection ends when the page expires.
Without JavaScript, following a link or submitting the form uses the
ordinary HTML routes. Add [`--validate-on-change`](#checking-one-field-as-it-changes)
to check public fields over this same socket. Add [`--pages`](#bookmarking-a-pulse-page)
to give each panel a URL.

The generator adds `gen.assets` and a routed socket with channel workers
when needed. It keeps existing application files. An existing socket
must use the same account scope as the list. Keep the `/socket` mount,
the `lv:eagle-` topic prefix and the `priv/static/pulse/` asset directory
available. Public connections use the display name `pulse`. Account
connections use the encrypted browser cookie and check the grant again
before reading a page. The socket URL carries no page ticket or forgery
token. A join checks the origin in the page URL, list path, ticket,
forgery token and account against the server-held state. The GET sets
the cursor. The channel cannot select a different dataset.

A process retains up to 128 pages per resource, each with one connection
and a five-minute idle timeout. A reconnect receives a full render. Reload
after a restart or an expired session. Use `socket_worker.blood` to tune
admission and timeouts. When selecting events explicitly, the registry
also schedules `event`, `cids_will_destroy` and `cids_destroyed` on this
pool. The latter two acknowledge removal of rendered regions. The queue
and worker limits apply across all channels. Keep the two npm build
commands before `eagle digest` or `eagle release` so the browser modules
are included in the deployment.

Run the [generated app checks](../../tests/generator/pulse_push.py)
with `--phoenix` and `EAGLE_BROWSER=1`. Repeat with `--scope` for a split
application, private rows, UUID keys, inline edits and disconnect-aware HTTP reads.

### Refreshing a Pulse list after a write

```sh
eagle gen.pulse Library Book books title --javascript --push
eagle deps
eagle server
```

Open `/pulse/books` in one tab. Create a book at `/books/new` in another.
The database owner signals a successful write. A WebSocket delivers a
`refresh` event with an empty payload, and the first tab posts its normal
refresh to `/pulse/books/events`. The server checks access and the stream
revision and returns the changed rows. The editor, if enabled, keeps its draft.
No channel event can create, change or delete a row.

Choose the browser behavior when adding the Pulse presentation.

| Flags | How the page gets current data |
| --- | --- |
| None | The Refresh button submits the ordinary form. |
| `--javascript` | The visible page checks every five seconds. |
| `--javascript --push` | The page checks on join, after writes and every minute while visible. An unavailable socket falls back to five-second checks. |
| `--javascript --phoenix` | [LiveSocket](#using-the-phoenix-livesocket-client) receives channel diffs every five seconds. |
| `--javascript --phoenix --push` | The same socket signals writes and carries diffs, with a one-minute reconciliation interval. |

Add `--forms` to either client for the [inline editor](#editing-on-the-pulse-page).
If scripts are blocked, the ordinary form still works. Push adds one
socket per page and a heartbeat every 15 seconds. It requires a routed
socket. Eagle creates a socket if needed and keeps existing handlers.
Run `eagle guide Book` to find the topic and `eagle channels` to see
the topics the application serves. The public name is `pulse/book`.

For a private schema, create the account feature first. Add `--scope`
when declaring a new private schema. Only a scoped socket can carry
these hints. The server looks up the signed-in account at join time and
selects its internal subscriptions. Private and public lists can share a
scoped socket, in which case anonymous readers of public pages use HTTP.
A join never accepts an account identifier from the client. Each HTTP
refresh checks access again.

The generated database owner calls its `WriteEvents` service after a
successful create, update or delete, even if the caller has timed out.
The web layer supplies `PulseBroadcast`, which publishes a local hint.
Reads and rejected writes stay silent. When a list renders parent labels,
writes to those parent models also wake the list. Two references to the
same parent model use one subscription.

Delivery is best effort. The publisher queue holds up to 128 messages or
64 KiB. An overloaded queue, a disconnected browser, a write through
another process or direct SQL can leave the page behind until its next
check. A connected tab groups notifications for 75 ms and keeps at most
one follow-up read behind a busy form. Rejoining reconciles the current
page without resending any mutation. A durable record of events would
require a separate store.

```sh
EAGLE_BROWSER=1 python3 tests/generator/pulse_push.py build/eagle
EAGLE_BROWSER=1 python3 tests/generator/pulse_push.py build/eagle --scope
```

The second run uses two accounts, a split data package, UUID keys,
a worker-backed channel and a SQLite write held past the HTTP deadline.
See the [browser adapter](../../examples/pulse/CLIENT.md#listen-for-a-write)
for the application-owned client. The [paired browser measurements](../../bench/generator/README.md#refreshing-a-pulse-page-after-another-client-writes)
cover the idle cost and the delay before another tab sees a new row.

### Editing on the Pulse page

For a resource with normal HTML writes, opt into the browser editor when
you install the Pulse presentation.

```sh
eagle gen.pulse Library Book books title:unique notes:optional --javascript --forms
eagle deps
eagle server
```

On `/pulse/books` the Add and Edit links open an inline editor. Save
and Delete update the current page and announce the outcome. The server
renders every form and validation error. A refresh reuses the editor
region and replaces changed rows, so a draft survives polling. Without
JavaScript the same Add and Edit links open the ordinary HTML pages.
Existing HTML presentations must expose index, create, update and
delete with generated links and context constraints. Show is optional.
Use `--scope` for a private resource. Reusing a private schema preserves
the account checks automatically.

`books_pulse_forms.blood` calls the same context as the ordinary pages.
For channel submissions see [the LiveSocket editor](#using-the-phoenix-livesocket-client).
The rest of this section describes the HTTP client.

The browser submits the editor's field values and row version separately
from the Pulse stream's ID, forgery token and revision. The request body
limit for this resource's events rises to 64 KiB and 256 fields. The
128 KiB frame budget still covers the list and editor together. Redacted
inputs are blank on edit and never appear in server frames. An empty
redacted input on update keeps the stored value.

A stale stream revision gets a snapshot before any database operation.
A stale row version returns a conflict notice and requires reopening the
editor. A write whose reply misses `--db-wait-ms` after starting can
still commit. The server consumes the Pulse revision and prepares a
warning for the next synchronization. An editor which loses its connection
blocks automatic retries and native resubmission until it reconnects.
Check current data before trying an uncertain write again. This protects
one in-memory stream. A new page, another browser or a process restart
cannot deduplicate earlier commands.

```sh
EAGLE_BROWSER=1 python3 tests/generator/pulse_forms.py build/eagle --check
python3 tests/generator/pulse_forms.py build/eagle --check --scope
```

The second command runs a split project with UUID keys and two accounts.
It holds a real SQLite write lock to test recovery after an unconfirmed
database command.

### Checking one field as it changes

```sh
eagle gen.pulse Library Book books title:unique notes:optional --javascript --forms --validate-on-change
```

Choose this when you want [feedback during editing](https://github.com/phoenixframework/phoenix/blob/v1.8.19/priv/templates/phx.gen.live/form.ex.eex).
After a 300 ms pause, the client sends the field name and its value.
By default it posts to the resource's event URL with a forgery token
and `event=validate`. Add `--phoenix` to use a `validate` hook on the
connected page instead. The worker checks page membership and answers
only for the open editor. It needs no additional HTTP request.

Only one check runs at a time. The editor
associates messages with the input, leaving focus and the draft in place.
A newer edit or a submit cancels an older check. A failed check leaves
ordinary saving available.

The handler repeats the browser checks and returns JSON with the schema
messages for that field. It skips file inputs, redacted fields, row lookups and
uniqueness checks. An empty array only means this check passed. Save
validates the complete form, checks the version and writes the row.
Validation requests leave the stream revision alone. Without JavaScript,
the ordinary HTML form checks on submission.

### Bookmarking a Pulse page

```sh
eagle gen.pulse Library Book books title:unique notes:optional --javascript --forms --pages
eagle deps
eagle routes --check
eagle guide Book --json
eagle server
```

`--pages` adds three GET routes alongside the list, following the
[Phoenix resource generator](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/mix/tasks/phx.gen.live.ex).
The generated list stays visible while the selected panel changes.
An existing HTML presentation must expose show as well as the normal
editing actions. Each route uses the resource's existing scope and web
prefix. Find the complete list in `page_routes` in the guide.

| Bookmark | Panel |
| --- | --- |
| `/pulse/books` | List and Add link |
| `/pulse/books/new` | New book |
| `/pulse/books/7` | Public fields of book 7 |
| `/pulse/books/7/edit` | Edit and delete controls |

Following Edit from a detail page adds `?return_to=show`. Cancel and a
successful update then return to that book. Other destinations return to
the list. A malformed ID produces 400. A well-formed ID outside the
current account or no longer in storage produces 404 on a direct visit.
Opening a bookmark always starts a fresh stream.

The [optional client](../../examples/pulse/CLIENT.md#bookmark-an-editor)
uses the server's rendered address after an accepted update. Back and
Forward restore the chosen panel. Changing pages discards unsaved edits.
A refresh updates the rows and an open detail panel while preserving an
open form. Use `--push` to refresh on writes or `--validate-on-change`
to check a draft. Both options can coexist with page URLs.

For [LiveSocket](#using-the-phoenix-livesocket-client), add `--phoenix`.
The same links issue `live_patch` events. The worker accepts only this
resource's addresses and keeps the account and list cursor of the opening
GET. Selecting a different list cursor requires a new GET. The worker
checks the current selection when the socket rejoins. Saving replaces the
editor's address with the list or detail URL, so Back cannot replay the
submission. A stale form's revision cannot write after changing panels.

With scripts blocked, links still load these addresses. Save and Delete
post to the resource's ordinary HTML actions and follow their redirects.
The ordinary HTML and JSON paths are unchanged.

```sh
EAGLE_BROWSER=1 python3 tests/generator/pulse_forms.py build/eagle --check --pages --push
EAGLE_BROWSER=1 python3 tests/generator/pulse_forms.py build/eagle --check --pages --scope
EAGLE_BROWSER=1 python3 tests/generator/pulse_push.py build/eagle --check --phoenix --scope
```

## Private Vitals dashboard

Use `gen.vitals` to inspect request activity in a generated application.
Start with a project that has [accounts](#generating-account-access-and-delivery). Skip the
first command below if you have already installed them.

```sh
eagle gen.auth Accounts User users
eagle gen.vitals
eagle deps
eagle test
BLOOD_VITALS_EMAIL=operator@example.test eagle server
```

Sign in at `/users/log-in` as the configured operator, then open
`/vitals`. The page works without JavaScript. Its Refresh link takes
a new sample. JSON and Prometheus open the same measurements in
machine-readable formats. Use your mounted account URL when you have
chosen a different login path.

| GET route | Response after authorization |
| --- | --- |
| `/vitals` | Illustrated dashboard with duration histogram, requests, errors, overflows and route timings |
| `/vitals/metrics.json` | One [process snapshot](../../pkg/vitals/README.md#meaning-of-a-sample) with disjoint histogram buckets |
| `/vitals/metrics` | Prometheus text with cumulative buckets |

The generated `request_vitals.blood` file belongs to the application.
At startup `vitals_operator` normalizes one address with the account
package. An unset variable leaves every report closed with 404.
A malformed value stops startup and fails `release.check` without
echoing the address. Restart the process to change the operator.

For each request the server resolves the current account and calls
`vitals_allowed` before copying any counters. A signed-out visitor gets
401. A different account or a conflicting Origin gets 403. Responses
are private and disallow caching. Access follows the **verified email
address**, so reassignment of that address also transfers access.
Replace the policy with a check on the immutable account subject or
your role service when that is the intended boundary. Keep the
check common to all installed reports. An unauthenticated Prometheus
scraper cannot read this export.

The [meter](../../pkg/vitals/) records completed dispatches, active work
and transport outcomes since startup. A dashboard visit counts as active
until the handler returns. Inline handlers have no worker delay sample.
Request values, cookies and query strings never become labels. Declared
route patterns are visible, so keep sensitive literals out of them.
`VITALS_ROUTES` bounds the route table at 128 series by default. Combined
totals include excess routes. Closing the dashboard leaves the meter
running. The counter updates still have a cost when access is disabled.

This feature can be generated before or after `gen.logger`. Both
observers receive the same application event. It works with shared
HTTP and socket listeners. WebSocket frames have a separate lifecycle.
For direct use without account generation, authorize the endpoints in
your own application and pass a sample to the [dashboard renderer](../../pkg/vitals/view/).
An older application needs a dependency pin that includes
`pkg/vitals/view` before adding this feature.

```sh
EAGLE_BROWSER=1 python3 tests/generator/vitals.py build/eagle
EAGLE_BROWSER=1 python3 tests/generator/vitals.py build/eagle --combined --failures
```

The combined run uses persistent accounts, a split data package, a
Pulse subscription, a channel worker, request logging and deployment checks.

### Count reported failures

Use `--failures` on a new dashboard or add it to an existing one.
If your project predates the [failure counters](../../pkg/vitals/#separate-failure-causes-from-response-codes),
update its framework dependencies with `eagle pin` and `eagle deps` first.

```sh
eagle plan gen.vitals --failures
eagle gen.vitals --failures
eagle deps
eagle test
```

The generator adds `failures: true` to the meter settings in
`registry.blood`. The operator policy, route IDs and any existing
worker reservation stay in place. This works independently of
`--admission` and can be combined with `--sockets`. Socket events have
their own counters.

The endpoint reports a missing route automatically. To mark a deliberate
refusal in an application callback, use
`tx.reject(http.Response.empty(403))` and take the early return. For a
typed error handled at the HTTP boundary, use
[`tx.resolve`](../../pkg/endpoint/failure.blood). If a later callback
redirects the client, Vitals can still show the original cause under
the route. Selecting a 403 response directly counts a 4xx without
inferring a rejection. The test app exercises both choices.

The JSON report gains `total.failures`, `unlabelled_failures` and
`counts.failures` per retained route. The Prometheus export adds three
series for each retained route, one per cause. The feature records no
application error payloads. Configure the [request logger](#bounded-request-logging)
to see the original and final status for one request.

### See worker refusals

If your project predates per-route activity in Vitals, run `eagle pin` and
`eagle deps` first to update the worker observer and dashboard together.

```sh
eagle plan gen.vitals --admission
eagle gen.vitals --admission
eagle deps
eagle test
```

After installing accounts, use this flag on its own or with `--sockets`.
It can extend an existing request dashboard. Repeat the command after
updating the dependency pin if your dashboard already counts refusals
but lacks per-route activity. The generated listener
wraps HTTP worker admission before dispatch. The account check, operator
policy and routes stay unchanged. Set [route worker limits](#limiting-workers-per-route)
separately if several routes compete for the same pool.

The dashboard adds **Active / peak** and **Refused** columns.
The [activity gauges](../../pkg/vitals/README.md#see-requests-while-they-run)
include handlers still running on each declared route. Requests waiting on a
queue and refused submissions do not occupy a handler. A route's first
active request can appear before it contributes to the response count.
This costs one extra label lookup at dispatch. The default dashboard
tracks only total active and peak counts.

For projects created with startup version 3, this option also measures
[worker requests in flight](../../pkg/vitals/README.md#see-how-many-worker-requests-are-outstanding).
The listener counts successful offers until it collects their replies or
aborts. This includes waiting requests and the dashboard's own worker
pool, if reserved. Reading the dashboard can itself raise the count.
Compare `occupancy.peak_in_flight` with `http_budget.total.max_in_flight`
from `eagle config --explain` when checking whether a single listener
has reached its admission limit. Activity and occupancy are sampled
separately. Their difference cannot establish a queue length.

The **Refused** column counts submissions declined at admission. A worker refusal can appear
on a route with zero completed requests. The note below the table shows
the in-flight count and limit at the last refusal. Both may describe one
route, a group of routes or the entire pool. These counts can overlap
with transport overflow. A 503 returned by a handler belongs to the
application error count. A queued job that expires before dispatch
contributes to neither. With `--max-worker-delay-ms`, that last case has
its own **Expired** column after the first missed deadline. The server
returns 503 with `Cache-Control: no-store`. A worker checks the age
before dispatch. With per-route queues, [the listener](../../pkg/endpoint/keyed/#skip-expired-requests-when-a-slot-opens)
can also skip expired requests when a route slot becomes available.
See [Vitals](../../pkg/vitals/README.md#see-requests-that-expired-before-dispatch)
for JSON and Prometheus fields.

The example below keeps one handler busy, waits for a 503 on that
route and checks activity, the limit and refusal count as the verified
operator, before and after releasing the handler.

```sh
python3 tests/generator/route_workers.py build/eagle --admission
```

### Keep Vitals reachable during a burst

When every worker is serving or waiting on an ordinary request, the
dashboard can queue behind the same work you want to inspect. Reserve a
worker for Vitals when access during overload justifies the capacity cost.

```sh
eagle plan gen.vitals --reserve-worker
eagle gen.vitals --reserve-worker
eagle deps
eagle config --explain
```

This option includes `--admission`. It can extend a request dashboard
that already measures refusals. It updates the generated startup checks
and registry. It preserves the application’s operator policy. Install
accounts first and configure `BLOOD_VITALS_EMAIL`. The reservation still
consumes capacity when the operator address is unset.

One HTTP worker and one in-flight slot come out of the configured totals.
For example, `BLOOD_WORKERS=4 BLOOD_MAX_IN_FLIGHT=8` leaves three workers
and seven slots for other work. The pools never borrow from one another.
A second simultaneous dashboard or scrape can receive 503 even when
the ordinary pool is idle. With `--route-workers`, per-route limits apply
inside the remaining budget. Startup rejects fewer than two workers and
per-route limits that exceed the remaining capacity.

Both `eagle config` and `eagle config --explain` show `vitals_workers`
and `vitals_max_in_flight`. The reservation uses the IDs of the request
dashboard and exports, plus the socket dashboard and exports if installed.
Unrelated routes, including login, use the ordinary pool. Inline routes
keep bypassing both pools. An operator should sign in before overload.

Each diagnostic request still goes through account checks. An unauthorized
request can occupy the reserved worker while those checks run. The queues
share the listener, runtime and any downstream account or database services.
Keep diagnostic routes private.

```sh
python3 tests/generator/reserved.py build/eagle
python3 tests/generator/reserved.py build/eagle --shared --sockets
python3 tests/generator/https.py build/eagle --layout combined --route-workers --reserve-worker
```

### Add socket activity

After installing accounts and a socket, run the commands below. A
channel or a Pulse page with `--push` or `--phoenix` already installs a socket.

```sh
eagle plan gen.vitals --sockets
eagle gen.vitals --sockets
eagle deps
eagle test
```

This installs both dashboards in a fresh app with those prerequisites.
If the request dashboard already exists, it leaves your
`request_vitals.blood` and tests alone. Both reports use the operator
policy in that file. Start with `BLOOD_VITALS_EMAIL` as above, then open
**Sockets** on the request page or follow **Requests** back. The socket
routes work without browser scripting.

| GET route | Response after authorization |
| --- | --- |
| `/vitals/sockets` | Local connections, memberships, queue usage and recent events |
| `/vitals/sockets/metrics.json` | One [diagnostics snapshot](../../pkg/channels/diagnostics/) |
| `/vitals/sockets/metrics` | Prometheus counters and gauges with fixed labels |

The listener copies at most 256 connections and 1,024 memberships every
100 ms and retains 32 recent events. The defaults live in the generated
registry. Memberships can lag behind a join. Check `inventory.truncated`
before treating an empty row set as conclusive. The [renderer](../../pkg/channels/diagnostics/view/)
identifies sockets and channels by local numbers. It never needs an
account ID, topic, cookie or message body. The request meter remains
separate. Without `--sockets` there is no socket sampling or extra
dashboard dependency. For an older project, update to a revision with
`pkg/channels/diagnostics/view` before installing this option.

## Bounded request logging

```sh
eagle gen.logger --dry-run
eagle gen.logger
eagle deps
eagle server
```

By default the generated listener uses `endpoint.Silent`. Installing the
logger replaces it with `logger.Observe` and adds `access_log.blood`. That
file belongs to your application. Subsequent generators preserve edits to
the `AccessLog` policy and `ACCESS_LOG_CAPACITY`. This generator requires a
framework revision with `pkg/endpoint/logger`. Older worker-only sockets
also need the `socket.Requests.worker_reply` hook. Use `eagle pin` and
`eagle deps` first if your application predates these features.

The policy selects severity from the response status. A request contributes
a JSON record with the method, declared route pattern, request ID, status,
timing and byte counts. The record excludes path parameter values, query
parameters, request headers, cookies and bodies. Change `finish` to return
`.None` to suppress a route such as `/health`. Keep it cheap since it runs on
the request lane. The socket transport uses the same observer for HTTP
requests. For a route miss the pattern is empty. The `worker_timed` flag
distinguishes a measured worker delay from an inline response. The HTTP
listener and newly generated socket listeners answer `/health` inline.
Channel events and socket frames have separate lifecycles.

With a [worker delay limit](#refusing-work-that-waited-too-long), a
request that expires before dispatch produces `endpoint.expired` at
warning level. That record includes the method, declared route pattern,
503 status, delay, limit and retry interval. No request ID was allocated.
Override [`expired`](../../pkg/endpoint/logger/) on the application policy
to select a different level or suppress the warning.

A background consumer writes to standard error. If its queue of 256 entries
fills, further records are discarded instead of stalling unrelated requests.
Graceful shutdown waits for the writer and emits an `access_log.loss` JSON
summary when records were discarded or the sink reported drops. A permanently
blocked sink can delay shutdown. Keep draining stderr and use a separate
durable service if every record must survive a crash.

On Linux, `python3 tests/generator/logging_test.py build/eagle --both` builds
a regular app and a split app with a socket listener. It holds the log pipe
full while sending HTTP requests on one and four runtime threads. It checks
loss counts, privacy, worker timing, shutdown drain and behavior when the
reader closes the pipe.

### Logging socket events

```sh
eagle gen.channel Room
eagle gen.logger --sockets
eagle deps
```

Once the application has a socket, `--sockets` can install both log
policies or add `socket_log.blood` to an existing request logger.
It preserves edits to `access_log.blood`. Both policies write to the
same queue. On older worker-only socket applications this option also
selects the routed HTTP adapter, so routes marked inline run on the
listener. Choose a revision containing
[`pkg/channels/diagnostics/logger`](../../pkg/channels/diagnostics/logger/).

The [socket policy](../../pkg/channels/diagnostics/logger/observe.blood)
selects lifecycle changes, failures, overload and drain progress. It skips
individual dispatches by default. A connection record contains an opaque
peer ID and a transport. A join adds a channel ID. Neither contains names,
references, topics, cookies, query strings or message contents. Change
`SocketLog.event` to narrow the selection. Keep that callback short because
it runs on the socket owner.

Without a dashboard the listener collects up to 256 observations per turn.
With `gen.vitals --sockets`, the listener forwards the existing Vitals
batch to the policy. The dashboard and logs share one observer in either
installation order. A `socket.dropped` warning reports missed observations
before filtering. The final `access_log.loss` separately counts offers lost
to the shared writer and errors at the sink. Heavy socket activity can
crowd out HTTP records even when clients see successful responses.

The [generated listener test](../../tests/generator/logging_test.py) also
checks event selection, privacy and shutdown with WebSocket and long polling.

## Mounting public files in the application

```sh
eagle gen.assets
eagle deps
eagle test
eagle digest
eagle server
```

Open `/assets` for a preview that links to `priv/static/app.css`. The
stylesheet references `mark.svg`. The generated module `public_files.blood`
mounts `/assets/*file` on bounded HTTP workers. Add public files under
`priv/static` and use `asset_url(site, "/app.css")` to look up a versioned
URL in application code. The site reads `cache_manifest.json` once at
startup. Without a manifest it serves originals without precompression.
Restart after digesting or cleaning. Use `eagle dev` for a separate
development file server with reload events.

With `gen.assets` installed, `eagle release` copies only source assets and
rebuilds the fingerprints and compressed sidecars in a private staging
directory. Use `eagle release --zstd --deflate` to include both additional
encodings. Add `--no-gzip` to skip the default gzip files. The generated
app serves files up to 16 MiB. A changed file
during packaging can fail the build. Keep the public tree stable and
allow a single writer while building.

Each successful release replaces `build/release` with a fresh bundle.
An existing release for this application moves to a uniquely named
`build/release-*.previous` directory. Review and remove old copies when
they are no longer needed. Keep runtime databases and the outbox outside
the bundle. The output directory is for packaging. Deploy the finished
bundle separately before starting the server.

`python3 tests/generator/stack.py build/eagle` checks an external workspace
with a generated account service, notifier, room channel, presence,
browser and JSON resources, Pulse lists, public files and a native release.
The test holds a SQLite write open and confirms that an independent
Pulse session, a room join, the sign-in form, public files and the health
route still respond. Set `EAGLE_BROWSER=1` for the additional browser checks.

## Serving and fingerprinting public files

```sh
eagle dev priv/static 4001
eagle digest priv/static
eagle digest.clean priv/static --keep 2 --age 3600
```

All three commands default to `priv/static` and work outside a generated
project. Choose a **public-only directory**. The development server
listens on loopback and exposes its contents over HTTP. Keep the project
root, secrets and local mail elsewhere.

- `eagle dev [ROOT] [PORT]` starts the [static development server](../../pkg/devserver)
  on port 4001 by default. The metadata scan interval defaults to 200 ms.
  Set `--poll-ms N` between 10 and 60000 to tune it.
- `eagle digest [ROOT]` writes [fingerprinted files](../../pkg/assets),
  compressed sidecars and `cache_manifest.json`. Local CSS references
  and source map links use the new names. Add `--zstd` or `--deflate`
  independently. Use `--no-gzip`, `--no-vsn` or `--no-rewrite` to disable
  gzip, version parameters or rewriting. The [file server](../../pkg/staticfiles/)
  selects a representation from the new manifest on startup.
- Use `eagle digest [ROOT] --output DIR` or `-o DIR` to place the
  [whole site](../../pkg/assets/#publish-to-another-directory) under
  another root. Sources stay intact. Rebuilds reuse that directory's
  manifest. A conflicting original stops the build. Prefer a fresh
  destination if the input tree has removed files.
- `eagle digest.clean [ROOT]` removes tracked old generations after one
  hour by default and keeps up to two prior versions per source. Choose
  `--age SECONDS` and `--keep COUNT` to change the limits. Use `--all`
  by itself to remove the manifest and every tracked generation. Original
  files and copied originals remain. You can specify the cleanup directory
  with `--output DIR` or `-o DIR` instead of the positional path. Both
  cleanup modes remove retired sidecars. Run builds and cleanup with a single writer.

To reload a browser on file changes, include the following in a development
page. This remains an application choice. The default server accepts
cross-origin subscriptions from `http://127.0.0.1:4000` and
`http://localhost:4000`. Repeat `--origin URL` to supply a replacement list.

```js
const source = new EventSource("http://127.0.0.1:4001/__eagle/reload")
source.addEventListener("reload", () => {
  source.close()
  location.reload()
})
```

`python3 tests/generator/assets.py build/eagle` exercises fingerprinting,
cleanup, serving and reload notifications.

## Rebuild the application during development

Run `eagle server --watch` in the generated project after `eagle deps`. Edit a Blood file. The old server continues to run during compilation. A failed build leaves it running. On success the watcher drains the old process and launches the new build. An exit in the first 500 ms triggers one restart of the previous binary. A successful replacement disconnects clients and clears in-memory state. The watcher does not undo changes to persistent data.

```sh
eagle server --watch --poll-ms 200 --settle-ms 150 --drain-ms 5000
```

The flags above are the defaults. Polling accepts 20–60,000 ms, settling 0–60,000 ms and shutdown 1–120,000 ms. SIGINT and SIGTERM also stop an in-progress build. This command needs a POSIX host. See [source discovery and process ownership](../../pkg/devserver/reloader/README.md) for limits. Use `eagle dev` for static browser reload.

### Refresh a browser after the app starts

Use a separate loopback port for the duration of the watch session.

```sh
eagle server --watch --reload-port 4002 --origin http://localhost:4000
```

Point the development page's `EventSource` at
`http://127.0.0.1:4002/__eagle/reload` and handle `reload` as in the file
example above. A new connection receives `ready`. Ignore that event to
avoid a reload loop. The watcher sends one `reload` when a build starts
serving after the startup guard and any readiness check. This includes
the first launch and a successful rollback, since both create a fresh
process. A failed compilation, stale output or rejected candidate
produces no reload. A reconnect with a stale event ID requests a refresh.

By default the extra listener serves only the event stream and a revision at
`/__eagle/status`. It starts before any builds or watcher commands.
Choose a free port from 1 to 65535, separate from the app and any static
file server. The allowed origins follow `eagle dev`. Repeat `--origin`
for each exact cross-origin page. Without `--reload-port`, the command
opens no extra port. It never edits HTML or installs scripts. If the site
sets a Content Security Policy, allow the reload origin in its development
`connect-src` directive.

### Inspect a development build

A failed build can leave an older version running on the application
port. Enable the development report to check which build succeeded.

```sh
eagle server --watch --reload-port 4002 --build-report
```

Open [the report](http://127.0.0.1:4002/__eagle/build) even if the first
build failed. The page requires no scripts. It shows the current build
attempt, whether a process passed startup and the next action. A compiler
failure can include a line and column. Read the terminal for the file,
source and diagnostic text. These stay out of the report and event stream.
Only enable this listener in a trusted development environment. Programs
on the same machine can read it. Restrict browser origins with `--origin`.

The [JSON snapshot](http://127.0.0.1:4002/__eagle/build.json) reports the
same state. A browser that already listens for reloads can also observe
`build` events. They carry the same fields and leave the last event ID
unchanged. Fetch the snapshot after reconnecting to recover missed
progress. Act only on `reload` to refresh the application.

```js
source.addEventListener("build", event => {
  const {attempt, phase, serving, location} = JSON.parse(event.data)
  const label = serving ? "serving" : "waiting"
  const point = location ? ` at line ${location.line}, column ${location.column}` : ""
  document.querySelector("#build").textContent = `${attempt} · ${phase} · ${label}${point}`
})
```

The [watcher test](../../tests/generator/watch.py) checks both modes, a
failed first build, a retained running process, superseded source,
rollback, reload revisions and cleanup during compilation.

### Check a replacement before accepting it

A process can survive startup while a dependency is unavailable. To make
that condition trigger a rollback, pass one `--ready-check`. In this
example the application provides the executable `bin/ready`.

```sh
eagle server --watch --ready-check '{"program":"./bin/ready","args":["/health"],"timeout_ms":5000}'
```

The command runs once after the initial 500 ms guard on every launch,
including a rollback. It can retry within its deadline. Exit zero to
accept the server. A failed check, missing executable, timeout or server
exit stops the candidate and tries the last good build once. The checker
gets literal arguments and the inherited environment. Its input and
output are disconnected. Keep secrets out of command arguments.

This is a development check. The new process can accept connections
before the check finishes. Replacing it again cannot undo side effects.
[Readiness options and cleanup](../../pkg/devserver/reloader/#application-readiness).

### Run application tools with the development server

Pass one `--watcher` JSON object per command after `server --watch`. This
is optional. The application chooses its frontend tooling. This example
assumes an executable called `my-asset-tool` is on PATH and the project
has a `web` directory.

```sh
eagle server --watch \
  --watcher '{"program":"my-asset-tool","cwd":"web","args":["--watch","style sources"],"max_restarts":2}'
```

The program receives each argument literally, with no shell expansion.
Commands share the inherited environment and output streams. Use
foreground tools that can run without standard input. They start before
the first compilation and survive application replacements. A successful
exit finishes the command. On failure, the default is up to three retries
at 2,000 ms intervals. Set `max_restarts` to zero for no retries. Set
`restart_ms` for a different delay. The [reloader](../../pkg/devserver/reloader/#application-watchers)
documents limits, process groups and shutdown. Keep credentials out of
arguments and logged output.

## Run the generated application over HTTPS

**Use test data and test keys.** Blood's TLS library is experimental
and unaudited. This command changes the generated listener for this app.
It requires an identity on every start. Ordinary projects continue to
serve plain HTTP unless you install this feature.

```sh
eagle new shelf
cd shelf
eagle gen.https
eagle deps
eagle gen.cert localhost
export BLOOD_TLS_CERT="$PWD/build/cert/cert.pem"
export BLOOD_TLS_KEY="$PWD/build/cert/key.pem"
eagle server
```

From the app directory in another shell, try
`curl --cacert build/cert/ca.pem https://localhost:4000/health`.
Your client must trust this test authority and use the name in the
certificate. Do not install the generated test authority system-wide.

The default browser origin is `https://localhost` on `BLOOD_PORT`.
For another DNS name, set `BLOOD_PUBLIC_ORIGIN` to the exact HTTPS
origin, including any nondefault port, without a trailing slash. The
host selects the identity during the handshake. The same public origin
governs browser cookies, form checks, links in email and authenticated
socket connections. A generated browser release requires an explicit
origin and stable session key for `release.check`.

The [negotiated listener](../../pkg/endpoint/http2/) serves HTTP/1.1
and HTTP/2 on the same port. When you add a channel, WebSockets upgrade
over HTTP/1.1 and long polling works over either protocol. The request
worker budget, inline health route, linked database reads, channel
workers and optional observers are shared. `BLOOD_RESPONSE_MS` bounds
the wait for a worker reply, defaulting to 15 seconds or 120 seconds
when authentication is installed. A timeout cannot undo a committed
write. The HTTP/2 adapter buffers requests and replies within its
[configured byte limits](../../pkg/endpoint/http2/options.blood).

`secure_transport.blood` and its tests belong to the application. Edit
them to select the identity differently. The generated policy rejects
a key path in `priv/static`. Keep all test keys outside public directories,
version control, images and release archives. Mount them separately
if you use a container. Startup and `release.check` read the identity
without printing file paths or key material. Missing or malformed
credentials stop startup before opening the listener or migrating data.
A successful load checks the local configuration. Use a verifying client
to check trust, validity dates and the requested hostname.

[Generated HTTPS checks](../../tests/generator/https.py) exercise both
HTTP versions. The combined layout signs in over TLS, reads the private
Vitals dashboard and opens a Pulse subscription from Chromium.

## Creating a development certificate

**Use only local test keys and test data.** Blood's
[TLS package](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/tls)
is pre-alpha and unaudited. This command issues a short-lived test identity.
It does not install any system trust settings.

```sh
eagle gen.cert
blood build transports.main --dev -o build/transports
build/transports https build/cert/cert.pem build/cert/key.pem
```

Try `curl --cacert build/cert/ca.pem https://localhost:4443/health` from
another terminal. Use `ca.pem` only for the local client that needs it.
Keep `key.pem` private. Never commit private keys or serve their directory.
The [HTTPS transport](../../pkg/endpoint/https) reads the certificate and
matching server key at startup.

`eagle gen.cert [HOST] [--dir DIRECTORY]` accepts one DNS name or IP address
and defaults to `localhost`. It creates a new private directory, defaulting
to `build/cert`. A second invocation must choose a new directory. It uses
Blood's X.509 writer to create a one-use P-256 authority and one matching
server certificate valid for seven days. The authority's private key stays
in memory only. Expiration requires a new identity and a new client trust
file.

Run `python3 tests/generator/cert.py build/eagle build/transports` with
both binaries built to verify a TLS 1.3 handshake and pooled requests.

## Persisting generated accounts

```sh
eagle gen.auth Accounts User users --persistent
eagle deps
eagle test
eagle server
```

Use `--persistent` when generating the account service to keep accounts,
single-use links and grant revocations across restarts. The adapter uses
the [account journal](../../pkg/auth/kv) with stable write batches. One
server process owns the directory until its workers drain. A second server
cannot open the same database at the same time. Inspection and release
checks do not open it.

The default private directory is `var/APP/accounts`. Set `BLOOD_AUTH_PATH`
to a dedicated directory on durable storage for a release. Keep the same
private `BLOOD_SESSION_KEY` across restarts to retain browser cookies.
Without a stable key, users must sign in again even if account records
survive. The journal does **not** encrypt files. Protect email addresses
and password verifiers with filesystem permissions, and keep the journal
and message outbox outside any public root. The generated service checks
that the account and mail directories are separate and outside
`priv/static`. On POSIX it creates them with mode `0700` and refuses
existing directories accessible to the group or other users.

A failed write causes the instance to refuse further account operations.
Stop the server, resolve the storage issue and restart. A failed logout
returns 503 and retains the browser session so the user can retry. No
successful sign-out is reported before the journal accepts the revocation.

`python3 tests/generator/persistent.py build/eagle` drives real forms with
Chromium and the test dependencies from `examples/client`. It terminates
the disposable server after confirmed writes and verifies proof redemption,
session recovery, single-use links and revocation after restart.

## Private resources and channels

Opt in when creating a schema or socket. These commands create a shared
account directory, a private list, browser and JSON actions and a private
channel that reports online status.

```sh
eagle new garden --workspace
cd garden
eagle gen.auth Accounts User users --persistent
eagle gen.pulse Library Book books title --scope
eagle gen.json Library Book books
eagle gen.presence Room --scope
eagle deps
eagle test
eagle server
```

Sign in at `/users/log-in`. The development outbox stores a single-use
link under `build/mail`. Follow it privately and confirm the sign-in.
Open `/books/new` to create a record or `/pulse/books` for the Pulse list.

- `--scope` works with `gen.schema`, `gen.context`, `gen.resource`,
  `gen.html`, `gen.json` and `gen.pulse`. Each additional presentation
  inherits the ownership policy in the schema. Public resources can
  coexist in the same app. Generating a second presentation cannot
  convert an existing public table into a private one. An application
  that needs such a change must migrate and assign existing rows.
- A protected action loads the encrypted cookie, looks up the current
  account grant, then binds that account to the request's repository.
  The repository passes the immutable public subject to the database
  owner. Every read, update and delete filters by that subject. Missing
  and foreign records both produce 404. Inserts use the verified subject,
  and the model's editable fields and response omit it. An index on
  the subject and row ID supports paginated lists.
- An authenticated client can read `GET /users/scope`. The response
  contains `subject` and `csrf_token`. Supply the cookie on each request
  and send the forgery token as `X-CSRF-Token` on JSON writes. Never
  put the token in URLs, application logs or topic names. A supplied
  Origin has to match `BLOOD_PUBLIC_ORIGIN`. Browser and Pulse forms
  verify their hidden token. Pulse streams are private to the account,
  browser session and tab.
- Use `gen.socket --scope`, `gen.channel Room --scope` or
  `gen.presence Room --scope` to create a scoped socket. Every channel
  on that socket follows the same policy. Join `room:<subject>` using
  the signed-in browser's cookie, with the subject from `/users/scope`.
  Presence and messages display the subject. The generated socket
  verifies the grant before a join, action, resumed long poll or queued
  delivery. A restarted connection must authenticate again. A long poll
  also requires the original transport token. The browser must send a
  matching Origin or, on a same-origin poll, `Sec-Fetch-Site: same-origin`.
- The listener, channel workers and Pulse workers check grants through
  `SocketSessions.resume`. It tries the account mutex and never waits
  for an account operation or journal commit. If the store is busy, a
  grant it has already verified stays valid until it expires or a
  revocation finishes. Unrelated account activity neither closes an
  open channel nor drops a finished worker reply. If the clock moves
  back past the earliest time a grant was verified, only the store can
  accept it.
- `SocketAccounts` wraps the account service and settles those verified
  grants before a logout, renewal, sign-in, password or email change
  returns. After an uncertain commit it discards all of them. Call
  `auth.Accounts` for every account change. Binding `auth.Persistent`
  or `auth.Memory` separately bypasses this step, so a revoked grant
  could still pass while the store is busy.
- A busy store cannot vouch for a grant it has not verified yet. The
  listener then refuses a new connection, and the client can retry
  with backoff. A worker releases the lock and retries until the event
  deadline or cancellation. The handler runs at most once, after
  authorization.
- Expiry, logout or revocation closes the transport (WebSocket code 1008
  when possible) and requires a new sign-in. A final `phx_close` ends
  just that channel and requires a new join or a page reload.

New scoped sockets record `session_reads` and `session_grants` in the
socket options in `eagle.json`. Older projects retain their original
wiring because the socket and worker modules belong to the application.
Without `session_grants`, a busy store can close a valid connection or
channel, or lose a worker's reply. To adopt the fix, generate the same
scoped socket and features in a temporary project with the current CLI.
Port the socket lookup and `SocketAccounts`, their tests, any worker
changes and the matching `registry.blood` and `eagle.json` changes
together. Preserve custom policies and run `eagle doctor` and `eagle test`.

Keep the journal, signing keys and resource database together when
backing up an application. The default memory account service forgets
its subjects on restart, leaving existing private records inaccessible.
Even with persistence, replacing an account directory cannot grant an
unrelated user access to records by reusing an old numeric ID.

Run `python3 tests/generator/scoped.py build/eagle` from the framework
checkout with the Chromium test dependencies installed to exercise two
independent users against an external generated app.

## Typed fields, unique values and references

Generators validate the declaration before writing any files. They
normalize submitted values before sending a typed command to the
repository. JSON and browser submissions use the same validation.

```sh
eagle new reading
cd reading
eagle gen.auth Accounts User users --persistent
eagle gen.resource Library Author authors name:unique external_id:uuid:unique born:date state:enum:draft:active --scope
eagle gen.resource Library Book books title:unique author_id:references:authors issued_at:utc_datetime --scope
eagle deps
eagle test
eagle server
```

The association target must already have a generated schema. Both tables
must have the same ownership policy. Public rows reference a parent ID
using the project's integer or UUIDv7 key type. Private rows reference a pair consisting of the authenticated
subject and the parent's ID. SQLite enforces the pair, so even direct
repository calls cannot attach a private book to another account's author.
The child migration creates the parent index when necessary for
framework-managed tables. An [external table](#using-existing-sqlite-tables)
must supply its own index. Existing parent migrations retain their checksums.

A trailing `:unique` creates a database constraint, including with
`:references:TABLE:unique` for a one-to-one association. The constraint
covers all rows in a public table and one subject's rows in a private
table. The generated owner checks for conflicting records only after
a database refusal. Missing and unavailable parents produce the same
field error. The response never includes another record's values.

Expected validation failures return 422 with field errors. JSON clients
receive an `errors` array. Browser forms display each error next to its
control. A referenced parent cannot be deleted. A new generated context
reports that conflict with 409. Existing user-owned contexts keep their
original error handling until edited. Add a `sql.Error.ForeignKeyViolation`
case there if an older parent context needs to report the same conflict.

A date uses `YYYY-MM-DD`. A UTC datetime requires a complete RFC 3339
timestamp including the offset, for example `2025-02-01T09:00:00+01:00`.
UUIDs accept either case in the standard hyphenated form. The stored
text uses lowercase. Enums take two to 32 unique lowercase identifiers
and render as a select box. The word `unique` is reserved for the
modifier. Fields are required by default. Embedded values support the same
types except references and database-only constraints.

Run `python3 tests/generator/fields.py build/eagle` to verify generated
forms, concurrent uniqueness, private associations and public references
against a native SQLite application.

### Loading parent records

Use `--preload` when creating a context to get a page and its referenced
records in a single request to the database owner. List the foreign key
field names. A model may have several references to the same table.

```sh
eagle new catalog --library --workspace
cd catalog
eagle gen.context Library Author authors name --scope
eagle gen.context Library Book books title author_id:references:authors editor_id:optional:references:authors --scope --preload author_id,editor_id
eagle deps
eagle test
```

The [library consumer](../../tests/generator/associations.py) starts a
database owner and passes its sender and a verified account scope to the
generated repository. Inside that service scope, a page can be read with

```blood
provide { catalog.BookRepository(sender, principal) } {
    let page = catalog.LibraryBookStore.list_with_parents(0)?
    let titles: Vec<str> = []
    for book in page.entries {
        let author = page.by_author_id.get(book.author_id)?
        titles.push("${book.title} by ${author.name}")
    }
    titles
}
```

Each `BookWithParents` has up to 50 entries ordered by ID and an optional
`next` cursor for the next call. Start at `std.Uuid.nil()` on binary ID
projects. Their maps use the canonical UUID text stored in each row.
The generated `list` and `get` methods keep their original signatures and
cost. To add a web presentation later, use `gen.json` or `gen.html` with
the same context and model. Generated HTTP responses omit related records unless an HTML or Pulse
index explicitly selects visible fields. Domain records can contain
private fields, so choose the fields to display explicitly.

The owner uses one transaction for the page. SQLite uses a deferred read
snapshot and PostgreSQL uses serializable isolation. One statement reads
the books. Each reference field with at least one parent adds a single
statement, even when every book uses a different parent. A page with
authors and no editors therefore takes two statements. A page with both
takes three. An empty page needs just one. The generated code checks the
same account subject on all scoped reads. The second page can observe
changes committed between calls.

Choose these relationships before generating the context. To reuse an
existing schema, pass `--no-schema` and the field names to `gen.context`.
The generator rejects attempts to overwrite an existing context.

### Showing related names on a list

On a preloaded context, choose one visible field for each reference
you want to display. A labelled index uses `list_with_parents` or, with
[a compact row](#reading-fewer-fields-for-browser-lists), `summaries_with_parents`.
Both fetch parent records in batches.
The following commands create both the native HTML index and the Pulse
list with author and editor names.

```sh
eagle new reading --split
cd reading
eagle gen.context Library Author authors name contact:redact
eagle gen.context Library Book books title author_id:references:authors editor_id:optional:references:authors --preload author_id,editor_id
eagle gen.pulse Library Book books --labels author_id:name,editor_id:name --javascript --forms
eagle deps
eagle server
```

The list at `/books` and the Pulse list at `/pulse/books` display the
chosen fields next to each book. The list omits absent associations
and blank labels. If an editor’s name changes, the next Pulse refresh
sends the changed rows and preserves an open editor. Updating a book
still requires the foreign key and current record version. Inspect the
list route to find the exact preload operation.

The option belongs to `gen.html`, `gen.pulse` and the new HTML portion
of `gen.resource`. Each command only affects the presentations it creates.
A Pulse presentation added to an existing HTML index has its own list
of labels. JSON responses, detail pages and forms keep their regular
fields. The generator rejects redacted references, redacted parent
values, further references, maps, arrays and binary values. Scoped
preloads use the authenticated account for both sides of the association.
An ordinary preload reads complete parent records into memory. Only the
selected values reach the generated lists.

### Select fewer columns from a parent

When a parent has large fields, request just its key and one public
label on summary pages. Here an author can have a large portrait. A
book list needs only the author's name and the editor's nickname.

```sh
eagle new press --split
cd press
eagle gen.context Library Author authors name nickname:optional portrait:binary
eagle gen.context Library Book books title author_id:references:authors editor_id:optional:references:authors --summary title --preload author_id:name,editor_id:nickname
eagle gen.pulse Library Book books --labels author_id:name,editor_id:nickname --javascript
eagle guide Book --json
```

A reference followed by a colon and a column selects two fields for
the parent map. For example, `summaries_with_parents` now maps author
IDs to `BookAuthorIdSummary` rows with `id` and `name`. The SQL query
omits the portrait. The normal `list_with_parents` still returns full
`Author` records. You can mix both forms in one context, for example
`--preload author_id:name,editor_id` keeps complete editor records.
See the [SQLite measurements](../../bench/generator/PAGE_SIZES.md#load-only-the-parent-label)
for 51 different authors with small and large photos.

Declare the columns with `--summary` when creating the child context.
The browser still chooses which labels to show. A label that names
a different column on a narrowed reference fails during generation.
In the project guide, look for `parents[].summary_column` on the
context. Ownership filters, page order and the number of queries
remain the same.

Run `python3 tests/generator/parent_labels.py build/eagle --check` for
a split application with UUIDs, a custom parent key, two accounts and
a paginated list of 51 books.

### Optional fields

```sh
eagle gen.resource Library Book books title edition:optional:integer:unique notes:optional
eagle gen.json Library Review reviews book_id:optional:references:books rating:optional:enum:poor:good labels:optional:array:string
```

An optional field has type `Option<T>`. For example `notes:optional`
becomes `Option<str>`. Use the prefix on the type, including for maps,
arrays, enums and references. For a hidden optional value put `redact`
first, as in `internal:redact:optional:map`. The generated OpenAPI
description marks a nullable input as optional. Each visible field appears
in the JSON response, with `null` for absent data.

| Input | Create or replace | PATCH |
| --- | --- | --- |
| Omitted | Store SQL `NULL` | Keep the previous value |
| JSON `null` or blank text | Store SQL `NULL` | Clear the value |
| `false`, `0`, `[]`, `{}` | Validate and store the supplied value | Validate and replace the value |

The blank check runs after trimming. Browser forms omit the HTML
`required` attribute on optional fields. Empty visible controls clear
their values. As with required hidden fields, a blank hidden control on
a browser edit preserves the prior value. Use an explicit JSON `null`
to clear a hidden optional value.

On SQLite and PostgreSQL a nullable unique column permits multiple nulls.
A populated reference still has to identify an accessible parent.
An external table declared with `--no-migration` must also permit nulls
in those columns. The PostgreSQL check rejects a unique index with
`NULLS NOT DISTINCT` on an optional field, which would limit the table
to one null. A scoped optional foreign key also needs `MATCH SIMPLE`
(the default) so a row can have an owner and no parent. Startup rejects
`MATCH FULL` for this combination. Single-column references can still use
either mode. Verify the expected declarations with `eagle tables`.

Projects created before the `MATCH SIMPLE` check keep their existing
generated files. Adding another table enables the check only for the new
declaration. Run `eagle storage.upgrade --dry-run` to preview the
updated catalog query and `eagle storage.upgrade` to install it. Use
`eagle plan --source storage.upgrade` to inspect the new declarations.
The upgrade affects projects with an external PostgreSQL table containing
a scoped, optional parent reference. It checks the original registry
and `eagle.json` before writing. Locally edited files block the upgrade.
It leaves the compiler version, dependency lock, migrations and table
contents alone. Rebuild the application to use the new check.
Changing an existing column requires an application-owned migration and
corresponding model, form and JSON edits.

`python3 tests/generator/optional.py build/eagle --both --test` checks
fresh SQLite and PostgreSQL applications, including mapped tables,
database rows, restarts, forms, HTTP updates and OpenAPI. The PostgreSQL
run uses the disposable cluster fixture under `tests/library`.

### Array fields

```sh
eagle gen.resource Gallery Album albums tags:array:string positions:array:integer ratings:array:float
```

Provide native arrays in JSON. A request body for this resource can be
`{"tags":["piano","live"],"positions":[1,3],"ratings":[4.5]}`. In a browser
form enter a JSON array such as `["piano","live"]` in the matching control.
An empty array `[]` is a supplied value. A missing field on creation,
`null` or an array with more than 64 items fails validation. Each string
must have 1 to 255 characters. Its whitespace and case are preserved.
The request body limit continues to apply across all fields.

Generated contexts pass typed vectors to the owner. SQLite stores encoded
JSON in a `TEXT` column. A unique constraint compares that encoded array
as a whole, in order. Keep the same encoding for external writers.
Per-field parsers reject malformed and oversized stored data. This
representation works well when reading and writing an entire short list.
Use a separate related table if the application needs a reference,
index or constraint on each element.

Run `python3 tests/generator/arrays.py build/eagle` to check typed arrays,
form errors, JSON updates, parent fixtures and a restarted database.

### Keeping fields out of generated responses

`:redact` hides a field from generated readers and debug output.
**The value remains in SQLite in its original form.** Use the account
service for passwords. Apply encryption or avoid storing a value if your
domain requires stronger protection.

```sh
eagle gen.resource Library Note notes content:redact title contact:unique:redact
eagle gen.pulse Library Note notes
```

The validator requires redacted fields when creating records. A full
JSON replacement also requires them. A JSON PATCH keeps omitted values.
Browser forms use empty password controls. Leave a control blank on an
edit to retain its stored value. That edit fetches the existing record
and still checks its version on the update.

Generated JSON responses include only public fields, the record ID and
version. In a typed project the input schema describes redacted fields
and the response schema omits them. HTML detail pages and Pulse updates
exclude the values. Lists label a row with its first visible field or
its public record ID. Validation messages identify the affected field.
An ordinary uniqueness or reference failure can still disclose that a
submitted value conflicts with another record in the same scope.

The generated Blood record, validated draft and field projection mask
these fields in `std.text.show` and omit automatic JSON serialization.
Application code can still access them directly. Keep them out of custom
renderers, logs, metrics and traces. Generated tests check the formatter.
Run `python3 tests/generator/redaction.py build/eagle` for the browser
form, API, OpenAPI, Pulse page and database checks.

Use `value:redact` for text or combine the modifier with a scalar type,
as in `pin:integer:redact`. For enums, place it before the type, as in
`state:redact:enum:draft:ready`. The prefix also works for references,
for example `author_id:redact:references:authors`. This avoids confusing
the modifier with the final enum choice or table name.

## Typed OpenAPI documents

Choose `--typed` when creating an application that needs machine-readable
JSON field descriptions.

```sh
eagle new shop --typed
cd shop
eagle gen.json Inventory Product products name:unique code:uuid listed_on:date state:enum:draft:available
eagle deps
eagle openapi >openapi.json
```

The generated `products_json.blood` file owns the public descriptions and
the resource handlers. Keep them aligned when editing custom fields. The
`openapi` command combines these descriptions with the routes returned
by the application, without opening a database or starting the listener.
The normal request path carries no extra schema objects.

A JSON resource with all actions has four components. `ProductInput`
requires each non-optional editable field for creation and replacement. `ProductInput.Patch` permits
omitted fields and rejects null in required fields. `Product` includes the
database ID and optimistic locking version. `ProductPage` contains entries
and a nullable cursor. Scoped endpoints declare the required session cookie.
Their writes also declare the `X-CSRF-Token` header. Ownership keys stay
out of public object definitions.

This option selects version two of `eagle.json`. Use a framework revision
with `routes.openapi_with` if supplying a custom `--rev`. Ordinary projects
and earlier version-one files retain their existing documentation entry
point and type names. Repinning an older project preserves its format and
does not rewrite application-owned files.

Run `python3 tests/generator/typed.py build/eagle` from the framework
checkout to build an independent application and check its exported
contract against its generated resources.

### Adding response contracts

To describe the generated JSON responses in the same OpenAPI document,
install the optional exporter once, after adding a JSON resource to a
typed application.

```sh
eagle plan --source gen.replies
eagle gen.replies
eagle openapi >openapi.json
```

The plan changes the OpenAPI call in `main.blood`. An edited entry point
stops installation before any writes. Review the plan and keep your local
changes. The generated `api_replies.blood` file belongs to the application.
Future generators maintain the handler policies in `registry.blood`
without replacing that file. Changes to a handler's behavior should be
reflected in its policy and tests.

The exporter uses the actual route IDs, enabled actions and response
types. A create response lists `Location` only if a show route exists.
Record successes and a 304 list `ETag`. A 204 or 304 has no JSON body.
A 422 points to `Eagle.Validation` and its list of field issues. The
other documented errors use `Eagle.Error`, with `code` and `message`.
Private resources include 401 and 403. All JSON actions bound the
query and Accept header, so even a read can return 413. A timed
repository can report a 503 with `X-Command-Outcome: not-started`.
A 504 with `X-Command-Outcome: unconfirmed` means the operation can
still finish. Read current state before attempting another write.

The contract covers generated controller outcomes. Listener limits,
proxy errors, route misses and custom branches may produce other replies.
The exporter only runs for `openapi` and leaves normal requests unchanged.
Use a framework revision containing
typed replies
when supplying a custom `--rev`. In an older typed application, pin an
updated revision and run `eagle deps` before installing this feature.

Run `python3 tests/generator/replies.py build/eagle --check` to compare
the exported responses against an independently built application.

## Bounded channel work

Channel callbacks normally run on the socket owner. Pass `--worker` to
`gen.socket`, `gen.channel` or `gen.presence` to add a separate bounded
pool for application messages on that socket. It also applies to topics
added before or after the command. Existing projects need a framework
revision containing `pkg/channels/workers`. Run `eagle pin` to adopt the
CLI's revision after reviewing the upgrade.

```sh
eagle gen.auth Accounts User users --persistent
eagle gen.presence Room --scope --worker
eagle gen.channel Feed
eagle deps
eagle channels
eagle server
```

The generator adds `socket_worker.blood`, its tests, and the optional
[`channelwork` package](../../pkg/channels/workers). Edit the worker file
to change the event list, capacities or handler. Later generators leave
that file untouched. The default moves `message` off the owner while
joins, `echo` and presence status stay synchronous. `eagle channels` lists
the selected events, worker count, queue and result limits, and timeout
for each topic. An empty list selects all application events.

To enable a pool without adding another topic, repeat the command for
the existing socket, channel or presence with `--worker`. For example,
`eagle gen.channel Room --worker` keeps the current room handler intact.
After installation edit `socket_worker.blood` to change the policy.

Two worker tasks share a budget of sixteen messages, with at most four
admitted for any one channel membership. Messages on one membership run
in order. Direct callbacks can overtake queued work. A full pool returns
a correlated `busy` error. The deadline is three seconds, including queue
time. Check `ctx.cancelled()` between steps and bound external operations.
A task that ignores cancellation can keep its slot and delay shutdown.

On a scoped socket the worker checks the account grant and hands the
public subject to the topic handler. Waiting to verify a busy grant uses
the same worker slot and deadline as the event. The owner rechecks
membership and the current grant before delivery. Recheck authorization
at any external commit point. Dropping a late response cannot undo an
earlier external side effect.

Run `python3 tests/generator/channel_workers.py build/eagle` to exercise
admission limits, heartbeats, ordered results and long polling against
a generated application. The test edits its own handler to introduce a
slow request. `tests/generator/scoped.py` exercises two signed-in users
with private channels and grant revocation.

## Add a migration to an existing schema

Use a fresh migration for an index, additive column, or data change.
Start with a generated schema and save the SQL in a regular UTF-8 file.
For example, given a generated table `books` with a `title` column, create
`books_index.sql` with the following contents.

```sql
CREATE INDEX books_by_title ON books (title);
```

```sh
eagle plan --source gen.migration index_book_titles --sql books_index.sql
eagle gen.migration index_book_titles --sql books_index.sql
eagle migrations
eagle test
eagle build --frozen
```

`gen.migration` writes a new Blood source file next to the schema. It
registers the migration in the project ledger and in the database owner.
In a split workspace only the data package receives new code. The SQL
file is read at generation time and embedded as a raw string. Keep the
generated Blood source in version control. Keep line endings consistent
across builds, since they contribute to the checksum. Later edits to the
original SQL file have no effect. The label must be a unique lowercase identifier
of at most 48 bytes. Scripts accept up to 256 KiB of UTF-8 without NUL
bytes. Use SQL statements that can run within a transaction and leave
transaction control to `sql.migrate`.

On PostgreSQL, provide `--sqlite local.sql` if the migration needs
different SQL for in-memory SQLite tests. Supplying one script uses the
same text for both providers. Test the PostgreSQL branch against a
disposable cluster before deploying. The generated SQLite tests cover
only the SQLite branch.

`eagle migrations` lists declared version numbers, names, and generated
source paths in JSON without connecting to the database. Versions can
have gaps because web declarations also reserve ledger slots. Review and
back up the target database before applying SQL. `eagle migrate` and
`eagle server` apply pending scripts. Each migration and its corresponding
checksum are committed in one transaction. Editing applied SQL causes a
checksum error at startup. Add another forward migration for corrections.

`eagle tables` describes the generator's declared schema. It does not parse
or apply arbitrary SQL. Update application-owned records, queries, forms,
and tests explicitly if a migration changes their contract. An added
column should allow old code to keep writing during a rolling deployment.
Use a default or allow null values until all writers know the new column.
For externally managed tables the existing checks run before migrations,
so an application migration cannot repair an already incompatible table.
Generated SQLite tests normally initialize external fixtures after running
migrations. To write a script that uses one of those external tables,
provision the test table before calling `migrate()` in those tests too.


### Comparing the compiled migrations to the database

`eagle migrations` reads the project ledger offline. To compare what
the application would apply with the database's own records, install the
status command after generating the first schema. This opt-in updates
the generated registry and project ledger. Keep older migration files
unchanged.

```sh
eagle gen.migration_status --dry-run
eagle gen.migration_status
eagle build
eagle migrations --status --app ./build/catalog
eagle migrations --check --app ./build/catalog
```

Replace `catalog` with the application name. Omitting `--app` builds the
current project first. A release can run its own `migrations.status`
or `migrations.check` command. Build a fresh executable after adding
a migration. A previously built binary reports only what it contains.

Both commands emit the same JSON array. Each entry has an integer
`version`, the declared `name` and one `status`. A successful report exits
zero. Check mode exits one if any row differs from `applied`.

| Status | Meaning |
| --- | --- |
| `applied` | The version, name and checksum match. |
| `pending` | A declared migration is still unapplied. |
| `out_of_order` | A higher version is already applied while this version is missing. |
| `changed` | The compiled script has a different checksum from the applied version. |
| `renamed` | The version and checksum match but the migration name differs. |
| `unknown` | The database has a version absent from this build. The name is empty. |

The check compares metadata only. It does not run SQL migrations, create
the migration ledger, compare current table definitions, or check whether
new SQL would execute successfully. A missing ledger on an existing
database reports every declared migration as pending. Unknown versions
and renamed rows can indicate a deployment mismatch, even when SQL's
forward migration runner would accept them. Check mode reports both.
The inventory accepts up to 4,096 database rows, the project limit.

Use the same `BLOOD_DB_PATH` or `BLOOD_DATABASE_URL` as the server. For
SQLite, supply an existing persistent database file. The standard driver
opens it with the same WAL settings as the application and may maintain
its journal files. For PostgreSQL, generated schema selection and URL
checks still apply. The status code issues SELECTs through `sql.ReadOnly`.
Run `eagle migrate` separately to apply pending changes.

The [database integration test](../../tests/generator/migration_status.py)
uses isolated SQLite and PostgreSQL fixtures to check every status.

## Automatic timestamps

Add `--timestamps` when declaring a new persistent schema, including a
resource generator that creates its schema.

```sh
eagle gen.resource Catalog Book books title --timestamps
eagle tables Book
```

This adds `inserted_at` and `updated_at` as non-null UTC strings in
RFC 3339 format. The database owner reads `std.sys.Clock.wall()` once on
each create or update. Both fields start at the same instant. Updating
a record preserves `inserted_at` and refreshes `updated_at`. The fields
are returned in JSON and appear in typed OpenAPI response schemas.
They stay out of generated drafts, forms, and input schemas. SQLite
and PostgreSQL store these strings in TEXT columns, including on an
externally provisioned table. No new service is needed by HTTP callers.

Use the integer version and ETag for optimistic concurrency. Wall clocks
can repeat a value or move backward. These timestamps track writes by
the generated owner and do not record changes made by other programs.
An existing schema retains its declared fields. Adding timestamps to an
existing table needs an explicit migration, a backfill, and changes to
the application-owned source.

## Precise values and local time

These generated field types use strings in SQL, HTML, and JSON. The
generated validator checks and normalizes incoming values before passing
them to a context. This keeps their representation independent of the
database adapter.

| Field type | Accepted input and storage |
| --- | --- |
| `decimal` | A plain decimal string with up to 38 digits, an optional leading sign, and an optional fraction. Exponents are rejected. The validator removes insignificant zeros, so `+02.500` and `2.5` produce the same unique key. |
| `binary` | Padded standard Base64 for 1–12,288 bytes. Decode with `std.enc.base64_decode_vec(value, .Standard)` before working with the bytes. |
| `time` | A 24-hour time such as `09:15` or `09:15:30`. Missing seconds become `00`. |
| `naive_datetime` or `datetime` | A calendar date and a local time such as `2025-06-30T09:15:30` without an offset. |
| `time_usec`, `naive_datetime_usec` | Corresponding local values with up to six digits of fractional seconds. The validator pads to six digits. |
| `utc_datetime_usec` | An RFC 3339 date and time with an explicit offset and up to six digits of fractional seconds. The validator converts the instant to UTC and stores six digits. |

Exact decimal text avoids floating-point rounding. Text sorting and
arithmetic still require an explicit application choice. Use a custom
query or integer minor units when SQL must order or total monetary values.
Local times have no time zone. Supply an offset with `utc_datetime` or
`utc_datetime_usec` for specific instants. Large files belong in the
upload service.

## JSON object fields

`eagle gen.resource Inventory Product products name details:map` creates
a native JSON object field. API clients send an object. HTML forms use
JSON text. The generated validator accepts objects up to 32 KiB after
request decoding, with at most 16 levels of nested objects and arrays.
The endpoint also limits the entire encoded request body to 64 KiB.
Members can contain JSON nulls. Duplicate keys at any depth are rejected.
The generated patch handler replaces a supplied object as a whole.
Omitting the field preserves it.

The data package uses `std.json.Value`. SQLite and PostgreSQL store the
compact JSON text and revalidate it when reading rows. An invalid row
fails the operation. Treat a map as one field. Use `details:map:redact`
when the whole object is write-only, or add an explicit projection if
only some keys should be returned. The generator rejects `map:unique`
because key order and equivalent numeric spellings should not decide
whether two objects have the same meaning.

Typed JSON modules for maps, binary fields and arrays use the router's
object, Base64 and item-count declarations. In an older generated
project, run `eagle pin --dry-run`, review the changes, then run
`eagle pin` and `eagle deps` before adding these modules. Keep custom
framework pins at a revision that includes those route declarations.
