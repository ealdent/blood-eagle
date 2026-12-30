# The cost of a reported HTTP failure

A handler can record how it selected a response. For example,
a middleware refusal with status 403 can still produce a 303 redirect.
At `3abaf0d0` the [request logger](../../../pkg/endpoint/logger/)
carries a fixed source and status through the same bounded buffer
as the final application status.

The buffer for 256 records used 50,448 heap bytes before and after the
change. The new optional fields fit next to the status without growing
the backing allocation on this build. A failure record with static
labels took no allocations to enqueue and remove. Formatting and
writing the log line happen separately in the consumer.

| Operation | Allocations | Bytes | Median ns | p95 ns |
|---|---:|---:|---:|---:|
| Complete a request | 0 | 0 | 2,763.5 | 8,919.5 |
| Complete with a reported cause | 0 | 0 | 370.7 | 10,724.9 |
| Expire before dispatch | 0 | 0 | 302.5 | 10,714.9 |
| Filter structured parameters | 3 | 168 | 341.2 | 56,232.8 |
| Create and release 256 slots | 2 | 50,448 | 1,681.9 | 120,161.8 |

[Full output](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3abaf0d/events.json) and [previous measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f7c9da8/events.json).
The first three rows use a warm 32-slot buffer. The filter row exercises
an independent parameter selection. CPU preemption on a busy shared host
caused large swings, including for unchanged functions. Use these runs
for allocation sizes. They cannot resolve small differences in latency.

The [allocation checks](../../allocations.py) cover static events,
reservation, admission observations and both retry paths. To measure
the [five telemetry operations](../../layers/telemetry.blood) alone, use
Blood 0.0.25 on Linux x86-64. We used the same benchmark source in a
reduced workspace with the telemetry package to limit compile time.

```sh
BLOOD_THREADS=1 BLOOD_RT_LOCKDEP=strict blood bench bench/layers \
  -k bench_telemetry_ --frozen --samples 33 --warmup-ms 80 --min-ms 225 --json > events.json
```
