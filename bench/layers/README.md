# Layer benchmarks

These are ordinary consumers of the public package APIs. Run all layer measurements or filter their function names.

```sh
python3 bench/layer_runs.py --samples 7 --min-ms 25
blood bench bench/layers -k route_ --json
blood bench bench/layers -k pulse_ --json
```

The [Vitals driver](vitals.blood) compares
[admission and request counters](../results/a176ad8/). Run
`blood bench bench/layers/vitals.blood --json`. The `collect_` pair
also takes back the result after each offer. Both construct a complete
request for each iteration. The `complete_` cases reuse events to
measure [request and failure counters](../results/4a0e5e9/) after registration.

The [allocation checks](../allocations.py) cover collecting those
offers, [building a retry reply](expiry.blood), and [recording
the outcome](telemetry.blood). The default retry delay uses static
headers. The event tests reuse a queue and literal route labels.
Only `telemetry_queue` includes the one-time reservation of 256 slots.
See [the separate layer measurements](../results/f7c9da8/) and
[the cost of a reported failure](../results/3abaf0d/).

The [matched response driver](response.blood) measures dispatch and the
final request ID with short text and 64 KiB binary replies. It checks
[allocations and buffer copies](../results/a23cfb3/) separately from
listener and network measurements. Run
`blood bench bench/layers/response.blood --json`.

The [full runner](../layer_runs.py) selects complete files in batches of at most 96 cases. It compares Blood's JSON rows with the public benchmark declarations and fails on a missing, extra or duplicate measurement. The combined report retains the ordinary `layers.bench_*` names. Running all 187 cases inside one generated executable exceeded Blood 0.0.25's resolver depth before the first sample.

A standalone application that imported the router and changes package built and ran, but a whole-project `blood check --all-errors` also checked unused benchmark functions. It rejected their access to the performance timer through the application's dependency edges. Measuring from here keeps the timer out of application packages and exercises the same public boundary available to users.

Earlier result files retain their original names. When comparing across the move, drop the old package prefix and look under `layers`. The controller and view functions now include `controller_` and `views_` in the name. The resolve, verified path and wildcard host functions also include `route_`. The asset CPU sample now calls the same standard library operations directly because the builder's integrity helper is private.

## Negotiation and pagination

Run `blood bench bench/layers -k controller_ --samples 11 --warmup-ms 25 --min-ms 50 --json`.
The [same GET request](query.blood) exercises format selection, decoding
twice and reusing an already decoded query. The [recorded measurements](../results/a815d78/)
separate the benefit of scalar selection from reserving space for the complete query.

### Typed middleware and layouts

Run `blood bench bench/layers -k context --samples 7 --min-ms 20 --json`. The [pipeline case](context.blood) starts with one parsed request, runs two steps, rejects every second call, and counts response hooks. Rendering and routing are outside the timed loop. `context_guarded` adds a prefetch step between the first step and authorization. The guard reads the assigns and skips the prefetch on every second request. Authorization still runs. The layout case escapes a short title and prepares a heading, main region and full HTML document. It excludes HTTP serialization. In a native Blood 0.0.23 run on Linux the middleware case allocated no heap memory across 114,688 iterations. The nested page allocated five times and used 664 heap bytes per iteration. Compilation on the same host made elapsed time unstable.

## Verified links

Run `blood bench bench/layers -k route_ --samples 15 --min-ms 50 --warmup-ms 25 --json`.
The [URL cases](host_links.blood) use the same 128-route table, member ID
and query as `route_verified_path`. Compare `route_verified_url` with
`route_hosted_url` to isolate the configured origin lookup. The
`route_forwarded_url` case also encodes a tenant prefix and verifies
the final path against a parent router. Table construction and origin
validation happen before timing.

The Blood 0.0.24 Linux measurements compare the router from `93a9656`
with the version that writes the trusted origin and encoded path into
the same buffer. Only the path slice participates in routing. A short
query or fragment gets 16 bytes of initial spare capacity. Larger values
grow the buffer as needed.

| Case | Allocations per call | Heap bytes per call |
| --- | ---: | ---: |
| Verified path | 2 → 1 | 96 → 64 |
| Verified URL | 4 → 1 | 232 → 72 |
| Named origin | 4 → 1 | 232 → 72 |
| Forwarded URL | 5 → 2 | 336 → 136 |

The forwarded URL retains the child's separate checked buffer. See the
[original](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/layers/results/links-before.json) and [combined](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/layers/results/links-after.json)
samples. Both used the two route benchmark files in an isolated package.
Other builds shared the machine. The elapsed measurements varied widely
and do not establish a latency improvement.
