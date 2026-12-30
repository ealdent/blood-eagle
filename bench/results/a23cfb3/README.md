# Does adding a request ID copy a binary response?

No second payload allocation or buffer copy appeared in these
measurements. Keep [Blood's standard header setter][headers]. It can
replace multiple existing request IDs, including mixed case spellings,
after the application's final hook. A special header-writing path
would need to preserve that behavior.

[The benchmark](../../layers/response.blood) prepares one matched
`GET /health` and reuses that request. Each measured call enters the
[endpoint adapter](../../../pkg/endpoint/adapter.blood), obtains a fresh
sequence number, dispatches through a site with no middleware, creates
the response and sets `X-Request-Id`. The benchmark consumes the lengths
of the resulting header block and body. Observation is disabled. The
measurement excludes route compilation, matching, sockets and delivery
to the client.

| Response | Calls measured | Allocations per call | Heap bytes per call | Buffer copies per call |
| --- | ---: | ---: | ---: | ---: |
| Short text | 225,280 | 0 | 0 | 0 |
| 65,536 binary bytes | 14,080 | 1 | 65,544 | 0 |
| Same body and an existing `X-Origin` | 28,160 | 2 | 65,608 | 0 |

The large replies construct a new byte vector in the handler. Adding a
second header grew the header block by one 64-byte allocation. The
[allocation checks](../../allocations.py) bound both heap use and
buffer copies for these workloads. The [behavior test](../../../pkg/endpoint/request_id_tests.blood)
checks the bytes, unrelated headers and final request ID.

Each run starts its request IDs at 1. Header growth can differ
for longer values. Host contention varied widely across the three cases,
so the [raw batch timings](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a23cfb3/dispatch.json) cannot establish how much time
the header setter took.

## Reproduce

Use Blood 0.0.25 on Linux x86-64. We took the endpoint, route and
flow sources from `a23cfb3f` and built the single benchmark file in
a reduced workspace with those three local dependencies. To run the
same cases in the repository, use

```sh
BLOOD_THREADS=1 BLOOD_RT_LOCKDEP=strict blood bench bench/layers/response.blood \
  -k bench_ready_ --frozen --samples 55 --min-ms 245 --warmup-ms 80 --json > dispatch.json
```

[headers]: https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/routes.blood#L360-L374
