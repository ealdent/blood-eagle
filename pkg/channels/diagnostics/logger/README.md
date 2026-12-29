# Socket logs

The [observer](observe.blood) feeds socket lifecycle records into a [bounded log buffer](../../../telemetry/). The same consumer can also handle [HTTP records](../../../endpoint/logger/). It formats each accepted record once, on a separate task. The socket owner calls the policy and offers records without waiting for space or touching the sink.

To log without a dashboard, pass the writer's buffer as a read parameter for the lifetime of the listener. Wrap the listener's attachment once.

```blood
provide { socket.Attachment.None,
          socketlog.Policy.Normal, socketlog.Observe(records),
          diagnostics.Events(256) } {
    socket.serve_bounded_linked_on(listener, signals, options, workers)?
}
```

Use the application's existing attachment in place of `socket.Attachment.None` for a cluster or publisher. With a [dashboard](../), replace `diagnostics.Events(256)` with `diagnostics.Observe(meter)`. One observer owns the batch and delivers it to both consumers. Keep the queue alive until the listener has released its sockets and delivered the final drain report. Close admission and join the writer before releasing the buffer.

## Selecting events

* `Policy.Normal` emits `socket.connect`, `socket.disconnect`, `channel.join` and `channel.leave` at info level. It warns for `socket.failure` and `socket.overload`.
* `Policy.Verbose` also offers `channel.dispatch` at debug level. The sink can filter it further. A busy channel may use the entire queue.
* To choose another policy, implement `socketlog.Policy.event` and return `.None` to skip a record. Delegate to `socketlog.level(info)` for the normal levels. The policy runs on the listener, so keep it short.

Each record names the transport and a fixed cause, empty when inapplicable. Peer and channel IDs are opaque, process-local and zero when unavailable. The listener stamps a batch with its own monotonic millisecond clock. Do not treat `observed_ms` as wall time or an event duration. The hook receives no identity, token, topic, event name, join reference or payload.

## Accounting for loss

`diagnostics.Events` accepts a per-turn bound of 1 to 4,096 observations. With Vitals, the meter's batch size sets the bound. Excess observations increment a missed count before policy selection. `socket.dropped` reports that count when space permits. A full log buffer can separately lose any offered record, including the warning. Check `records.stats()` and the sink's error counter independently.

`socket.drain` reports shutdown phase, total, released and forced sockets, group count and elapsed milliseconds. A deadline, interruption or forced release raises the level to warning. Released descriptors cannot confirm that a client received a final frame.
