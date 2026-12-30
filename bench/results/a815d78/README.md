# Query allocation cost on Blood 0.0.25

The [six-field GET](../../layers/query.blood) contains a space, a repeated
filter, an escaped name, a cursor and an explicit JSON format. Both
implementations validate all fields. The explicit format takes precedence
over the HTML Accept header. The fixture parses the HTTP request before
timing and reads the cursor as text. It excludes routing, SQL and rendering.

Each cell reports allocations and heap bytes per iteration.

| Operation | [Original](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a815d78/before.json) | [Scalar selection](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a815d78/unreserved.json) | [With bounded reservation](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a815d78/after.json) |
| --- | ---: | ---: | ---: |
| Select the format | 3 / 696 | 1 / 104 | 1 / 104 |
| Select the format then decode the query again for pagination | 6 / 1,392 | 4 / 800 | 3 / 600 |
| Select the format and paginate from one decoded query | Unavailable | 3 / 696 | 2 / 496 |
| Read a single book title from six form fields | 2 / 592 | 2 / 592 | 1 / 392 |
| Group those fields as a nested book | 12 / 1,944 | 12 / 1,944 | 11 / 1,744 |

The scalar path saves the vector of all pairs. The complete path already
counts separators to enforce a limit, so it can reserve for the expected
number of fields before the first insertion. Cap that hint at 64 entries.
Redundant separators can overestimate capacity, especially for a sparse
query. Entirely empty input never creates the vector. Large values can
still allocate while each percent-encoded field is decoded.

The raw timing samples include competing compiler jobs on a shared Linux
host. Even the unchanged negotiation fixture varied considerably. Use the
allocation counts for this comparison. The results say nothing about
network latency.

## Reproduce

Run in the project at a815d78.

```sh
blood bench bench/layers -k controller_ --frozen --samples 11 --warmup-ms 25 --min-ms 50 --json
```

For the saved runs the workspace was narrowed to `pkg/controller` and a
`bench/reader` package with the same `layers` name, the two source files
[controller.blood](../../layers/controller.blood) and [query.blood](../../layers/query.blood),
and only their controller and HTTP dependencies. The baseline used
0f0960b
with the same query fixture excluding the new `query_once` function. The
intermediate run used the scalar decoder with an owned selector and no
reservation. The final run borrows the selector. The existing [allocation
check](../../allocations.py) runs these fixtures in the full package.
