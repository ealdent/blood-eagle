# Bounded dispatch for buffered HTTP

Use `endpoint.serve_bounded` by default. This optional adapter tests how far a listener can specialize the same [application interface](../pool.blood) when it needs only ordinary buffered replies. On a shared host the results varied with worker count. The smaller implementation also gives up features.

```blood
provide { std.sys.Host, std.tasks.PoolTasks, MySite, endpoint.Silent } {
    dispatch.serve(4100, table(), endpoint.defaults())?
}
```

`MySite` implements `endpoint.Site`. The declaration table, middleware, inline policy, observation, request IDs, admission and response size limits work as in [the regular listener](../README.md). The optional dependency is named `dispatch`. Try it in the catalog with `build/catalog compact`.

[Paired HTTP measurements](../../../bench/results/ba11543/) cover this adapter and a trial that reused a reactor wake handle in each worker. With eight JSON clients the trial cost more CPU and throughput fell in all six pairs. The adapter still acquires a reference when a completed batch needs a wake.

## One listener

- One reactor owns [the lane](lane.blood) for one lifetime. It claims the wake handle, assigns a slot to each accepted request and reads completions. No other task submits requests or releases permits. Foreign owners cannot submit, drain or stop the lane.
- Two fixed-size channels each hold at most `max_in_flight` elements. A permit remains occupied while a job waits, while its handler runs and while its result awaits collection. The final channel has room for every issued permit, so handlers can return without waiting for the reactor to read. Request counts alone do not bound application allocations.
- A [worker](pool.blood) checks the optional [age limit](../README.md#refuse-work-that-waited-too-long) as it takes a job. It publishes a reply with the original connection slot and generation. The reactor checks the generation before it sends a reply. Disconnect does not cancel started work. Handlers need their own deadlines.
- The first uncollected completion signals the reactor. The reader clears this flag **before** draining replies. A concurrent completion is either in that drain or arms another wake. An empty additional drain is harmless.
- On shutdown the [listener](serve.blood) closes the job channel, joins workers and wipes queued request buffers and uncollected response payloads. A handler that never returns can delay process exit past the network drain deadline.

Use other adapters for reserved capacity, Unix sockets, custom transports, spooled bodies, streams, upgrades or reusable reactor lifetimes. The catalog rejects `BLOOD_HTML_WORKERS` in compact mode. No route silently switches to synchronous execution to avoid queueing.

## Share a work budget across listeners

For Linux deployments that control every process using the same user ID, try
`dispatch.serve_many(port, routes, limits, 4)`. The catalog exposes this as
`BLOOD_LISTENERS=4 build/catalog compact`. One listener is the default.
The group accepts 1–32 listeners subject to the runtime's carrier limit.
It binds all loopback sockets before starting any worker. With multiple
listeners it requests `SO_REUSEPORT`. This lets other eligible processes
share that port too. Use the single listener when you need exclusive binds.

The kernel assigns **connections** to listeners. Keep-alive requests stay on
their original listener and connection and buffer limits apply separately
to each listener. A small set of busy connections can be unevenly distributed.
Inline work can run on multiple reactors at once. Application services and
observers must support that concurrency.

All listeners share the route table, request ID counter, worker count,
admission budget and [job queue](shared.blood). An accepted job occupies one
permit through queueing, execution and reply collection. The [return path](shared_lane.blood)
identifies the accepting listener separately from its connection ID. The
first uncollected reply wakes that listener. If the listener is gone, the
[worker](shared_worker.blood) discards late results and releases their permits.

The [group owner](listeners.blood) requests shutdown on all listeners on
SIGINT, SIGTERM or the first listener exit. It joins the draining reactors,
closes the shared queue and joins the workers. As with one listener, handlers
need their own deadlines. The process can outlive the socket drain period.

## Check the boundary

```sh
blood test --engine native pkg/endpoint/dispatch
blood build catalog.main -o build/catalog
python3 tests/listener.py build/catalog
BLOOD_THREADS=1 python3 tests/listener.py build/catalog
python3 bench/traffic.py --compare-dispatch
python3 bench/traffic.py --compare-dispatch --sweep-listeners 1 2 4
```

[Unit tests](lane_tests.blood) force incorrect ownership, slot exhaustion and pending replies. The [listener tests](../../../tests/listener.py) run the same network conditions against both implementations.
