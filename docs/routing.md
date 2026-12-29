# Reusing the router

The [standalone book index](../examples/standalone/main.blood) takes a path on the command line, builds its own search request and prints a title. It has no listener and declares only one dependency, [routes](../pkg/routes/package.blood). From the workspace root, try

```sh
blood build standalone.main -o ./book-index
./book-index /api/books/42
./book-index /api/books/featured
./book-index /api/books/99
./book-index /other
```

The last two calls distinguish a missing book from an unknown command.

## Inspect a mounted catalog

Each [branch](../examples/standalone/branches.blood) delegates book searches
to the same index. A branch can still choose its own featured book.

```sh
./book-index mounted
./book-index explain /branches/east/library/api/books/featured
./book-index /branches/east/library/api/books/featured
./book-index /branches/east/library/api/books/7
```

The first command lists the index declarations under
`/branches/{branch}/library`, including `featured`. Its `declaration.sources`
points to `display` in the index. The second command checks a concrete path
without running a handler. It reports `WrongMount` because the branch's
more specific `branch_pick` route wins. Its source points to `command` in
the branch. The third command prints that branch's choice. The last
delegates to the index and prints `The Secret Garden`.

The [mounted inventory](../pkg/routes/#list-a-forwarded-table) and the
explanation use the same two compiled matchers as the lookup. They only
report declared metadata. For an actual search, [`route_through`](../pkg/routes/#follow-a-request-through-child-tables)
follows a selected forward and returns a depth and a local result. The
command uses that depth to choose the branch or the index and reads the
book ID from the matched path. The [branch test](../examples/standalone/main_tests.blood)
compares the declarations with the selected route and its actual result.

## One declaration, two entry points

[Route](../pkg/routes/routes.blood) pairs a method and pattern with a unique numeric ID and an inspectable handler name. The application assigns IDs so reorganizing declarations preserves their meaning. Additional fields describe the middleware in execution order, services, presentation, source and focused test. The application owns dispatch and should keep those descriptions aligned with the code.

* In an HTTP server, call `routes.register(mut builder, table)` from `http.App.routes`. Blood compiles the routes and matches each request before invoking `handle`. Read `req.route_id` and `req.param(i)` there. Use `http.unmatched_response` for misses and method mismatches.
* For other request types, call `routes.compile(table)` once and reuse that router with `routes.resolve(router, method, target)`. Pass an origin-form path, optionally with a query. The query is ignored. A match supplies the ID and owned, percent-encoded captures in pattern order. A method mismatch supplies the allowed methods. A miss supplies no parameters.

For a route that needs typed values in both directions, [declare the path on an application struct](../pkg/routes/#type-check-a-declared-path). `routes.pattern<T>()` supplies the same literal for HTTP and standalone matching. Build the reverse lookup with `let urls = routes.links(table)?`. In an HTTP handler call `urls.captures<T>(req)` to fill the struct. For local recognition call `info.captures<T>()` on the `RouteInfo` returned by a [standalone matcher](../pkg/routes/route_info.blood). Passing the struct back to `urls.typed<T>(id, value)` checks dispatch before returning a link.

Compilation reports Blood's [route conflicts](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/router.blood#L69-L93). Literal paths win over parameters regardless of declaration order. `HEAD` falls back to `GET`. The [same cases](../pkg/routes/routes_tests.blood) run against both entry points. Parsing raw HTTP messages and validating their framing remain the server's responsibility.

`routes.inspect(table, method, target)` compiles the supplied table and returns JSON without executing handlers. A status of 200 means a route matched. Its handler could still return 404 for a missing record. A routing miss reports 404, a method mismatch reports 405 and `allow`. Inspection excludes captured values and query data. Only include public information in declarations.

## Dependency cost

The standalone package uses `SystemEnv` for arguments and `SystemStdio` for output. Its [manifest](../examples/standalone/package.blood) also carries the permissions required by Blood's [HTTP package](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/package.blood), which owns the matcher. These are clock, filesystem, network, process, random and scheduler permissions. Its dependency graph includes HTML, scheduling and TLS packages even though this program never opens a socket or renders HTML.

Keeping one matcher preserves parity with HTTP dispatch. If the permissions or compile time become expensive for standalone users, investigate a narrower upstream matcher package and compare against the same route tests before maintaining a separate implementation.

```sh
blood test pkg/routes examples/standalone
blood bench examples/standalone -k bench_routes --json
```

The [benchmark](../examples/standalone/bench.blood) alternates parameter matches, literal matches and misses. It includes extracting owned parameters and excludes table compilation from the measured loop.

## Finding the code that answered a request

Use `build/catalog inspect GET /books/99` to see the route before hitting the network. The `handler` is a label. The `sources` list names the files and symbols involved in dispatch, storage, rendering and errors. The catalog supplies this metadata explicitly. Check the matching `stage` from the request log, then run `focused_test` from the checkout. The [listener test](../tests/listener.py) checks these pointers and verifies that query values stay out of diagnostics.

On a request for book 99 the router matches and the catalog misses. [The application](../examples/catalog/app.blood) passes the lookup failure to [the page renderer](../examples/catalog/views.blood) or [the JSON error encoder](../examples/catalog/reference.blood), depending on the route. The edition fragment also uses the page error renderer. Check both paths when changing a shared error.

## Local settings

Run `blood build catalog.main -o build/catalog` after a checkout change.
`build/catalog config` reports effective [settings](../examples/catalog/settings.blood)
and their origins. Every mode loads and validates these settings before
doing its work, including `inspect`. Only serving modes open a listener.

`build/catalog serve` defaults to [bounded dispatch](../pkg/endpoint/README.md).
The router selects the route's execution policy. A book request occupies an
admission slot from queueing through reply collection. An unrelated request
can proceed on a free worker. If admission is full, additional worker
requests receive 503. `GET /health` runs inline even when workers are full.
Keep inline handlers and their middleware nonblocking.

| Variable | Default | Effect |
| --- | --- | --- |
| `BLOOD_PORT` | `4000` | Local port from 1 through 65535 |
| `BLOOD_WORKERS` | 8 or the runtime limit, whichever is lower | Maximum number of active worker handlers |
| `BLOOD_MAX_IN_FLIGHT` | 32 or the worker count, whichever is higher | Admission limit including queued, active and uncollected work, up to 65536 |
| `BLOOD_MAX_WORKER_DELAY_MS` | `0` | Refuse stale work before dispatch at a delay of 1 through 60000 ms. Zero disables this check. |
| `BLOOD_TRACE` | `on` | Emit completions as JSON on standard error. Use `lifecycle` to include starts or `off` for silence. |
| `BLOOD_DELAY_MS` | `0` | Simulated storage latency in milliseconds, up to 10000 |
| `BLOOD_DELAY_ID` | All books | Restrict the simulated delay to one unsigned numeric book ID |
| `BLOOD_TIMEOUT_MS` | `200` | Cooperative deadline for a delayed lookup, from 1 through 10000 ms |

To reproduce a slow lookup, start a two-worker server.

```sh
BLOOD_WORKERS=2 BLOOD_DELAY_ID=42 BLOOD_DELAY_MS=500 BLOOD_TRACE=lifecycle build/catalog serve
```

On separate connections request `/api/books/42` and `/api/books/7`. The
first lookup times out with 504. The second can finish before the deadline.
The [listener test](../tests/listener.py) also disconnects the first client
during dispatch. A disconnect can leave the handler running until the
lookup completes or reaches its deadline.

### Comparing execution policies

The [catalog entry point](../examples/catalog/main.blood) selects the policy.
Use different ports when comparing modes side by side.

- `serve` can reserve workers for the two HTML routes with `BLOOD_HTML_WORKERS`.
  Alternatively, `BLOOD_PER_BOOK_WORKERS` and `BLOOD_PER_BOOK_MAX_IN_FLIGHT`
  [bound work for each book](../pkg/endpoint/keyed/). Both policies are off
  by default and require pooled JSON routes.
- `compact` uses [compact dispatch](../pkg/endpoint/dispatch/) with one worker
  pool. The default is one listener. On Linux, `BLOOD_LISTENERS` accepts
  up to 32 listeners within the runtime limit. Multiple listeners share the
  port using `SO_REUSEPORT`. Only use this when you trust other processes
  eligible to bind the same port.
- `serial` runs Blood Eagle handlers synchronously. `reference` runs the
  original JSON handler synchronously on the same HTTP transport. A slow
  lookup in either mode can hold up other requests.

`BLOOD_INLINE_JSON=on` moves the JSON routes to the listener for experiments
with fast in-memory lookups in `serve` and `compact`. It requires
`BLOOD_DELAY_MS=0` and `BLOOD_TRACE=off`. HTML routes still use workers.
