# Sharing one connection

HTTP/2 let every fast lookup finish before the delayed one. Grouping WebSocket writes reduced system calls across bursts. The smaller long-poll codec did **not** consistently improve HTTP latency on this host.

[Measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/265d1c3/network.json) include the individual round summaries and executable hashes. These are Python 3.12 and Node 24.22 loopback tests on shared Linux x86-64 with a four-CPU quota. Local compilers were paused. Servers were optimized builds with Blood 0.0.23 from focused workspaces during integration of [multiplexing](../../../pkg/endpoint/http2/), [channel workers](../../../pkg/channels/workers/) and [poll handling](../../../pkg/channels/socket/). The directory names the integrated source checkpoint. Builds from those workspaces need not match a clean checkout byte for byte.

Each row below takes the median of per-run statistics across three rounds. Clients awaited and validated replies. There is no simulated WAN, proxy or browser in these timings. Use the included drivers to measure on the intended host.

## HTTP/2

Each of 300 pairs per transport shared one connection and two workers. The client opened a 20 ms delay stream first, then a JSON lookup. The fast stream won all 600 races.

| Transport | Fast p50 ms | Fast p95 ms | Delayed p50 ms | Delayed p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Cleartext | 0.990 | 2.733 | 21.068 | 22.840 |
| TLS | 1.096 | 3.631 | 21.271 | 23.415 |

## WebSocket bursts

One client sent a burst and awaited an acknowledgement and a broadcast per message. Each cell covers 1,800 bursts with the order of write limits reversed within a round.

| Incoming messages | Send singly p50 µs | Group up to 8 frames p50 µs | Singly p95 µs | Grouped p95 µs |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 86 | 77 | 618 | 669 |
| 4 | 116 | 104 | 1,148 | 682 |
| 16 | 269 | 207 | 1,733 | 1,482 |

A separate system call trace of 32 four-message bursts counted **260 vs 35** calls to `sendto`, including startup and join. The adapter groups ready output without waiting for more. For one message, tail latency rose slightly.

## Channel workers

Direct handling cost 107 µs at the median and 1,100 µs at p95. Handing the same short operation to a bounded worker cost 421 µs and 2,250 µs. The benefit is isolation when the operation can block. While one worker was busy, heartbeats on the original socket took 127 µs at the median and 1,248 µs at p95. An independent membership on another socket still completed lookups at 442 µs and 2,233 µs. Each idle case includes 1,500 replies and each busy case includes 750.

## Long polling

Each observation includes a POST and GET on a persistent connection. The comparison uses the chat executable before the poll changes at c966a28 and the version with the single-buffer codec at d93d440. The order reversed in round two. Each case includes 900 measured exchanges.

| Incoming messages | Earlier p50 µs | New p50 µs | Earlier p95 µs | New p95 µs |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 356 | 481 | 2,386 | 2,514 |
| 16 | 474 | 468 | 2,554 | 3,096 |
| 48 | 661 | 713 | 2,300 | 2,624 |

The [codec benchmark](../../../bench/layers/socket.blood) isolates work on 16 heartbeats. The change reduced allocations from 253 to 100 and heap bytes from 49,120 to 25,120. The end-to-end 16-message p50 for the new code ranged from 418 to 1,013 µs. Treat reduced allocations and consistent validation as reasons to use the codec. This run gives no evidence of an end-to-end polling speedup.

## Repeat one round

Run from the repository root. For a historical comparison, build the previous version of chat separately and repeat the final command.

```sh
mkdir -p build
blood build multiplex.main -o build/multiplex
blood build worker_chat.main -o build/worker-chat
blood build chat.main -o build/chat
node tests/http2/bench.mjs build/multiplex 100
python3 tests/chat/worker_bench.py build/worker-chat --samples 250
python3 tests/chat/batch_bench.py build/chat --samples 300
python3 tests/chat/batch_bench.py build/chat --samples 32 --count-writes
python3 tests/chat/poll_bench.py build/chat --samples 300
```
