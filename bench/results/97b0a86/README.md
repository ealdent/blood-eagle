# HTTP isolation after the Blood 0.0.25 upgrade

With four clients waiting 10 ms per lookup and four requesting another
book, the unrelated requests had a median p95 of **79.91 ms on the
synchronous endpoint and 0.288 ms on bounded workers**. When every client
requested a delayed lookup, workers completed about 7.8 times as many
requests per second. Cheap JSON cost more to hand to a worker. Use the
inline policy only for known short, nonblocking operations.

The [0.0.25 fixes](https://github.com/anomalyco/blood/releases/tag/v0.0.25)
include compiler performance work. The two [optimized catalog builds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/97b0a86/builds.json)
used separate empty compiler caches and had **identical executable bytes**
on this Linux x86-64 host. The HTTP numbers below measure the choice of
dispatch policy. They provide no evidence for a runtime speedup or slowdown
caused by this compiler upgrade.

## Eight persistent clients

The [paired runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/97b0a86/traffic.json) include 4,249,478 checked replies across
96 fresh server processes. Each entry is the median of four sample rates
or four per-run percentiles. For mixed traffic both columns refer to the
unrelated fast path alone. Other rows cover every reply in that workload.

| Workload | Dispatch | 0.0.24 req/s | 0.0.25 req/s | 0.0.24 p95 ms | 0.0.25 p95 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| Cheap JSON | Direct Blood | 78,522 | 81,721 | 0.229 | 0.220 |
| Cheap JSON | Synchronous | 75,189 | 74,670 | 0.233 | 0.225 |
| Cheap JSON | Bounded workers | 44,170 | 37,625 | 0.358 | 0.421 |
| Cheap JSON | Inline on pooled listener | 76,117 | 76,786 | 0.223 | 0.232 |
| Mixed, fast lookup | Direct Blood | 64 | 66 | 68.75 | 72.20 |
| Mixed, fast lookup | Synchronous | 63 | 64 | 83.59 | 79.91 |
| Mixed, fast lookup | Bounded workers | 28,674 | 30,775 | 0.317 | 0.288 |
| Delayed lookups only | Direct Blood | 96 | 94 | 144.35 | 147.97 |
| Delayed lookups only | Synchronous | 91 | 95 | 149.50 | 147.08 |
| Delayed lookups only | Bounded workers | 739 | 741 | 12.20 | 11.89 |
| Health | Synchronous | 73,143 | 72,618 | 0.237 | 0.228 |
| Health | Inline on pooled listener | 83,822 | 83,333 | 0.211 | 0.239 |

Despite identical executable bytes, the two groups of cheap worker samples
differed by a median of 13.7% across pairs. The driver and server competed
for the same CPUs. Small differences and individual short samples are
especially sensitive to scheduling. The two build times in the report
also overlapped other work and should not be used to rank compilers.

## Saturation

All of these [per-key](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/97b0a86/keys.json) and [reservation](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/97b0a86/reserve.json) samples
used 0.0.25. The two experiments checked another 346,315 replies.

| Traffic | Worker limit | Fast req/s | Fast p95 ms | Delayed req/s |
| --- | --- | ---: | ---: | ---: |
| 16 slow and 16 fast JSON | Shared pool of 8 | 1,336 | 18.945 | 769 |
| 16 slow and 16 fast JSON | At most 7 per book | 64,291 | 0.521 | 667 |
| 8 slow JSON and one fast HTML | Shared pool of 8 | 438 | 8.758 | 720 |
| 8 slow JSON and one fast HTML | Reserve one for HTML | 5,086 | 0.411 | 659 |

The cap and the reservation both preserve capacity for other requests.
The cost is a lower completion rate for the delayed lookups. Choose a
[per-key bound](../../../pkg/endpoint/keyed/) when one book can dominate
a route. A [reservation](../../../pkg/endpoint/) protects a known route
class across all keys.

## Compiler checks

Each of the [three pairs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/97b0a86/checks.json) used the same source as the HTTP
builds. Each invocation of a new compiler got a fresh local checkout
and an empty compiler cache. Both used cached package downloads. A cold
`blood check --frozen` was followed immediately by a warm check. The
first and third pairs ran 0.0.24 first. The second reversed the order.

| Check | Median seconds on 0.0.24 | Median seconds on 0.0.25 | Change within each pair |
| --- | ---: | ---: | ---: |
| Cold CPU | 195.812 | 171.270 | +8.7%, −6.3%, −22.8% |
| Warm CPU | 0.492 | 0.335 | −31.8%, −50.3%, −16.7% |
| Cold elapsed | 561.056 | 433.898 | −26.0%, +29.2%, −44.5% |
| Warm elapsed | 1.318 | 0.650 | −50.7%, −49.8%, −54.5% |

Warm checks used less CPU in every pair. Cold checks varied in both
directions. These runs were pinned to one logical CPU on a busy machine
while other builds were running. Scheduling delays affected elapsed time.
Treat these as measurements on this checkout and host.

## Reproduce the comparison

Use a clean checkout with [the comparison driver](../../toolchains.py),
the two installed compilers and a separate clean worktree for the HTTP
driver. The build command uses the same source revision for both compilers.
The older revision supplies its workspace and lock. Dependency hashes,
members and grants must match. The measurement checkout determines the Git
and Blood metadata in each HTTP report.

```sh
mkdir -p build
old="$HOME/.blood/toolchains/v0.0.24/blood"
new="$HOME/.blood/toolchains/v0.0.25/blood"
# Choose a logical CPU available on your host.
BLOOD_THREADS=1 taskset --cpu-list 4 python3 bench/toolchains.py 26ae59b "$old" --blood "$new" --revision 97b0a86 --rounds 3 > build/checks.json
BLOOD_THREADS=2 python3 bench/toolchains.py 26ae59b "$old" --blood "$new" --revision 97b0a86 --build build/pair > build/builds.json
git worktree add --detach ../eagle-traffic-25 97b0a86
out="$PWD/build"
candidate="$out/pair/candidate"
cd ../eagle-traffic-25
unset BLOOD_THREADS BLOOD_RT_LOCKDEP
export BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32
python3 bench/traffic.py --catalog "$candidate" --against "$out/pair/baseline" --clients 8 --warmup-ms 200 --duration-ms 1150 --rounds 4 > "$out/traffic.json"
python3 bench/traffic.py --catalog "$candidate" --clients 32 --scenarios isolation --per-book-workers 7 --warmup-ms 200 --duration-ms 1150 --rounds 4 > "$out/keys.json"
python3 bench/traffic.py --catalog "$candidate" --clients 9 --scenarios reservation --warmup-ms 200 --duration-ms 1150 --rounds 4 > "$out/reserve.json"
```

Each sample used the default runtime width, 200 ms warmup and 1,150 ms
measurement. The driver reverses variant order on alternate rounds and
checks status and expected body content. Local builds were paused during
traffic. From the repository root, run `python3 bench/raw.py fetch`,
then `python3 bench/results/97b0a86/summarize.py` to validate
the archived counts, rates, percentile ordering and executable hashes
and print the medians and paired differences. Across all 112 runs the
driver checked **4,595,793 timed replies**.
