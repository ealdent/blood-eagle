# Building and observing an expired reply

The [queue experiment](../679fc71/) measured time at the socket.
These two smaller tests isolate the reply and event independently.
They omit the clock, scheduler, serialization and delivery.

## HTTP headers

At `f7c9da85`, [the expiry builder](../../../pkg/endpoint/age.blood)
can use one constant pair of headers when the retry delay is one second.
For another delay it appends both headers to a new response. The reference
case uses the previous two header replacements. The [byte checks](../../../pkg/endpoint/age_tests.blood)
compare both paths for zero, one, two, 3,600 and the maximum unsigned delay.

| Retry delay | Builder | Allocations | Heap bytes | Median ns | p95 ns |
|---|---|---:|---:|---:|---:|
| 1 s | Replace | 1 | 64 | 1,875.2 | 5,774.2 |
| 1 s | Constant | 0 | 0 | 19.1 | 521.4 |
| 120 s | Replace | 1 | 64 | 2,629.0 | 5,080.7 |
| 120 s | Append | 1 | 64 | 345.8 | 4,484.1 |

[Source](../../layers/expiry.blood) and [samples summarized by Blood](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f7c9da8/headers.json).
All responses have status 503, a standard body, `Retry-After` and
`Cache-Control: no-store`. The benchmark consumes header length and
keeps the delay opaque to the compiler.

## Logging a skipped request

At `379309b0`, the [observer](../../../pkg/endpoint/logger/) sends a
typed expiry record through the same bounded buffer as a completion.
The [benchmark](../../layers/telemetry.blood) inserts and removes one
literal record at a time from a 32-slot queue. It measures creating
a 256-slot queue separately.

| Operation | Allocations | Heap bytes | Median ns | p95 ns |
|---|---:|---:|---:|---:|
| Stop, offer and remove | 0 | 0 | 1,863.2 | 6,266.5 |
| Expiry, offer and remove | 0 | 0 | 148.3 | 12,713.4 |
| Reserve 256 slots | 2 | 50,448 | 17,191.5 | 50,358.5 |

[Full output](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f7c9da8/events.json). These are static fields. Arbitrary structured
parameters can allocate. Formatting and writing happen in the consumer.
A [separate stalled-writer test](../../../tests/monitor/logging_test.py)
checks that the server keeps answering when the queue fills.

## Rerun

Blood 0.0.25 on shared Linux x86-64, with strict runtime lock checks.
We used reduced workspaces containing just the measured benchmark and
its transitive packages to save compile time. The filters below select
the same functions in the full workspace.

```sh
export BLOOD_RT_LOCKDEP=strict
BLOOD_THREADS=2 blood bench bench/layers -k bench_expiry_ --frozen \
    --samples 41 --warmup-ms 20 --min-ms 160 --json > headers.json
BLOOD_THREADS=1 blood bench bench/layers -k bench_telemetry_ --frozen \
    --samples 33 --warmup-ms 80 --min-ms 225 --json > events.json
```

Other processes repeatedly preempted the timed loops. The wide p95
spread makes the exact timing ratios unreliable, especially between
the two log records. Use the allocation counts when budgeting a burst.
