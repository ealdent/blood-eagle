# Static development server and reload

`devserver.serve` starts a loopback HTTP server for a trusted public directory. It serves mutable files, checks the directory for changes and publishes browser reload events. Each launch has a new cursor namespace. A browser reconnecting with an old `Last-Event-ID` receives a reload immediately.

```blood
provide { std.sys.Host, std.tasks.PoolTasks } {
    devserver.serve(4001, devserver.Options { root: "priv/static" })?
}
```

The application controls its browser behavior. It can opt in with a native EventSource or use any other SSE client.

```js
const source = new EventSource("http://127.0.0.1:4001/__eagle/reload")
source.addEventListener("reload", () => {
  source.close()
  location.reload()
})
```

Hosts are restricted to `127.0.0.1` and `localhost` on the configured port. The SSE endpoint accepts its own origin and the two local origins on port 4000 by default. Pass exact origins in `Options.origins` to change the cross-origin list. A successful subscription produces `ready`, followed by `reload` when files change. Live event JSON includes create, modify and remove counts plus up to 16 relative paths. Check `truncated` before using the sample for selective reloading. A reconnect that missed changes can carry an empty object. `GET /__eagle/status` returns the current cursor.

## Scheduling and limits

HTTP file reads run on bounded workers through [endpoint.run](../endpoint/README.md). A separate watcher task collects metadata while the HTTP reactor handles event delivery. Startup opens the signal watcher before forking, preserving graceful shutdown on Linux. A wake flag interrupts the watcher's wait on shutdown.

The default scan interval is 200 ms, with an allowed range of 10 ms to 60 seconds. A scan compares file size, identity and modification time. Scans cost one metadata walk of the public tree. The design keeps the same snapshot operation available under both real and in-memory filesystem layers, with no foreign package grants. Several edits during a scan interval may coalesce. A change that preserves all observed metadata can escape detection. Symlinks, hidden files and build outputs are excluded. A scan failure emits one `watch_error` and retains the last good snapshot. Recovery emits a reload.

Defaults allow 256 connections and 16 in-flight file requests, cap buffered files at 16 MiB, and reject nonempty request bodies. Idle request and stalled write limits are 10 and 15 seconds. The development server disables precompression and immutable caching while files change. Use [staticfiles.Site.load](../staticfiles/README.md) for a published generation.

## Replacing parts

- Call `Watcher.new(root)?` and `watcher.poll()?` yourself to run a build or update another transport.
- To share your own HTTP port, provide `http.SseHub.Memory` and `Feed(epoch)` around your endpoint. Open the signal watcher before spawning `monitor` in a task, stop it with a wait flag, and join the task at shutdown. Route authorized GET requests through `subscribe(meta, lastId)` in the inline exchange. The caller owns origin checks on a custom route.
- To run just the event stream and status routes on their own port, bind a loopback `http.BoundServer` and call `devserver.serve_events(move server, origins)` under `http.SseHub.Memory` and `Feed(epoch)`. Keep the server handle for graceful shutdown. The [CLI](../../tools/eagle/#refresh-a-browser-after-the-app-starts) shares the feed with the source watcher and never serves the source tree.
- To use another change source, call `Reload.announce("reload", payload)` under the feed and omit the polling task.
- To expose a [development build report](../../tools/eagle/#inspect-a-development-build), provide `BuildReport` and call `serve_reporting` in place of `serve_events`. A report must be a small memory read. `notify_build(json)` publishes a bounded `build` event without advancing the running process revision. The static development server does not expose these routes.

Run `blood test pkg/devserver`. The [streaming example](../../examples/streaming/README.md) includes filesystem, socket, browser and timing checks.
