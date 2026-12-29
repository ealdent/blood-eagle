# Implementing Blood Eagle

This is the original proposal. See [prototype findings](prototype.md) for the implemented scope, results and remaining limits.

Start by moving one read-only endpoint behind an unchanged React client. Then serve an HTML page from the same Blood operation. Keep a version of the endpoint built directly on Blood's HTTP library so we can see what the framework makes easier and what it costs.

The [current design](design.md) calls for a pure Blood framework with independently useful packages in one repository. At the start there were no packages, applications or tests. Blood already handles [routing, middleware and in-process requests][dispatch]. The first question is whether Blood Eagle can make that request path easier to inspect and replace without duplicating it.

The sequence, example and package boundaries are proposals for 0.x. The [prototype questions](design.md#questions-for-the-prototype) can guide individual experiments without becoming release criteria for every change.

**Keep the first runs local.** [Blood v0.0.23][blood] is a candidate starting point. Its maintainers warn against production use of its cryptography and TLS. A [runtime trap][traps] can terminate the entire server, even with a worker pool. Use recoverable failures for bad input and test process recovery separately from request handling.

## First working example

Use a small book catalog. The starting repository had no frontend, so put a React client and a reference responder in the example. Capture the client's requests and expected responses before changing the backend. Switch one route at the application's development proxy. Leave the client bundle, URL and a second, unrelated route alone. Switching that route back should restore the original behavior.

| Request | What the client should observe | What it tests |
| --- | --- | --- |
| `GET /api/books/42` | `200`, JSON containing the numeric ID and title | The same React component displays the same book |
| `GET /api/books/99` | `404`, the client's existing missing-book response | The client keeps its empty state |
| `GET /api/books/abc` | `400`, the client's invalid-ID response | Invalid input never reaches storage |
| `GET /books/42` | `200`, HTML showing the same title with JavaScript disabled | Both presentations use the same lookup |

Keep the response fixtures independent of the new implementation. Compare status, relevant headers, field types, error bodies and visible client states. This establishes compatibility with the example. Repeat with a separately maintained client before claiming that migration works more generally.

## Suggested change order

### 1. Run the JSON endpoint on plain Blood

The first pull request should leave a runnable reference and a repeatable test. It can fit entirely in the workspace setup and `examples/catalog`.

1. Create a [Blood workspace][packages] with an example program in its own package. Try `toolchain: "0.0.23"`, add the matching `.Blood` HTTP package, review its transitive dependencies and host permissions, and commit the lockfile. Keep implementation dependencies pure Blood. Frontend tools belong to the example.
2. Define a lookup that accepts a typed book ID and asks a catalog service for the book. Keep HTTP, JSON and HTML out of the lookup. Declare the required service with `needs` and recoverable errors with `fails`. Use [Blood's `provide`][services] at startup to supply an in-memory catalog.
3. Register one route on [`http.App`][http], Blood's server interface. Take the matched parameter, parse it with a checked conversion, call the lookup, then encode the result or map its failure. Test an out-of-range ID and a storage failure as well as the client cases. A storage failure should return a generic `500` and leave the next request usable.

From a clean checkout, fetch the locked packages and try `blood check`, `blood test` and `blood build catalog.main` with the proposed entry point. Document the commands that worked and repeat them in continuous integration. If the toolchain or permissions block the example, isolate the smallest failing Blood program before designing around it.

Exercise the JSON fixtures in process with `http.call`, then through the local listener and unchanged client. Record a first latency and build-time sample.

### 2. Extract a reusable request path

Move one responsibility at a time into independently consumable packages under `pkg/`. Keep the application in `examples/catalog` and the reference runnable against the same data. Start with these boundaries and split further when a second consumer needs a part on its own.

| Part | Responsibility | How to test the boundary |
| --- | --- | --- |
| Routing | Describe method, pattern and handler identity. Expose a match with parameters, a miss or a method mismatch. | Use routing from a separate consumer with its own request type and no Blood Eagle server, database or renderer. |
| Request pipeline | Run ordered wrappers around a handler. Let a wrapper return early or observe the result. | Replace a wrapper and the request representation through application wiring. Replay the same success, rejection and failure cases. |
| HTTP adapter | Own the listener, translate transport data and write the response. | Run equivalent requests in memory and over a real socket. Check response headers and bytes on the wire. |
| Application | Choose services, routes, presentation and typed settings at startup. | Supply a failing catalog through the public service interface. Leave routing and rendering untouched. |

**Match once.** [Blood dispatch][dispatch] already selects a route before invoking the application. Use that match in the default adapter. Let a standalone consumer call the matcher directly. Keep borrowed request data within its lifetime. Pass owned values to work that outlives the request. If the built-in dispatch path prevents replacing the matcher, try a lower-level Blood handler before writing a second router.

**Prefer literal paths.** [Phoenix 1.8.19][phoenix] matches in declaration order. [Blood's matcher][matcher] favors literal segments over parameters. Try Blood's rule. Register `/api/books/featured` after `/api/books/{id}` and verify that the literal wins in both consumers. Reject conflicting registrations at startup. Verify a path miss gives `404` and an unsupported method gives `405` with `Allow`.

Let an outer wrapper see misses and errors. Run route-specific middleware only on a match. Record the order in a test and show that an early response skips the lookup and still runs outer cleanup once. Use the same public interfaces for the default and replacement implementations. If replacement requires changing neighboring packages, use that diff to revise the boundary.

### 3. Add HTML and make both paths discoverable

Add `GET /books/{id}` beside the API. Call the lookup directly and feed the result to [Blood's context-aware HTML renderer][html]. A title containing `<` and `&` should appear as text in the browser and retain the original characters in decoded JSON. Test the missing book as an HTML page too. Keep the React tests running unchanged.

Build inspection from the same declarations used for dispatch. A local command should take a method and path and emit JSON showing the matched pattern, source location, ordered middleware, handler, required services, presentation choice and focused test. Start with explicit wiring. Consider generation if keeping the wiring in sync becomes repetitive and the generated result can be traced back to source.

Tie failures to a request ID, route and stage. For example, `/api/books/99` and `/unknown` both return `404`. The first trace should identify the catalog lookup that found no book. The second should stop at routing.

Load typed defaults, apply explicitly named environment overrides, then validate before listening. Show the origin of effective settings and only allowlisted public values. Try an invalid port and a recognizable test secret. Check the startup error, inspection output and logs for accidental disclosure.

**Try it with a fresh agent.** Give it a failing page URL and ask it to change only the missing-book page. Can it explain the path, find the right file, and verify the page and the unchanged API using local context? Record the files consulted, time to a passing test and any missing clue. Fix the first point where the agent had to guess.

## Work that can proceed in parallel

### Give work an owner

Sketch these lifetimes with the first handler. The worker experiments can start once the catalog service exists. They do not depend on HTML or a particular server.

| Owner | Catalog experiment | Evidence to collect |
| --- | --- | --- |
| Request | Run a slow lookup under a deadline in a [Blood task scope][tasks]. | Time out, cancel and join the child. Close a real client connection mid-request and record when the adapter detects it. If it cannot signal disconnect, document the deadline bound. |
| Application | Supervise a worker refreshing the featured book. Give retries a limit and a delay. | A failed refresh preserves the last good value. Exhaust retries and surface the failure. On shutdown stop accepting work, drain to a deadline, cancel remaining tasks and join them. |
| Durable job | Queue a catalog export by ID. Persist acceptance before acknowledging it. | Stop the process after acceptance and again after writing the export but before recording completion. Restart, recover pending work and show that replay produces a single visible export. |

Run the same enqueue, claim, retry and completion cases with a controlled in-memory runner and a background worker. Check persistence separately with a disk-backed implementation, such as [Blood's single-owner key-value store][kv]. Assume delivery can repeat. Make the export idempotent by job ID. Use deterministic tasks with `blood test --engine vm` for timing cases, then native tests for sockets, shutdown and process loss.

### Try one Pulse interaction

Once the page works, let a reader choose another edition. Start with a normal form submission. On one page, opt into sending the selection as an event and returning an updated fragment from server-owned state. Keep the browser glue in the example. Compare a simple request with a persistent connection if frequent updates justify it.

Keep the selected edition in the URL so a reconnect can rebuild the page after the server releases connection state. Check that a slow client cannot grow a queue without bound. Verify that the plain page and React client still work independently. Use the result to decide whether shared subscriptions, a channel abstraction or a more general LiveView-style package would pay for themselves.

## How to decide what to keep

**Measure as each part appears.** Use [`blood bench`][perf] for pure operations such as route matching. Use a separate driver for services and whole requests. [`http.call` recompiles routes on each call][dispatch], so reuse a compiled router for steady-state dispatch and measure cold startup separately.

Compare plain Blood and Blood Eagle on the same machine, toolchain, data and request mix. Alternate runs. Include successes, misses, slow lookups and concurrent clients. Add HTML, live connections and job load as they become available. Save machine-readable results with the commit, workload, concurrency, throughput, error count, median and tail latency, and allocation counts where available. Track clean builds, a one-file edit through retest, and the agent exercise alongside runtime results.

If requests get slower, rerun with one layer changed and compare that layer's cost with the whole request. Record the benefit and cost together. A regression prompts investigation. It can be worth keeping.

**Revisit the package split after a second app.** Try using just routing in another Blood project with its own services and renderer. Check which dependencies and host permissions it actually inherits. If the extracted packages add ceremony without making migration, substitution or inspection easier, fold them back into the example and try a smaller interface.

Keep a brief record of decisions that change, the evidence and what would warrant another look. As public adoption approaches, identify supported interfaces, rehearse upgrading the second app, document breaking changes and reassess upstream safety guidance. The [design](design.md#let-stability-grow-with-adoption) leaves the timing of 1.0 open.

[blood]: https://github.com/anomalyco/blood/blob/v0.0.23/README.md
[traps]: https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/README.md#traps-and-recoverable-failures
[packages]: https://github.com/anomalyco/blood/blob/v0.0.23/docs/guide/packages.md
[services]: https://github.com/anomalyco/blood/blob/v0.0.23/docs/guide/effects.md#services-and-provide
[http]: https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/README.md#http11-server
[dispatch]: https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/app/app.blood#L341-L464
[phoenix]: https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L78-L96
[matcher]: https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/app/router.blood#L2331-L2346
[html]: https://github.com/anomalyco/blood/blob/v0.0.23/pkg/html/README.md
[tasks]: https://github.com/anomalyco/blood/blob/v0.0.23/docs/guide/concurrency.md
[kv]: https://github.com/anomalyco/blood/blob/v0.0.23/pkg/kv/README.md#ownership-and-transactions
[perf]: https://github.com/anomalyco/blood/blob/v0.0.23/docs/guide/perf.md#benchmarks
