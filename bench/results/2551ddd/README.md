# Counting outstanding HTTP work

A worker can accept a request before it starts running the handler.
The [occupancy option](../../../pkg/vitals/README.md#see-how-many-worker-requests-are-outstanding)
counts accepted work until the listener collects it or detaches.
An application observing admission alone still records how many offers
succeeded, without keeping the current and peak counts.

The [paired operations](../../layers/vitals.blood) construct and parse
one small request, submit it successfully, collect one abort result and
reuse the output buffer. Both run through the admission observer. An
in-process worker lane replies deterministically, so there is no worker
thread, network round trip, handler or contention on a shared meter.

Each path used **one allocation of 72 bytes** and zero buffer copies
per operation across 9,516,032 measured operations. Counting outstanding
requests added no per-request allocation. The test excludes setup and
retained memory for the meter. [Allocation checks](../../allocations.py)
enforce the two budgets.

| Run | Admission only, median ns | With occupancy, median ns |
| --- | ---: | ---: |
| [All Vitals operations](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/all.json) | 137.68 | 154.02 |
| [1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-1.json) | 929.69 | 631.66 |
| [2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-2.json) | 2,090.89 | 1,466.67 |
| [3](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-3.json) | 2,244.60 | 227.89 |
| [4](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-4.json) | 1,984.22 | 1,924.78 |
| [5](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-5.json) | 200.39 | 3,544.91 |
| [6](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-6.json) | 3,951.33 | 2,438.69 |
| [7](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2551ddd/collect-7.json) | 2,296.56 | 2,380.32 |

Concurrent builds on this shared host dominated elapsed time. We cannot
estimate the added time from these runs. Use [the listener check](../../../tests/monitor/occupancy.py)
to verify what happens when real requests are queued and collected.

## Reproduce

Use Blood 0.0.25 on Linux x86-64 at `2551ddd0`. We compiled the Vitals
benchmark file and its package dependencies in a smaller workspace.
The only source difference in those packages was a comment in
`pkg/endpoint/age.blood`. The commands below select the same operations
in the full workspace. The initial run used 41 samples, 20 ms of warmup
and a 180 ms minimum. The repeat runs selected the collection pair.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
for i in 1 2 3 4 5 6 7
do
  blood bench bench/layers -k bench_collect_ --frozen \
    --samples 71 --warmup-ms 60 --min-ms 325 --json > "collect-$i.json"
done
```
