# Owned captures and nested query allocations

[The earlier run](../b1333f9/) and [the new report](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ca91135/routing.json)
use the same route fixtures on Linux x86-64 and Blood 0.0.25. The
routing sources for the second run match `ca91135`. All 17 checksums
were nonzero. The shared four-CPU host was also compiling other packages.
Use the per-iteration allocation and copy counts for this comparison.
These samples do not establish a latency improvement.

| Operation | Previous allocations | Current allocations | Previous bytes | Current bytes |
| --- | ---: | ---: | ---: | ---: |
| [Own one short path capture](../../layers/routes.blood) | 1 | 1 | 104 | 32 |
| [Verify a link and encode five form fields](../../layers/form_query.blood) | 15 | 11 | 928 | 704 |
| Verify a link and reuse an encoded query | 1 | 1 | 136 | 136 |
| [Borrow a named field or parse a short integer](../../layers/route_info.blood) | 0 | 0 | 0 | 0 |

[Owned resolution](../../../pkg/routes/routes.blood) uses the native
capture count to reserve exactly the required vector slots. The
[query encoder](../../../pkg/routes/form_query.blood) writes all pairs
into a single buffer and sorts their offsets when needed. A caller that
preserves input order skips the offset list entirely. The measured
five-field case requires sorting and verifies its decoded values before
the timed loop.

The other 15 fixtures retained their allocation, heap and buffer-copy
counts. In particular [terminal forwarding](../../layers/forward.blood)
still used zero copies for the 64 KiB request. Preserving a parent request
took one copy.

From a current checkout, run the native fixtures and validate the counters
with [the same limits as the full layer check](../../allocations.py).

```sh
mkdir -p build
blood bench bench/layers --frozen -k route_ --samples 19 --min-ms 320 --warmup-ms 70 --json > build/routing.json
python3 bench/allocations.py --routes build/routing.json
```

To check the saved report, run `python3 bench/raw.py fetch` and pass
[`bench/results/ca91135/routing.json`](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ca91135/routing.json)
to the allocation checker. The two tighter budgets are intended to catch the previous
allocation sizes.
