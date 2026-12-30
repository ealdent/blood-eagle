# Excluding the author of a room broadcast

The [room fixture](../../../examples/cluster_chat/bench_sender.blood)
completes the same authorized JSON action on a listener with 16 readers
of `room:books`. It asks for a `recommend` broadcast excluding the sender
and drains the resulting packets. All 15 other readers get a shared room
broadcast. In the second pair, each reader also has an independently
authorized `alerts:books` panel. Those notifications carry their panel's
join reference. Channel exclusion delivers one extra notification to the
panel belonging to the author.

| Readers | Exclusion | Room + panel packets | Median µs | p95 µs | Allocations | Heap bytes | Buffer copies |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Room only | Socket | 15 + 0 | 2.45 | 15.83 | 16 | 1,424 | 14 |
| Room only | Channel | 15 + 0 | 2.38 | 7.40 | 16 | 1,424 | 14 |
| With panels | Socket | 15 + 15 | 6.81 | 23.06 | 31 | 3,464 | 14 |
| With panels | Channel | 15 + 16 | 6.93 | 24.64 | 32 | 3,600 | 14 |

The ordinary case allocates equally under either setting. With panels,
delivering the extra notification costs one allocation and 136 more
allocated bytes per publication. A room packet carries 39 bytes and a
panel packet carries 40. The four checksums in [the raw data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d4b3ac5/sender.json)
are positive multiples of the resulting 585, 585, 1,185 and 1,225 bytes.
They also include warm-up iterations.

## Reproduce

Measured on Linux with Blood 0.0.25, store vintage `e480e909`, at
`d4b3ac565f568a928081dead555c480d64340780` on a shared machine. Run from the repository root.

```sh
BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict taskset -c 1 \
  blood bench examples/cluster_chat -k sender_ --frozen \
    --samples 15 --warmup-ms 80 --min-ms 80 --json > sender.json
```

Times are per publication from batches, including owner-side routing,
serialization and queue draining. Connection setup, network I/O, client
decoding and mesh forwarding are outside the timed operation. With 15
samples, p95 is the slowest batch average. Concurrent work on the host
made those tails noisy. Small differences in the medians do not establish
a speedup. See the [two-owner checks](../../../tests/cluster/intercepts.py)
and [browser clients](../../../tests/chat/cluster_client.mjs) for event
contents, application scope and sender isolation on the wire.
