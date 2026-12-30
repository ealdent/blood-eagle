# Worker body admission

The [worker body limit](../../../pkg/endpoint/#limit-admitted-body-bytes)
adds no per-request allocation in these seven warmed cases. The
[recorded run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c7578d3/payload.json) covered **914,432 measured operations**
on Blood 0.0.25, Linux x86-64. All cases recorded zero buffer copies.

| Offered body | Result | Allocations per offer | Heap bytes per offer |
| --- | --- | ---: | ---: |
| Empty | Accepted with or without the gate | 1 | 72 |
| 4 KiB | Accepted with or without the gate | 1 | 4,162 |
| 4 KiB | Worker lane full, with or without the gate | 1 | 4,162 |
| 4 KiB | Over a 4,095-byte budget | 1 | 4,162 |

The [fixture](../../layers/payload.blood) constructs and parses a POST,
offers the request to an in-process worker lane and collects an abort
for each accepted request. It verifies the returned body length on
refusal. With a full lane the gate must undo its reservation. With a
full byte budget it refuses before the inner lane. All paths check
the result and every gated run verifies that no bytes remain held.

The allocation is for the request buffer including its headers.
The zero-copy counter describes additional buffer copies tracked by
Blood. Writing bytes into a new request buffer still costs work.
The fixture reuses the result vector and ledger after warmup. It excludes
setup, simultaneous requests, worker threads and transport I/O.
A shared budget also uses atomic operations. These results say nothing
about their cost under contention. Concurrent builds on the host made
the observed timings too variable to estimate time per offer.

The [wire suite](../../../tests/http2/lanes.mjs) checks concurrent
requests separately. Two uploads fill the budget across active and
queued work. Requests with no body still reach unrelated handlers,
and stream resets return bytes after collection.

## Reproduce

Use the implementation at `c7578d3b` and the benchmark file in this
directory's commit. The recorded run used a smaller workspace with
the endpoint, routes, flow and vitals packages. The endpoint source
matches that commit. The routes package preceded the unrelated numbered
record changes in `34c4651c`. The fixture calls no record functions.

```sh
blood pkg fetch
export BLOOD_THREADS=1 BLOOD_RT_LOCKDEP=strict
blood bench bench/layers -k bench_payload_ --frozen \
  --samples 47 --min-ms 225 --warmup-ms 80 --json >payload.json
```

[Allocation checks](../../allocations.py) apply these ceilings in the
complete layer suite.
