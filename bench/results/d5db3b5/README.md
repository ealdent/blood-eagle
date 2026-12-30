# Health checks during concurrent HTTP/2 uploads

With 32 uploads on one connection, keeping each unfinished request in its
map slot reduced median listener CPU per write by about 8% on both TLS
listeners in the unthrottled test. Each used less CPU in seven of eight
matched rounds. **The throughput results disagree.** Writes per second
rose 7.6% on the negotiated listener and fell 3.7% with channels.

The previous loop removed and reinserted the stream for every block.
Removing a slot away from the end also moved another stream.
The change
keeps the slot until dispatch, refusal or reset. The
[input tests](../../../pkg/endpoint/http2/input_tests.blood) check the
per-stream limits, shared byte allowance and deadline independently.

## Concurrent uploads

[The unthrottled run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d5db3b5/interleaved.json) compares `4826341` to `d5db3b5`.
Every pair shows the parent first. Health latency is in milliseconds.
CPU is microseconds of main listener time per application write, including
its share of the health checks. The last column counts rounds with lower
CPU on the changed listener.

| Listener | Uploads | Health p50 | Health p95 | CPU per write | Writes/s | Lower CPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cleartext | 1 | 0.147 → 0.138 | 0.804 → 0.702 | 37.03 → 31.69 | 3,026 → 3,374 | 6/8 |
| Cleartext | 32 | 0.113 → 0.115 | 0.983 → 1.040 | 2.18 → 2.16 | 69,832 → 67,819 | 5/8 |
| Negotiated TLS | 1 | 0.107 → 0.104 | 0.446 → 0.371 | 37.87 → 37.65 | 4,469 → 4,771 | 6/8 |
| Negotiated TLS | 32 | 0.136 → 0.139 | 0.749 → 0.717 | 2.42 → 2.22 | 65,251 → 70,198 | 7/8 |
| TLS with channels | 1 | 0.101 → 0.102 | 0.449 → 0.498 | 39.02 → 41.67 | 4,596 → 4,441 | 2/8 |
| TLS with channels | 32 | 0.134 → 0.132 | 0.507 → 0.471 | 2.72 → 2.49 | 84,254 → 81,156 | 7/8 |

The [client](../../../tests/http2/interleave.mjs) opens one or 32 POST
requests, each declaring 64 KiB. For each of 64 steps it writes 1 KiB to
every stream and waits for the write callbacks. It then times a checked
`/health` response on the same connection. A callback can precede delivery.
HTTP/2 can combine or split writes. The rate includes client work and 64
serial waits. Comparing one and 32 streams directly changes the share
of health work per write.

Each echo identifies the stream and the position of each block. The client
ends and checks one echo at a time **after** the timed interval, keeping
simultaneous submissions to the demo's two workers out of the test.
Each configuration has a discarded warmup and six measured batches per
round. Across both releases the run checked 36,864 health replies,
9,504 binary echoes and 608,256 writes (594 MiB).

[A first run during other builds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d5db3b5/shared.json) used the same binaries and
counts. Its CPU group hit its quota in 37 of 254 periods. With 32 uploads,
the negotiated listener went from 2.08 to 2.18 µs per write and the shared
listener from 2.56 to 2.33. The repeat hit its quota in zero of 253
periods. Host load can outweigh small changes in the receiver.

## One request at a time

The [serial workload](../../../tests/http2/body_cost.mjs) covers two
independent changes, each compared with its own parent. The earlier
[contiguous DATA change](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d5db3b5/contiguous.json) also batches flow-control
updates. The [in-place change](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d5db3b5/in-place.json) retains that behavior.
These are full 128 KiB echo round trips over an established TLS connection.
Each round checked 24 full responses per listener per build. CPU is in
microseconds per request and excludes the application worker.

| Parent → change | Listener | p50 ms | p95 ms | CPU per request | Lower CPU |
| --- | --- | ---: | ---: | ---: | ---: |
| 5a7cd63 → 2f5ee70 | Negotiated | 0.923 → 0.872 | 1.218 → 1.481 | 361.8 → 348.1 | 3/6 |
| 5a7cd63 → 2f5ee70 | Channels | 0.853 → 0.913 | 1.177 → 1.520 | 368.6 → 379.2 | 4/6 |
| 4826341 → d5db3b5 | Negotiated | 0.845 → 0.812 | 1.257 → 1.181 | 338.7 → 335.7 | 2/6 |
| 4826341 → d5db3b5 | Channels | 0.871 → 0.906 | 1.437 → 1.284 | 336.4 → 369.0 | 2/6 |

The first change had higher p95 on both listeners. The second had lower
p95 and higher median CPU with channels. All 38,016 responses across the
two comparisons passed, including health, 1 KiB echoes and over-limit
requests. Both versions refused every declared 131,073-byte upload before
Continue, with zero body bytes sent on HTTP/1.1 and HTTP/2. Fresh HTTP/1.1
connections include handshake time. See the [original measurement](../2159130/)
for the change in admission behavior.

## Reproduce

The tables use medians of per-round statistics with alternating binary
order. CPU comes from Linux `/proc/<pid>/schedstat`. A round uses Node
24.22.3 on CPU 3 and a Blood 0.0.25 release listener with two runtime
threads pinned to CPU 4. The saved files include both executable hashes,
all measured rounds and CPU group counters. Select two available CPUs on
your machine. Run from the repository root.

```sh
# Check the archived samples
python3 bench/raw.py fetch
python3 bench/results/d5db3b5/verify.py

# Collect new measurements
taskset -c 3,4 python3 bench/body_commits.py \
  "$(git rev-parse d5db3b5)" "$(git rev-parse 2f5ee70)" > serial.jsonl
BLOOD_THREADS=2 taskset -c 3 python3 bench/interleave.py BEFORE AFTER \
  --listener-cpu 4 --rounds 8 --batches 6 > concurrent.json
```

For `BEFORE` and `AFTER`, build `multiplex.main` with
`blood build multiplex.main --release --frozen -o OUTPUT` in separate
checkouts of `4826341` and `d5db3b5` after `blood pkg fetch`.
