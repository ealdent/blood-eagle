# Seeing a handler before its first completion

The default Vitals meter tracks total activity. Pass `true` as the
second argument to `Meter.new` to also see how many handlers are
running on each retained route. That lets an operator identify the
slow route during a burst even if it has never finished a request.
See the [listener check](../../../tests/monitor/listener.py) and
[usage guide](../../../pkg/vitals/README.md#see-requests-while-they-run).

The [driver](../../layers/vitals.blood) warms the label table and then
measures one start and one completion at a time. The optional tracking
adds a second label lookup. Both measurements include the aggregate
counters and histograms. All five runs measured **zero heap allocations
per start and completion** in each case below.

| Vitals mode | Median ns | Range of run medians in ns |
| --- | ---: | ---: |
| Totals only | 968.7 | 446.4 to 1502.5 |
| One retained label | 1202.6 | 1106.3 to 1529.3 |
| 128 retained labels | 1222.1 | 606.2 to 1448.4 |
| 128 labels with per-route activity | 1479.7 | 754.3 to 1693.1 |
| 128 labels with room for 16 | 1277.3 | 995.3 to 1393.3 |

Per-route activity increased the median in four of five paired runs.
The fifth changed in the opposite direction. Variation in the control
cases is large enough that these data cannot establish a stable cost
in nanoseconds. The tests cover an uncontended meter. They exclude
first-use label allocation, concurrent dispatch, snapshots and rendering.

## Repeat

Use the sources from `fe9c67f745ab73abf709eb47752d97631ed91bd3` with Blood 0.0.25.
The run used the [Vitals benchmark file](../../layers/vitals.blood)
and its dependencies alone to reduce build time. All direct Blood
sources in the four local dependencies matched the named revision.
From that checkout, run the command below five times. Pick an available
CPU and change the output file each time. Other compiles on this host
shared the overall CPU budget.

```sh
BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict taskset -c 3 blood bench bench/layers/vitals.blood \
  --frozen --samples 31 --warmup-ms 20 --min-ms 85 --json >run1.json
```

[Run 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fe9c67f/run1.json) · [Run 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fe9c67f/run2.json) · [Run 3](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fe9c67f/run3.json) · [Run 4](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fe9c67f/run4.json) · [Run 5](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/fe9c67f/run5.json).
Each table cell uses the medians in the corresponding `complete_` cases.
The `accept_` and `refuse_` cases independently exercise worker admission.
