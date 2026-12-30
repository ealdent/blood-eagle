# Rejecting oversized bodies before Continue

[Raw measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/2159130/admission.json) from two builds of the
[multiplex example](../../../examples/multiplex/). A client declared
131,073 bytes for a route that accepts 131,072. It sent the body only
after receiving `100 Continue`. The old server requested all 75,498,048
body bytes across 576 attempts, then returned 413. The new server
returned 413 from the headers in all 576 attempts. It requested **zero
body bytes**. The counts exclude headers, TLS overhead and warmup.

Both builds used Blood 0.0.25 in release mode. The test checks an
HTTP/1.1 and HTTP/2 listener (`--negotiate`) and the same protocols
sharing a port with WebSocket and long polling (`--channels`). It uses
a fresh HTTP/1.1 connection per refusal because the listener closes
after rejecting unread input. HTTP/2 reuses one connection per run.
Compare each row across builds. Connection setup differs across protocols.

| Listener | Protocol | Median ms before → after | p95 ms before → after | Listener CPU µs before → after |
| --- | --- | ---: | ---: | ---: |
| Negotiated | HTTP/1.1 | 7.385 → 6.204 | 11.658 → 10.276 | 2,174 → 1,317 |
| Negotiated | HTTP/2 | 2.406 → 1.066 | 5.893 → 3.706 | 1,225 → 433 |
| With channels | HTTP/1.1 | 6.990 → 5.606 | 12.255 → 8.410 | 2,266 → 1,513 |
| With channels | HTTP/2 | 3.002 → 0.514 | 7.526 → 2.361 | 1,118 → 371 |

Median refusal time and listener CPU fell in 23 of the 24 paired
comparisons each. Clients that send a body immediately can have bytes
in flight before they see a rejection.

## What happens to accepted requests?

These requests used the same HTTP/2 connections. The client checked
the health text and each echoed byte. Both adapters accepted **every**
128 KiB body at the route limit.

| Listener | Request | Median ms before → after | p95 ms before → after | Listener CPU µs before → after |
| --- | --- | ---: | ---: | ---: |
| Negotiated | Health | 0.847 → 0.888 | 3.902 → 3.924 | 483 → 489 |
| Negotiated | Echo 1 KiB | 0.583 → 0.522 | 3.305 → 3.384 | 416 → 412 |
| Negotiated | Echo 128 KiB | 4.632 → 3.677 | 9.908 → 6.569 | 2,111 → 2,185 |
| With channels | Health | 0.479 → 0.467 | 3.199 → 3.298 | 452 → 413 |
| With channels | Echo 1 KiB | 0.586 → 0.636 | 3.228 → 3.136 | 432 → 471 |
| With channels | Echo 128 KiB | 5.828 → 5.605 | 10.784 → 8.009 | 2,085 → 2,390 |

The new HTTP/2 listener checks the route and deadline on an open stream.
The full-sized echoes used more listener CPU in 7 of 12 pairs. Profile
this path before drawing a conclusion about the size of the cost.
Small accepted requests varied in both directions. Loopback timings on
this shared machine include scheduling noise and 15 throttled CPU
periods out of 434. The transferred byte counts are deterministic.

## Repeat the comparison

The baseline is `295fe473`. The second tree applies just the four HTTP
changes ending at `21591305` onto that baseline, keeping unrelated
framework code identical. Run these commands from a checkout containing
the [driver](../../body_limits.py) and [independent client](../../../tests/http2/body_cost.mjs).

```sh
set -eu
trees="$(mktemp -d)"
git worktree add --detach "$trees/before" 295fe473
git worktree add --detach "$trees/after" 295fe473
git diff a288cf71 21591305 | git -C "$trees/after" apply
for variant in before after; do
  (cd "$trees/$variant"
   blood pkg fetch
   blood build multiplex.main --release --frozen -o multiplex)
done
BLOOD_THREADS=2 taskset -c 3 python3 bench/body_limits.py \
  "$trees/before/multiplex" "$trees/after/multiplex" \
  --listener-cpu 4 --rounds 6 --samples 24 > admission.json
```

Use available core IDs or omit both affinity settings. The recorded run
used Linux, Node 24.22.3 and OpenSSL for temporary test certificates.
Other compilation jobs used CPUs 0 and 1. The driver alternates build
order in six rounds with five warmup requests per case. Each measured
run per listener checks 24 rejections per protocol, 24 full bodies,
240 small bodies and 480 health requests, for **19,008 replies** across
both builds. Tables show medians across runs of each within-run statistic.
Listener CPU uses the main thread's Linux scheduler runtime divided by
the number of requests. Worker and client CPU are excluded.
