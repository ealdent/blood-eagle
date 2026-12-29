# Blood Eagle prototype findings

These findings describe the original synchronous revision. The current catalog uses [bounded workers](../pkg/endpoint/README.md) and has [new measurements](../bench/results/a990435/README.md).

The [0.x experiment](implementation-plan.md) produced four packages and three Blood applications. The [catalog](../examples/catalog/main.blood) runs both the plain Blood endpoint and the framework. A [command-line consumer](../examples/standalone/main.blood) uses just the router. A [worker](../examples/worker/main.blood) demonstrates supervision and durable exports.

**Slow work can block unrelated requests.** Both servers use Blood's synchronous HTTP application interface. A client disconnect did not cancel a simulated lookup. With eight clients and 10 ms of simulated storage delay, median latency rose to 74–76 ms. Keep this prototype local. The [upstream warning about cryptography and TLS](https://github.com/anomalyco/blood/blob/v0.0.23/.github/SECURITY.md) and [process-wide traps](https://github.com/anomalyco/blood/blob/v0.0.23/pkg/http/README.md#traps-and-recoverable-failures) also apply.

## Can a frontend stay in place?

The [Folio browser tests](../examples/client/browser.test.mjs) passed against the reference responder and Blood Eagle, then switched back. The client bundle and the collection response stayed byte-identical. Seven fixtures cover known books, missing records, malformed IDs, a reserved word and the unsigned integer boundary. The proxy keeps the literal word `featured` on the original responder to preserve the old search behavior. Direct requests to Blood Eagle use the literal route and return book 7. A separate upstream test checks which requests the proxy actually forwards.

The app, fixtures and reference responder were built for this experiment. Compatibility with an independently maintained frontend remains untested.

## Can a developer take one part or change it?

Two projects outside this workspace installed the Git packages and then upgraded to a revision that adds source locations to route inspection. Both passed their tests and built without changes to application code. The [HTTP example](using-blood-eagle.md) served a greeting, added a response header only for matches, distinguished 404 from 405 and stopped cleanly. The [book index](routing.md) resolved its own requests with a single direct dependency on the router.

The cost of sharing Blood's matcher is that even the index inherits HTTP's dependencies and capability declarations. The default adapter expects Blood HTTP requests. For a different representation, use the matcher and [generic middleware](../pkg/flow/flow_tests.blood) independently. The example also [replaces storage](../examples/catalog/app_tests.blood) to observe a failure and successful recovery without changing the handler.

## Can an agent make a local change?

A fresh agent received the failing URL `/books/99` and a task to add a link just on the missing-book page. Starting from a clean clone of 61c6c87 with the toolchain installed, it traced the 404 to the lookup in 63 seconds. It verified the page over HTTP by 109 seconds and completed focused tests by 153 seconds. This is one observation with cached dependencies and other builds running.

The agent consulted the README, project guidance, design notes and seven catalog source and test files. It changed three files in the disposable clone. The existing book, missing edition fragment, invalid ID, JSON success, JSON error and unknown path kept their response bodies. The experimental link stayed in the clone. The main change was to [inspection](../pkg/routes/routes.blood). The agent had to search for the actual handler and renderer behind the route label, so inspection now gives stage, file and symbol. The focused test checks both the specific HTML error and the unchanged JSON response.

## What survives a disconnect or restart?

- **Request.** The [socket test](../tests/listener.py) closes a client after 50 ms during a simulated three-second lookup. The adapter still finishes the request with a 504 at the cooperative 200 ms deadline. The next request waits behind it. A deadline cannot preempt arbitrary blocking code.
- **Application.** [Refresh tests](../examples/worker/refresh_tests.blood) compare direct and supervised execution, retry exhaustion and cancellation during shutdown. A failed refresh leaves the previous featured book in place. This is a separate example process. The HTTP catalog has a fixed fixture.
- **Durable export.** The [restart test](../tests/work/restart.py) kills the process after acceptance and after publication before completion. The worker reopens its single-owner database and recovers one visible export per job ID. This depends on idempotent publication. Power loss, multiple hosts and arbitrary external side effects are outside the demonstrated guarantee.

See [work lifetimes](work.md) for the storage protocol, retry rules and commands.

## Does the edition picker need a persistent connection?

One selection needs one answer. The [page](../examples/catalog/views.blood) falls back to a normal form submission with JavaScript off. With it on, the browser fetches a server-rendered fragment, updates the page and records the edition in the URL. A reload reconstructs the choice. Holding the response open and submitting 20 more times produced one request. There is no per-reader queue or live session to release. This example gave us no reason to add WebSockets, shared subscriptions or a general LiveView protocol.

## Where does latency come from?

The [measurements](../bench/results/a4d92ef/README.md) show similar queueing in the plain and framework servers. We subsequently [tested bounded dispatch](../bench/results/7773e87/README.md) and [measured independent valid lookups](../bench/results/a990435/README.md). Independent connections make progress while capacity remains. A disconnect still leaves a running handler responsible for its own deadline.
