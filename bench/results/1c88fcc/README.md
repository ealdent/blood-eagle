# Allocation cost of committing a LiveView revision

The [count fixture](../../../examples/pulse/phoenix/count_bench.blood)
starts with forty bird sightings. The round trip submits a form, runs a queued
count on the benchmark thread, then delivers its completion to the live session.
It includes both encoded updates. It excludes socket traffic and scheduling.

| Cost per iteration | [Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1c88fcc/before.json) | [After](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1c88fcc/after.json) |
|---|---:|---:|
| Round trip allocations | 133 | 97 |
| Round trip heap bytes | 58,417 | 44,896 |
| Round trip buffer copies | 54 | 29 |
| Group sightings alone, allocations | 8 | 8 |
| Group sightings alone, heap bytes | 6,072 | 6,072 |

The encoder now sees a proposed revision. If encoding fails, the original
state, markup, slots and byte accounting remain available to the client.
A single changed region retains only the old contents of that region and
its state for rollback. The caller can drop the defensive copy of the page.
External effects still require their own transaction.

## Reproduction

Use Blood 0.0.25 with the live package and example code at `7bb6cf5` and
`1c88fcc`. The measurements ran in an isolated workspace with those same
live sources. The framework checkout includes additional unrelated packages.

```sh
blood bench examples/pulse/phoenix -k tally_ --samples 15 --min-ms 100 --json
```

Both runs shared the host with compiler work. The round trip took a median
52 µs before and 215 µs after, while the unchanged grouping fixture moved
from 8.7 µs to 4.1 µs. There were 120 and 480 timed round trips respectively.
These runs support an allocation comparison. They leave the effect on
elapsed time unresolved. [The allocation check](../../../tests/pulse/allocations.py)
allows changes in small buffers while guarding against copying the page again.
