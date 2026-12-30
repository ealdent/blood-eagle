# Admission when every LiveView slot is occupied

[Owner directories, stores, jobs and uploads](../../../pkg/pulse/#admission-at-capacity) now remember the earliest time a session could expire. An admission before that point skips the sweep. Renewing or removing the oldest entry can leave a conservative estimate. At the cutoff one scan refreshes the bound and removes expired entries.

The [fixtures](../../layers/pulse_owners.blood) fill each structure before timing. Every operation happens before expiry. We compared the [previous](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c2f06bc/owners-base.json) and [current](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c2f06bc/owners-check.json) code using 15 samples each, then ran 31 samples each in reverse order ([current](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c2f06bc/owners-check-repeat.json), [previous](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c2f06bc/owners-base-repeat.json)). The relevant change is c2f06bc on Blood 0.0.24. Other builds shared the machine.

| Operation | Entries | Previous allocations / heap bytes | Current allocations / heap bytes |
| --- | ---: | ---: | ---: |
| Refuse a new owner | 64 | 1 / 72 | 0 / 0 |
| Refuse a new owner | 4,096 | 1 / 4,104 | 0 / 0 |
| Refuse a store entry | 4,096 | 6 / 4,304 | 5 / 200 |
| Refuse a job | 4,096 | 1 / 4,104 | 0 / 0 |
| Refuse an upload | 256 | 1 / 264 | 0 / 0 |
| Sweep without expiration | 4,096 | 1 / 4,104 | 0 / 0 |
| Visit an owner | 4,096 | 0 / 0 | 0 / 0 |

With 4,096 owners the two median refusal costs went from 25.5 and 31.3 µs to 98 and 69 ns. Successful visits went from 106 to 256 ns in the first pair and 334 to 130 ns in the second. There is no clear direction for a successful visit.

## Check allocation costs

The [checker](../../../tests/pulse/allocations.py) covers these operations, a [saved edit](../1f53f3f/), a direct join, and two inactive page changes. It checks cumulative heap bytes and allocation counts without timing thresholds.

```sh
mkdir -p build
blood bench bench/layers -k live_owners_ --samples 15 --min-ms 100 --json > build/owners.json
blood bench examples/pulse/phoenix --samples 15 --min-ms 100 --json > build/board.json
python3 tests/pulse/allocations.py build/owners.json build/board.json
```

To check the archived samples, run `python3 bench/raw.py fetch` once from the repository root.
Then substitute [`bench/results/c2f06bc/owners-check.json`](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c2f06bc/owners-check.json)
and [`bench/results/1f53f3f/phx-fused-work-all.json`](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1f53f3f/phx-fused-work-all.json)
for the two JSON paths. The check itself runs offline.
