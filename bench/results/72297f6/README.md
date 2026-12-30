# Recording a worker refusal

A [refusal](../../../pkg/endpoint/logger/#worker-admission) arrives
before the application assigns an ID. The log can retain a method, a
declared route, two slot counts and an optional retry delay without
reserving additional space for the queue. The 256-slot queue used the
same 50,448 bytes in [the earlier run](../3abaf0d/).

| Operation | Iterations | Heap allocations per operation | Heap bytes per operation |
| --- | ---: | ---: | ---: |
| Offer and take a completion | 192,512 | 0 | 0 |
| Offer and take an expiry | 385,024 | 0 | 0 |
| Offer and take a completion with a failure cause | 192,512 | 0 | 0 |
| Offer and take a refusal | 192,512 | 0 | 0 |
| Filter a small parameter object | 96,256 | 3 | 168 |
| Allocate and release a 256-slot queue | 3,008 | 2 | 50,448 |

All six [fixtures](../../layers/telemetry.blood) reported zero buffer
copies. [The allocation checks](../../allocations.py) guard the six
allocation budgets and copy counts. The queue cycles use static labels
on a warm 32-entry queue and consume the returned field after removal.
They exclude the HTTP stack, policy selection, JSON formatting, writing
and backpressure. The [monitor tests](../../../tests/monitor/listener.py)
check actual responses, JSON fields and Vitals counts separately.

## Reproduce

Use Blood 0.0.25 on Linux x86-64. From a locked workspace, run

```sh
BLOOD_THREADS=1 BLOOD_RT_LOCKDEP=strict blood bench bench/layers \
  -k bench_telemetry_ --frozen --samples 47 --min-ms 225 --warmup-ms 80 --json
```

For the [recorded run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/72297f6/events.json), a smaller workspace included the
same `pkg/telemetry` sources and just `bench/layers/telemetry.blood`
in a package depending only on telemetry. Other builds were active.
Use the counters for these comparisons. The timings include scheduling
delays and cannot distinguish small differences in operation time.
