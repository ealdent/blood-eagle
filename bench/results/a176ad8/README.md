# Request and admission counters

Warm completions with a long route label saved one 64-byte heap allocation
each. Looking up the method and pattern as separate borrowed strings avoids
building a temporary combined string while holding the meter lock. Short
patterns can already fit inline. An extra map per distinct retained method
is the trade-off. The number of methods cannot exceed the series limit.
These measurements exclude the memory used when the series are first
created.

The [driver](../../layers/vitals.blood) exercises the same meter methods
that the endpoint observer calls. The aggregate case disables route series.
The next two cases retain one or 128 rotating labels. The full case
offers 128 labels after filling a 16-series registry. There are four
methods per path for the rotating cases. Each iteration starts and
finishes one event, including a worker delay.

The other four cases parse a small HTTP request and hand it to a
deterministic worker lane. Acceptance with observation skips the meter
lock. Refusing the same request records the route, count and budget under
the lock. One allocation is already present for the request. There are
no sockets or actual worker threads in this fixture.

| Case | Before ns | After ns | Before allocations / bytes | After allocations / bytes |
| --- | ---: | ---: | ---: | ---: |
| `accept_observed` | 366.8 | 358.3 | 1 / 72 | 1 / 72 |
| `accept_plain` | 329.4 | 317.9 | 1 / 72 | 1 / 72 |
| `complete_aggregate` | 1192.2 | 1292.5 | 0 / 0 | 0 / 0 |
| `complete_label_1` | 1431.5 | 1357.7 | 1 / 64 | 0 / 0 |
| `complete_label_128` | 1418.6 | 1440.6 | 1 / 64 | 0 / 0 |
| `complete_label_full` | 1425.6 | 1463.1 | 1 / 64 | 0 / 0 |
| `refuse_observed` | 1444.4 | 1329.0 | 1 / 72 | 1 / 72 |
| `refuse_plain` | 439.3 | 445.2 | 1 / 72 | 1 / 72 |

Times are the median of four run medians on a busy shared host. Even
the unchanged aggregate case moved by 8%. The timing differences are
inconclusive. Allocation counts agreed in every run of each revision.
The reason to keep the change is the reduction in temporary allocations
inside the lock.

## Repeating the measurement

Use Blood 0.0.25. Compare the driver and package sources at `c150ddf3`
and `a176ad8a`. The [raw reports](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a176ad8/vitals.json) use the order ABBA BAAB
on CPU 3 with `BLOOD_THREADS=2` and `BLOOD_RT_LOCKDEP=strict`. Each
run built only the Vitals driver in a workspace containing its four
local dependencies, `vitals`, `endpoint`, `flow` and `routes`. To select
the same file from this workspace, run

```sh
blood bench bench/layers/vitals.blood --frozen --samples 17 --warmup-ms 40 --min-ms 180 --json
```
