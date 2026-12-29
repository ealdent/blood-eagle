# Stop a request when the client leaves

A normal worker continues running after a client disconnects. Use
[linked workers](linked.blood) when the operation is a read, a
cancellable wait or another action the application can safely abandon.
By default, the listener drops GET and HEAD requests that disconnected while queued. A running
handler decides what to do at a cancellation point.

```sh
blood build catalog.main -o build/catalog
python3 tests/linked.py build/catalog
python3 bench/disconnect.py --catalog build/catalog --pairs 12 > build/disconnect.json
python3 bench/disconnect.py --check build/disconnect.json
```

The [listener test](../../tests/linked.py) fills three slots with one
worker. It starts a slow lookup, queues another, then requests an
unrelated book. A fourth worker request gets 503. The health check
stays available. Both slow clients leave. The first lookup wakes early,
the second never enters the site and the worker serves the third client.
The test repeats with ordinary TCP closes and resets in a single pool,
a reserved pool and a per-book queue. It also checks repeated requests
on the surviving connection. [Costs and timings](../../bench/results/88a8d91/)
cover the original single-pool implementation.

## Connect a site

Create one [Links](visits.blood) registry for the listener. Give the
same instance to the code doing the work and the server. Release it
after the call returns. The [catalog](../../examples/catalog/main.blood)
uses a shareable data layer and the application's ordinary site.

```blood
let links = endpoint.Links.new()
defer links.release()
provide { Reads(links), MySite, endpoint.Silent } {
    endpoint.serve_linked(port, routes(), endpoint.defaults(), links)?
}
```

As with the bounded adapter, provide the host services and task pool.
Use `serve_linked_on_signals` for a signal watcher opened before
starting application tasks. This entry point handles a single buffered
HTTP/1 listener. The [shared HTTP/1.1 adapter](channelhttp/) adds
WebSocket and long-poll paths under the same admission policy for
ordinary requests. The [multiplexed adapter](http2/#cancel-a-buffered-read)
also accepts a registry for HTTP/2 and negotiated HTTP/1.1. The compact
adapter keeps its ordinary worker policy.

The default `Links.new()` policy tracks GET and HEAD. A queued POST,
PUT, PATCH or DELETE follows the ordinary worker path even if the
connection closes. It has no client identity. Use `Links.new(.All)`
only if the application can safely withdraw **every** queued request.
A running operation must still cooperate.

### Combine admission policies

Keep your limits, classifier and partition functions. Pass the same
registry and signal watcher when binding the site. The catalog runs
either policy with `build/catalog linked`. Its HTML reservation and
per-book limits remain separate options.

| Queue | Entry point |
| --- | --- |
| One worker pool | `endpoint.serve_linked_on_signals` |
| Two classes | `endpoint.serve_reserved_linked_on_signals` |
| Per-key limit | `keyed.serve_linked_on_signals` |
| Per-key limit in the reserved class | `keyed.serve_reserved_linked_on_signals` |

An application owning its own `http.WorkerLane` can use
[`endpoint.run_linked`](linked.blood). Provide that lane and an SSE hub,
then pass a linear vector with one shared handle per pool. The adapter
consumes the handles. After the wire drain it stops admission, wakes
outstanding watchers, closes all pools and joins their tasks. Rejected
jobs release their registration immediately.

The per-key queue owns requests until their key can run. If an eligible
client leaves while waiting, the listener wakes, removes that visit and
collects an aborted completion before promoting another waiter. Neither
the running handler nor another key has to finish first. A request
already handed to a Blood worker still occupies a slot through collection.
The worker checks the identity before dispatch and can skip a departed
read. A handler already running must opt into cancellation.

[The queue benchmark](../../bench/withdraw.py) times a different case
from the one-worker experiment above. It leaves the original request
connected, closes only its waiter and measures a lookup on another key.

```sh
python3 bench/withdraw.py --catalog build/catalog --pairs 12 > build/queued.json
python3 bench/withdraw.py --check build/queued.json
```

### Use the client identity

The route's ordinary middleware and handler receive `tx.client` in
the exchange. Only a linked worker sets that field. Pass its optional
value through to an operation that benefits from cancellation. The
[catalog lookup](../../examples/catalog/books.blood) does the following.

```blood
if client is .Some(visit) {
    let .Some(source) = links.watch(visit) else { fail LookupError.Abandoned }
    defer source.close()
    let token = source.token()
    let wait = std.num.min(delay_ms, timeout_ms)
    if token.wait_timeout(wait * 1000000) { fail LookupError.Abandoned }
    if delay_ms >= timeout_ms { fail LookupError.TimedOut }
}
```

A missing watch means the request already ended. A live watch gives
the caller a handle to close on every path. Borrow the token for the
duration of the operation. Multiple observers of a request share its
signal. A worker that checks only `links.connected(visit)` gets a
snapshot and leaves no waiting handle.

The listener can only respond to a transport event it actually observes.
The current Blood HTTP/1 worker transport treats the peer closing its
write side as departure, including a TCP half-close. A proxy might
hold its own upstream connection open after the downstream client
leaves. Keep independent deadlines for external operations. In the
catalog an abandoned lookup records status 499 and no body for the
observer. The peer has gone by then. A 499 is never required as a
wire response.

## Keep effects separate

Completion, disconnection and the end of server drain retire a request
and signal outstanding watches. An already-started operation can race
a disconnect. A cancellation signal says nothing about the commit
status of a database transaction. Never infer that a write rolled back.
Keep work that must finish under its own [application owner](../../docs/work.md)
or [durable queue](../work/durable/).

## Replace the listener

The public registry operations are also the contract for another
adapter. Per-listener ownership prevents commands from crossing between
servers. Use a fresh registry for each listener lifetime and keep
identities within the registry that issued them.

1. Call `links.start(limit)` once with a positive limit up to
   `endpoint.MAX_IN_FLIGHT`. A second start fails, even after stop.
   Use `Client.from_http(meta)` for Blood's connection generation and
   request ID. With a different transport use `Client.new(connection, request)`.
   Only one live request can occupy a key. Include a stream ID for a
   multiplexed transport and never reuse an identity.
2. Apply `links.tracks(req.method())` on admission and dequeue. For eligible requests call `links.admit(id)` before handing off the request. Refuse on
   failure. On failure of the subsequent queue admission, retire the
   registered identity. The worker pool still accounts for all queued,
   running and uncollected results.
3. Check `links.connected(id)` on dequeue, pass the client identity
   into the normal exchange and call `links.retire(id)` on completion.
   Report transport departure with `links.abandon(id)`. A late notification
   for an old identity cannot cancel the next visit.
4. An optional holding queue can mark an eligible visit with
   `links.park(id)`. The standard `Track` layer shares the reactor's wake
   handle. The first uncollected withdrawal signals that handle. On a
   wake, take `links.withdrawn()` until empty, compare each full identity
   against the queued job and return one completion per removed job.
   Ignore already promoted jobs, whose workers return their completions.
   The notification list is bounded by the admission limit. Use one owner
   and collect withdrawals before releasing or reusing permits.
5. Call `links.stop()` before joining workers. It closes registration
   and wakes watchers outside the shared lock. Then release the registry.

The registry stores one record per admitted request. Only the first
watch of a request allocates its cancellation source. Removal swaps
the last watched entry into the vacated slot and repairs its index.
A client that leaves the queue still occupies a worker admission slot
until the reactor collects its completion. Run `blood bench bench/layers -k linked_`
to measure both registration paths and `python3 bench/traffic.py --compare-linked`
to compare ordinary requests.
