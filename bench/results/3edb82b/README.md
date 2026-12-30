# Costs of smaller live messages

**Updates to a 40-row log shrank by 77%. A 32-person broadcast used 95% fewer payload bytes with compression, at a 28% increase in median loopback delivery time.** Field tracking, WebSocket compression and JSON counting are independent options.

## Share the field layout

The [browser driver](../../../tests/pulse/phoenix-bench.mjs) used Chromium 156.0.8078.79 and Phoenix LiveView 1.2.0. It populated each log, joined it and toggled one star 100 times after ten warmups. It waited for the changed DOM before the next click. Application payloads exclude transport framing.

| Rows | Initial HTML, both | Join before | Join after | Mean edit before | Mean edit after | After median / p95, ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 8,186 | 8,421 | 7,023 | 1,270.19 | 288.19 | 2.0 / 3.8 |
| 40 | 48,588 | 53,482 | 18,231 | 1,270.19 | 288.19 | 1.6 / 3.2 |

The [earlier build](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3edb82b/before.json) used 9dbee5d in development mode. Only byte counts are compared across builds. [The new renderer](../../../pkg/pulse/phoenix/fields.blood) can share static segments across siblings and emit only changed fields. The cost is retained state. For 40 rows the projection held 41,054 HTML bytes and 846 pairs of 32-bit offsets. The frame also holds those offsets, for 54,590 bytes total before collections and allocator overhead. The script-free application skips this tracking. Initial HTML and separately fetched scripts stayed the same size.

## Reuse a compressed broadcast

The [driver](../../../tests/chat/deflate_fanout.py) joined 1, 8 and 32 subscribers to a room. Each send checked the acknowledgement and each subscriber's message. Across all tests it checked 5,400 broadcasts and 73,800 deliveries. Each message carried 1,760 bytes of repetitive text. The request stayed uncompressed. CPU is main server thread time per broadcast from Linux scheduler accounting. The client clock includes reading and decompressing the last recipient's reply.

| Subscribers | Encoding | Broadcast payload, bytes | CPU, µs | Median, µs | p95, µs |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Off | 1,825 | 23.8 | 42.3 | 217.7 |
| 8 | Off | 14,600 | 40.8 | 132.4 | 382.6 |
| 32 | Off | 58,400 | 116.1 | 436.2 | 931.6 |
| 1 | Per recipient | 94 | 25.8 | 50.2 | 177.6 |
| 8 | Per recipient | 752 | 86.1 | 205.5 | 480.9 |
| 32 | Per recipient | 3,008 | 278.4 | 693.8 | 1,071.6 |
| 1 | Shared | 94 | 29.2 | 50.6 | 173.0 |
| 8 | Shared | 752 | 44.2 | 151.0 | 328.5 |
| 32 | Shared | 3,008 | 124.8 | 559.0 | 1,067.1 |

Only identical shared packets can reuse the encoded frame in one listener turn. This works because each message has independent compression history. Per-user intercepts can change response bytes. The [socket adapter](../../../pkg/channels/socket/README.md) limits the cache. Compression is off by default. Avoid compressing secret data alongside client-controlled bytes.

## Where the codec spends time

The [binary echo probe](../../../tests/chat/deflate_bench.py) checked 10,800 replies. Clients compressed requests before timing in receive-only and bidirectional modes. The small payload was 224 bytes. Repetitive and random noise payloads were both 16 KiB.

| Body | Negotiation | Request / reply payload, bytes | CPU, µs | Median, µs | p95, µs |
| --- | --- | ---: | ---: | ---: | ---: |
| Small | Off | 245 / 243 | 16.2 | 32.4 | 87.0 |
| Repetitive | Off | 16,405 / 16,403 | 29.6 | 53.9 | 139.9 |
| Noise | Off | 16,405 / 16,403 | 27.6 | 52.0 | 149.8 |
| Small | Receive | 32 / 243 | 17.7 | 33.0 | 95.3 |
| Repetitive | Receive | 87 / 16,403 | 24.8 | 45.4 | 119.6 |
| Noise | Receive | 16,413 / 16,403 | 38.5 | 59.2 | 176.9 |
| Small | Both | 32 / 243 | 17.0 | 34.3 | 105.7 |
| Repetitive | Both | 87 / 117 | 36.8 | 56.1 | 133.1 |
| Noise | Both | 16,413 / 16,403 | 64.8 | 80.9 | 181.7 |

For random input the sender discarded a larger encoded reply. The extra CPU cost remained. Workloads dominated by compressed files or very small messages are poor candidates for outbound compression.

## Count JSON before decoding

The [long poll probe](../../../tests/chat/value_bench.py) checked 3,000 operations. Successful heartbeats include a POST and a receive. A 64-value budget stops an oversized message during its POST, so the rejection row measures one request. The count includes the envelope and object keys.

| Values | Budget | CPU, µs | Median, µs | p95, µs |
| ---: | --- | ---: | ---: | ---: |
| 24 | Plain | 41.3 | 185.8 | 353.9 |
| 12,008 | Plain | 332.5 | 487.2 | 896.6 |
| 24 | Count | 37.8 | 172.1 | 362.1 |
| 12,008 | Count | 469.1 | 637.5 | 1,056.0 |
| 12,008 | Reject | 38.6 | 117.8 | 266.5 |

Checking structure costs a second pass over large accepted messages. A count bounds values. Heap size also depends on the representation. Keep a byte cap too. The small differences for 24 values vary with scheduling.

## Repeat

The server was built with [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24) on Linux x86-64, Intel Xeon Platinum 8573C, with a four-CPU quota. [Checksums](sha256.txt) identify the executables. The release binaries were built in separate checkouts of each feature. The equivalent source for compression is 52797f7, the log uses 2495688 and the JSON budget uses 3edb82b.

Run three times with no other builds active. Each echo, broadcast and counting invocation runs the conditions forward and backward, with twelve warmups per condition. Each number is the median of the resulting six measurements. The browser probe produced three measurements per row count. Loopback shares CPUs with each client. One machine cannot predict deployment latency.

```sh
mkdir -p build
blood pkg fetch --frozen
blood build chat.main -o build/chat
blood build phxboard.main -o build/phxboard
npm ci --prefix examples/pulse/phoenix --ignore-scripts
python3 tests/chat/deflate_bench.py build/chat --samples 200
python3 tests/chat/deflate_fanout.py build/chat --samples 100
python3 tests/chat/value_bench.py build/chat --samples 100
CHROMIUM_PATH="$(command -v chromium)" node tests/pulse/phoenix-bench.mjs build/phxboard 100
```

The [archive](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3edb82b) includes every raw release sample in the files prefixed `echo-`, `fanout-`, `values-` and `fields-`. The earlier byte-only comparison uses the same browser driver against the earlier application executable.
