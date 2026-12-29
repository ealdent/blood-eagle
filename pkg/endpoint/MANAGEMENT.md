# Managing a running endpoint

[The rollout example](../../examples/rollout/) changes the routes served over existing TCP or Unix connections, reports readiness and shuts down gracefully. Use this path when an application owns the listener lifecycle. For a fixed route table, [serve_bounded](pool.blood) still has the simpler setup.

## Select the routes

Give each method, path, policy and handler combination its own stable ID. Use `Profile` to select those IDs in registration order. A profile may have no matches. The first profile is active at startup.

```blood
let records = [
    routes.Route { id: 1, method: .Get, pattern: "/books", handler: "index" },
    routes.Route { id: 2, method: .Post, pattern: "/books", handler: "create", max_body: .Some(256) },
    routes.Route { id: 3, method: .Post, pattern: "/books", handler: "busy", inline_handler: true },
]
let choices = [
    endpoint.Profile { name: "online", ids: [1, 2] },
    endpoint.Profile { name: "readonly", ids: [1, 3] },
]
let (server, control) = endpoint.bind(
    http.ServerConfig { port: 0, drain_ms: 3000 },
    move records, choices, endpoint.defaults(),
)?
defer control.release()
```

`validate_profiles` runs the same checks without binding. Binding checks names, ID uniqueness and coverage, compiles every selection, creates one shared worker pool, then opens the listener. The server config controls the wire drain deadline. Worker count, admission, response limits and maximum worker delay come from `Limits`. The application's site and observer layers serve every profile.

The router attaches the selected route ID when matching a request. Dispatch uses that ID to find the original immutable declaration, even if the next request matches another profile. Reassigning a handler to the same ID would let a queued request enter code selected under a different body limit or pipeline. This design retains one table and one list of slots per profile. It never needs to keep an unbounded history or take a configuration lock per request.

## Inspect the listening address

After a successful bind, `server.server_info()`, `control.server_info()` and `probe.server_info()` return the same [Blood listening address](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/server.blood#L33-L54). This covers the address part of [Phoenix.Endpoint.server_info](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint.ex). Select the control for the listener you want. The TCP variant reports the bound IPv4 address in host byte order and the resolved port, even for a port-zero bind. Use the application's [public URL](../routes/public_urls.blood) for browser links.

A probe retains the address after the listener closes. Check `probe.ready()` separately. Keep addresses in trusted diagnostics. A local path can reveal the application's directory layout.

## Serve the same site on a Unix socket

```blood
let (server, control) = endpoint.bind_unix(
    path, http.ServerConfig { drain_ms: 3000 },
    move records, choices, endpoint.defaults(),
)?
defer control.release()
```

Use an unused path in a private application directory. The caller owns cleanup before binding and after the listener and workers exit. Never unlink an occupied socket as a way to take over a running service. `server_info()` returns `http.BoundAddr.Unix { path }` and the numeric status port is zero. The wire limits, request pipeline, profile changes and shutdown rules are the same as for TCP.

The [local listener](local.blood) requires `std.sys.Unix` in addition to the usual networking services. It is a distinct linear type so a TCP-only app needs no additional capabilities and a Unix socket can only enter the local accept loop. The manager sends one listener to one scoped task. The Unix service stays out of the parallel request workers.

## Run a managed HTTPS listener

Use [`https.run_managed`](https/managed.blood) with a TCP listener, a local test identity, an application manager, a site and an observer. [Rollout](../../examples/rollout/main.blood) uses the same profile declarations and shutdown policy for TCP, Unix sockets and HTTPS. The [HTTPS guide](https/) covers supported protocols and the experimental TLS implementation.

## Implement a listener adapter

A replacement for TCP serving implements [`ListenerTask`](manager.blood). Pass a bound server to `server.supervise()` while providing your task and `Manager`. The manager keeps the signal watcher. The task takes ownership of one listener and must either close it or run it to completion. An early listener exit still needs a finite wait in the manager.

1. Call `bound.into_parts()` once to obtain the Blood server and its `Engine`. Defer `engine.release()`. Closing the server and releasing the engine are separate obligations.
2. Provide `endpoint.SwitchingSite(engine.table)` for the active profile and matched IDs. Supply `endpoint.Inline`, `endpoint.Worker`, `endpoint.CheckAge(engine.limits)` and `http.WorkerLane.FromPool(engine.pool)` to retain the standard execution and overload policies. Choose the stream, ticker and pipe layers to suit the driver.
3. Run `engine.pool.run()` in a scoped task while the server owns the listener. On either success or failure, close the pool and join that task before the engine leaves scope.

The [HTTPS implementation](https/managed.blood) exercises this contract from a separate package. It hands the task one already loaded identity and uses the existing choices and worker budget. The core package has no direct TLS dependency.

## Choose who runs the listener

- `server.run()` runs until another task calls `control.shutdown()` or the server exits.
- `server.run_on_signals(watcher)` also watches process signals. A watched HUP recompiles the current selection. Other watched signals request shutdown.
- `server.run_managed()` moves the listener into one child task and calls [Manager.supervise](manager.blood) on the caller. Provide a manager layer that borrows the control. It can use application services and a signal watcher that cannot cross a task boundary. Open the watcher before forking. Return or report an error from the manager to stop the server and join all workers. The manager's error takes precedence if both tasks fail. Check for early listener exit in the manager, using a finite wait. [Watch](../../examples/rollout/main.blood) demonstrates the loop.
- `server.close()` releases a bound listener that never started. Each choice consumes the listener exactly once.

## Change service state

Query `control.status()` for the selected port, requested profile, requested and applied generations, and lifecycle flags. These values can change across the read. `listening` tracks the underlying reactor. Application readiness starts false, even when the reactor is accepting connections. Call `control.set_ready(true)` when dependencies are ready. Expose `control.probe()` to a health handler and release that reference after its last use. A probe reads the readiness flag without taking the profile mutex. A draining or stopped server always reports unavailable. Turning off readiness alone leaves the routing policy unchanged.

`control.activate(name)` returns the requested generation. An unknown name, a competing publication or an already stopped server yields `ProfileError`. Requesting the current profile is idempotent. Publishing changes a small selection record, releases its lock and wakes the reactor. The reactor compiles the new selection on its next turn. Multiple quick requests can coalesce. To observe a switch, check that the server is listening, that `changing` is false, that both the profile and requested generation still match the request and that `applied >= requested`. Bound the wait and recheck shutdown. A later update can always supersede a read. Use one application owner if every intermediate step must take effect.

A profile change applies to new matches. It neither revokes access already granted nor stops work in progress. Check any required authorization again inside a write transaction. Changing a database connection, a port, TLS keys or native code still requires explicit resource management. [Settings snapshots](../settings/) can publish application data independently.

Call `control.shutdown()` to start an idempotent drain. `control.wait_timeout(ns)` waits for the listener to close. The serving call additionally joins running workers. Keep databases and other dependencies alive until that call returns. A blocking handler must impose its own deadline.

[Socket tests](../../tests/rollout/listener.py) exercise both sides of a switch, admission overflow and in-flight shutdown. The [Blood server handle](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/server.blood) owns readiness, generations and socket lifetime.
