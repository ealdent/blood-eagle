# Implementing the Phoenix stack in Blood

Work from the [Phoenix 1.8.19 source tree][phoenix], its [developer tasks][tasks], and the [Blood Eagle design](design.md). The target is the application behavior a Phoenix developer relies on, expressed through independently usable Blood packages. See [current coverage, tests and limits](coverage.md) for the implementation record. Each row needs a runnable example or test before it counts as implemented. Record known differences, unsupported cases and empirical results alongside the packages.

Blood applications use typed services, explicit wiring and structured tasks. Where Phoenix exposes an Elixir macro, a Mix command or an OTP process, preserve what it lets the application do using the Blood toolchain. Keep framework dependencies pure Blood. Keep browser code under application control. Treat compatibility as a separate, testable claim for each public wire format.

## Work in dependency order

| Area | Deliverable | Evidence to collect |
| --- | --- | --- |
| HTTP endpoint | Bounded worker and admission limits, inline health route, explicit body limits, drain, application-owned deadlines and overload handling | Slow and unrelated requests on separate connections, worker saturation, recovery, pooled versus synchronous end-to-end benchmarks |
| Router and verified routes | Scope, pipeline, resource and mount declarations, method and host selection, checked reverse paths and public URLs, route inventory and request-specific inspection | Nested resources and hosts, conflicts, encoding, wrong methods and replacement outside the framework |
| Controller and connection | Formats, response selection, action fallback, redirects, file responses, params, parsers, browser and API pipelines, error rendering | Same action serving multiple formats, malformed input, form verbs, body bounds and early responses |
| Browser lifecycle | Signed and encrypted tokens with application context and expiry, session renewal and deletion, flash, forgery protection, secure headers | Independent request cycles including successful submission, refusal and one-use messages, typed settings with redaction |
| HTML and data | Safe templates, components, forms, validation, persistence, migrations and context boundaries | Edit, reject, save, reload and render the same operation through HTML and JSON with a replaceable database |
| Real time | Bounded publish and subscribe, presence, topics, authorization, replies, pushes, WebSocket and long polling | Multiple connections, protocol frames, reconnect, leave, client overload and cleanup |
| Pulse pages | Initial HTML, per-client state, events, diffs, navigation, streams and incremental changes | Browser interaction and recovery, including a normal page that works without JavaScript |
| Endpoint services | Static delivery, cache validators, streaming, protocol upgrades, transport selection, supervision, error and telemetry hooks | File, stream and listener lifetimes, config errors, request visibility, shutdown, restart and process loss |
| Development tools | Project creation, named generators, digest and clean, server, watch and reload, route listing and release packaging | Generate into fresh directories, rebuild, serve, change, retest and run an external application without a local workspace dependency |
| Testing and performance | Reusable controller, channel and Pulse testing helpers, browser and wire suites, benchmarks at each layer | Locked clean build, native and virtual tests as applicable, continuous integration, repeatable latency and allocation samples |

## Verification and design record

1. Use the same routes for in-memory tests, inspection and the listener. Route declarations choose execution and body policy. An inline route bypasses worker admission, so its middleware and observer must be cheap as well.
2. Compare the plain API, synchronous adapter and bounded adapter in one release image. Track latency by path so a deliberately slow request cannot hide the latency of unrelated work. Preserve the original [prototype results](prototype.md) as a historical baseline.
3. Use actual clients for transport behavior and preserve the existing React migration and plain HTML tests. Test concurrency, storage, failure and recovery independently of display choices.
4. Use repeatable acceptance tests for generators. Keep secrets and generated runtime state out of source control. Inspect the real package graph and permissions after each new integration.
5. Revisit boundaries when a second application needs to bypass, wrap or replace a layer. Record how the cost and capabilities changed. Keep [Blood's safety guidance][safety] visible for experimental deployments.

[phoenix]: https://github.com/phoenixframework/phoenix/tree/v1.8.19/lib/phoenix
[tasks]: https://github.com/phoenixframework/phoenix/tree/v1.8.19/lib/mix/tasks
[safety]: https://github.com/anomalyco/blood/blob/v0.0.25/.github/SECURITY.md
