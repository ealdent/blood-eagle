# Buffered HTTP and channels on one listener

Use `channelhttp` when a Phoenix socket and ordinary HTTP routes share one
HTTP/1.1 port. Each route keeps its choice of inline or bounded worker
execution. A worker can optionally learn when a reader leaves. The
[shared endpoint](../) supplies application dispatch. The [socket
listener](../../channels/socket/) owns connections, upgrades, long polls
and timeouts. This adapter has no HTTP/2 dependency. For a single port
that also negotiates HTTP/2, use the [HTTP/2 adapter](../http2/).

## Start a listener

This example assumes `Library` implements `endpoint.Site`, `Rooms` implements
`channels.SocketHandler` and `SessionGuard` implements `channels.Guard`. Provide
the host services and a task pool first. The caller owns the listener
and signal watcher.

```blood
let signals = std.sys.Signals.open([.Int, .Term])?
defer signals.close() ?? ()
let listener = http.listen(4100)?
defer std.sys.Net.close_quiet(move listener)
let wire = http.SocketTransport { listener: listener.borrow().raw_fd() }
let limits = endpoint.Limits { workers: 4, max_in_flight: 16 }
provide { socket.Wire.Tcp(wire), socket.Attachment.None,
    Rooms, SessionGuard, Library, endpoint.Silent, endpoint.SharedSite(table()) } {
    channelhttp.serve_using_on(listener, signals, socket.Options {}, limits)?
}
```

`Library`, `Rooms`, `SessionGuard` and `table()` belong to the application.
`endpoint.SharedSite` implements `endpoint.Application`. Supply your own
implementation to replace the dispatch layer. By default, a worker
finishes its work when the client leaves. For cancellable reads, give
the site and the listener a fresh client registry instead. Replace
the `provide` block with the following code.

```blood
let clients = endpoint.Links.new()
defer clients.release()
provide { socket.Wire.Tcp(wire), socket.Attachment.None,
    Rooms, SessionGuard, Library(clients), endpoint.Silent } {
    channelhttp.serve_linked_using_on(listener, signals, socket.Options {},
        limits, table(), clients)?
}
```

To run deferred channel events with linked reads, prepare `endpoint.LinkedSite.new(move table)`
outside the channel worker callback. Pass the pool to a helper as a
read parameter (`pool: channelwork.Pool`) so both layers can borrow it
throughout the listener lifetime. Inside `pool.with_workers`, provide
`channelwork.Dispatch(pool)` and `channelwork.Attached(pool)` and call
`serve_linked_site_on` with that borrowed site in place of the table.
A public example can supply `channels.Guard.Allow`. Keep the session
guard on private sockets.

## Follow one request

1. The [socket owner](../../channels/socket/request.blood) handles reserved
   transport paths first. A WebSocket message or long poll consumes no
   ordinary HTTP worker slot.
2. The [adapter](receive.blood) matches each remaining buffered request on
   the owner. Inline handlers, error rendering and their middleware and
   observers must return promptly. Only worker routes enter the queue.
   Worker overload returns 503 and Retry-After. The listener matches
   the request head to enforce a smaller route body limit before sending
   100 Continue. It checks chunk sizes as they arrive and closes the HTTP/1
   connection after refusing unread input.
3. A [linked worker](../linked.blood) receives the original route,
   parameters and client identity. A GET or HEAD handler can call
   `clients.watch(id)` with the identity in its exchange. Close the
   returned handle on exit. Keep an application deadline even for a
   watched request.
4. Closing a reader or reaching the response deadline signals that
   request alone. Another request on the same keep-alive connection has a
   different identity. A client half-close counts as departure. Pipelined
   input can postpone disconnect detection. Cancellation is cooperative.
   [Ordinary writes](../LINKS.md) keep their own application deadlines.
5. Shutdown uses `limits.drain_ms`. The [runner](serve.blood) stops watches,
   closes the worker pools and joins their tasks before returning. A
   non-cooperative worker can delay that last step.

`serve_pools_on` and `serve_linked_pools_on` take a custom worker lane and
one shared handle per distinct pool. They also accept a custom `socket.Ingress` receiver for
incremental input. See [the lane setup](../../../examples/multiplex/admission.blood)
for reservations and per-key limits. Supply a wire that selects HTTP/1.1
only. The adapter replies with 501 for incremental output routes and
unsupported upgrades outside the socket mounts. For HTTP/1.1 chunked
downloads and server-sent events, use [the streaming
adapter](../http2/STREAMS.md) on the same TCP wire.

## Verify

```sh
blood build multiplex.main --dev -o build/multiplex
BLOOD_RT_LOCKDEP=strict python3 tests/chat/plain_http.py build/multiplex
BLOOD_RT_LOCKDEP=strict python3 tests/chat/linked_http.py build/multiplex
```

The [ordinary worker test](../../../tests/chat/plain_http.py) checks
admission, inline replies during overload, streamed output and shutdown.
The [linked test](../../../tests/chat/linked_http.py) saturates four admission
policies. It checks that inline health, WebSocket and long-poll heartbeats
still complete, a replacement reaches a worker once its predecessor
leaves, and timing out one response leaves the socket alive.
