# Blood Eagle examples and packages

[Generate an application](../README.md#getting-started) or [run the catalog](../README.md#run-the-catalog).
Use the examples below to see how the pieces fit together.

## Follow a catalog request

With the catalog running, open [the book page](http://127.0.0.1:4000/books/42) and try changing the edition.
Disable JavaScript and the form submits a normal GET. [The JSON API](http://127.0.0.1:4000/api/books/42)
serves the same book. Both routes call the [same lookup](../examples/catalog/app.blood).

In a second terminal at the repository root, trace a failing request.

```sh
curl -i http://127.0.0.1:4000/books/99
./build/catalog inspect GET /books/99
./build/catalog config
blood test examples/catalog -k 'book page'
```

To see every route at once, use the [Eagle CLI](../README.md#getting-started).

```sh
eagle routes --app ./build/catalog
eagle routes --table --app ./build/catalog
eagle routes --app ./build/catalog | jq .
```

A terminal gets [indented, colored JSON or a table with icons](../tools/eagle/README.md#formatting-route-output).
Pipes and redirects get the application's JSON unchanged.

Inspection reports a route match even when the book is missing. Match the response's `X-Request-Id` with the server's JSON log to find the failing stage. Compare with `/unknown`, which stops at routing.

## Explore a generated application

After [creating the bookshelf](../README.md#getting-started), visit the
[home page](http://127.0.0.1:4000/) and a [missing route](http://127.0.0.1:4000/missing).
Both use the [Blood Eagle artwork](../pkg/views/README.md#the-blood-eagle-artwork)
and follow your browser's light or dark preference without JavaScript.
Run `curl http://127.0.0.1:4000/` to see the text greeting.
Change `app.blood` to make the home page your own.

With the server stopped, run `"$EAGLE" inspect GET /api/books/42` from the application directory
to see which files handle a book lookup. Use `"$EAGLE" routes` to list all routes.

Run [`eagle config --explain`](../tools/eagle/README.md#inspecting-configuration-sources)
to see how the app chose its settings. In an app with accounts,
[`eagle gen.vitals`](../tools/eagle/README.md#private-vitals-dashboard)
adds a private request dashboard for one verified operator. Add
`--sockets` to inspect channels in the same app.
For logs alone, [`eagle gen.logger --sockets`](../tools/eagle/README.md#logging-socket-events)
adds socket events to the bounded request writer after installing a socket.
Use the [development build report](../tools/eagle/README.md#inspect-a-development-build)
to check the last build even if the app could not start.
[`eagle gen.https`](../tools/eagle/README.md#run-the-generated-application-over-https)
enables HTTP/1.1 and HTTP/2 on one port with a local test certificate.

### Check whether a slow request blocks another

[Run the catalog benchmark](../bench/results/fd08ab9/) with four
delayed book lookups and four unrelated clients. Compare the unrelated
route's p95 across the synchronous and pooled listeners. For a cheap
JSON route, compare throughput with inline execution too. Reserve
inline execution for work with a short, predictable bound.

In a generated app, run [`eagle inspect GET /api/books/42 --capacity`](../tools/eagle/README.md#inspect-worker-capacity)
to find the route's worker group. Compare the effective limits with
[`eagle config --explain`](../tools/eagle/README.md#inspecting-configuration-sources).
For a running example, use the [two-worker monitor](../examples/monitor/)
to compare active handlers with admitted requests and queue expiry.

## Explore a working example

| Try this | Follow the implementation |
| --- | --- |
| Keep the React client while replacing one endpoint | [Folio](../examples/client/README.md) and its [catalog services](../examples/catalog/books.blood) |
| Keep browser data across restarts and revoke a session | [Preferences](../examples/sessions/) with bounded memory or shared SQLite and PostgreSQL storage |
| Edit the same data through HTML and JSON | [Common Shelf](../examples/library/README.md) with SQLite or PostgreSQL, validation and conflicting writes |
| Serve HTML and JSON in different languages | [Translated shelf](../examples/languages/) with request-local language selection, PO templates and plural rules |
| Prepare an email receipt and inspect its delivery | [Order notices](../examples/notices/) with a [memory inbox](../pkg/mailer/) or a [loopback SMTP relay](../pkg/mailer/smtp/) |
| Start with one form and add a socket | [Bird tally](../examples/pulse/tally/) shows both ways to submit a count |
| Render a stateful list, import a file and reconnect | [Reading list](../examples/pulse/README.md) with ordinary forms and incremental updates |
| Use the Phoenix LiveView browser client | [Field log](../examples/pulse/phoenix/README.md) with plain forms, WebSocket and LongPoll |
| Join a room and observe peers | [Chat](../examples/chat/README.md) with Phoenix Socket v2 over WebSocket or long polling and [three local processes](../examples/cluster_chat/README.md) |
| Broadcast from an HTTP handler or sign out connected clients | [Endpoint publishing](../examples/publisher_chat/README.md) with bounded admission, private messages and group disconnects |
| Send a report or reload an edited stylesheet | [Streams and static assets](../examples/streaming/README.md) with event subscriptions and browser reload |
| Measure saturation on a two-worker server | [Dashboard](../examples/monitor/README.md) with request traces, counters and Prometheus output |
| Change worker routes on an open connection | [Managed listener](../examples/rollout/README.md) with readiness checks and a graceful drain |
| Accept large uploads while serving pages | [Bounded writers](../examples/intake/README.md) for multipart and opaque files |
| Replace the network listener | [Transport examples](../examples/transports/README.md) for TCP, Unix sockets and TLS, plus [concurrent HTTP/2 streams](../examples/multiplex/README.md) |
| Recover interrupted work | [Supervised HTTP exports](../examples/jobs/README.md) and [three task lifetimes](work.md) |
| Keep a slow channel event off the socket loop | [Bounded channel workers](../examples/worker_chat/README.md) with ordered replies and cancellation |
| Sign in and revoke one browser across transports | [Session chat](../examples/session_chat/README.md) using the [optional socket session adapter](../pkg/channels/session/) |
| Inspect connected clients | [Local channel inspector](../examples/inspector/README.md) and [encrypted chat](../examples/secure_chat/README.md) |

## Use a package

| Layer | Entry points |
| --- | --- |
| Request dispatch | [Routes](../pkg/routes/README.md), [standalone path matching](routing.md), [Flow middleware](../pkg/flow/README.md), [bounded HTTP](../pkg/endpoint/README.md), [disconnects](../pkg/endpoint/LINKS.md), [HTTP with channels](../pkg/endpoint/channelhttp/), [limits per key](../pkg/endpoint/keyed/), [parallel listeners](../pkg/endpoint/dispatch/), [HTTPS](../pkg/endpoint/https/README.md), [HTTP/2](../pkg/endpoint/http2/README.md) |
| Browser and API | [Controllers](../pkg/controller/README.md), [views and forms](../pkg/views/README.md), [changeset bindings](../pkg/views/formdata/), [tokens](../pkg/token/README.md), [sessions](../pkg/session/README.md), [database sessions](../pkg/session/sql/), [accounts](../pkg/auth/README.md) |
| Application state | [Changes and validation](../pkg/changes/README.md), [repository ownership](../pkg/repo/README.md), [scoped queries and preloads](../pkg/repo/queries/README.md), [named transactions](../pkg/repo/transactions/README.md), [typed settings](../pkg/settings/README.md), [naming](../pkg/naming/README.md) |
| Background work | [Local jobs](../pkg/work/job.blood), [supervision](../pkg/work/supervision/README.md), [durable queue](../pkg/work/durable/README.md), [transactional outbox](../pkg/work/durable/sql/), [order receipts](../examples/orders/) |
| Real time | [PubSub](../pkg/pubsub/README.md), [presence](../pkg/presence/README.md), [channels](../pkg/channels/README.md), [sockets](../pkg/channels/socket/README.md), [event workers](../pkg/channels/workers/README.md), [peer links](../pkg/pubsub/mesh/README.md), [cluster adapter](../pkg/channels/cluster/README.md), [Pulse pages](../pkg/pulse/README.md) |
| Delivery and monitoring | [Asset manifests](../pkg/assets/README.md), [static files](../pkg/staticfiles/README.md), [content coding](../pkg/contentcoding/README.md), [streaming](../pkg/streams/README.md), [development reload](../pkg/devserver/README.md), [Vitals](../pkg/vitals/README.md), [request dashboard](../pkg/vitals/view/README.md), [socket dashboard](../pkg/channels/diagnostics/view/README.md), [structured logs](../pkg/endpoint/logger/README.md), [request spans](../pkg/endpoint/tracing/README.md), [bounded events](../pkg/telemetry/README.md) |
| Testing | [HTTP client](../pkg/testkit/README.md), [pipeline probes](../pkg/testkit/endpoint/README.md), [channel probes](../pkg/channeltest/README.md), [Pulse sessions](../pkg/pulse/README.md) |

Route declarations select worker or inline execution. Keep blocking calls on workers. [Loopback measurements](../bench/results/a990435/README.md) show both the isolation benefit for slow storage and the extra CPU cost for cheap requests. Use the [worker-count and route reservation measurements](../bench/results/58fe13e/README.md) when isolating busy routes. Read [the limits and shutdown behavior](../pkg/endpoint/README.md) before increasing concurrency.

## Verify locally

From the repository root, [build the catalog](../README.md#run-the-catalog) and stop the server before running these checks. Blood's deterministic task scheduler and simulated clock use the VM, so run the virtual-time tests separately. The [CI workflow](../.github/workflows/check.yml) lists the full application and transport suites.

```sh
blood check
blood lint
blood test --engine native --skip-tag virtual
blood test --engine vm --tag virtual pkg/work pkg/work/supervision
python3 tests/listener.py build/catalog
blood build worker.main -o build/worker
python3 tests/work/restart.py build/worker
```

After committing package changes, run `python3 tests/docs/packages.py`. It checks out all library packages from the local Git commit into an independent application and checks the declared capabilities. Add `--published` after pushing to repeat the test against GitHub. Blood checks external dependency permissions separately from workspace code.

The external process tests use Python 3 on Unix. For the browser tests, follow [Folio's setup](../examples/client/README.md). The Blood packages have no Node.js or Python dependencies.

## What GitHub Actions checks

Pull requests and pushes to `main` run only the **Framework** job. They
skip [Verify](../.github/workflows/check.yml) entirely when every changed
file is Markdown (`*.md`) or under `docs/`. Feature branches rely on the
pull request run. If you edit the executable tutorial, run
`python3 tests/docs/guide.py` locally.

To run all seven checks before merging, select a branch in
**Actions → Verify → Run workflow** or use `gh workflow run check.yml --ref BRANCH`.
Use this for generator changes and performance-sensitive work.
The [release workflow](../.github/workflows/release.yml) calls Verify
directly for version tags, even on a documentation-only commit. Publishing
requires a successful package build and all seven checks below.

| Job | What it checks |
| --- | --- |
| Framework | Compilation, lint, unit tests, release packaging scripts and integration tests using real servers, browsers, databases and multiple nodes |
| Allocations | Memory allocation limits for routing, controllers, messaging, translations and reactive pages |
| Generated tools | Creating, rebuilding and upgrading apps with Eagle, including the tutorial, generated routes, uploads and reactive forms |
| Generated storage | Migrations, rollback, database types, relationships and API schemas |
| Generated accounts | Login, logout, private dashboards and isolation of data and socket events between accounts |
| Generated queues | Deadlines, overload, database locks, concurrent writes and recovery after disconnects |
| Generated releases | Packaging and serving complete applications with optional features, separate data libraries and container files |

The five generated jobs build fresh applications from templates. The
generated releases job tests applications. Only the separate publish job
creates a GitHub release of Blood Eagle.

## Further reading

- [Prototype findings and limitations](prototype.md)
- [Performance and feedback benchmarks](../bench/README.md)
- [Design principles and open questions](design.md)
- [Phoenix behavior, working examples and differences](coverage.md)
- [Phoenix stack implementation plan](stack.md) and [original prototype plan](implementation-plan.md)
- [Working on Blood Eagle](../AGENTS.md)
