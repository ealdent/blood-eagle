# One TLS listener with heartbeats, streamed downloads and request work

[Follow-up with independent download clients](../fe9040e/) measured 0.855 ms lookup p95 while serving 313 MiB/s. The original shared-client measurement below includes substantial client-side delay.

With a 20 ms application delay already occupying one of two workers, the median p95 for a concurrent book lookup was 0.505 ms with long-poll heartbeats and 0.425 ms with four additionally paused HTTP/1.1 downloads. **An active HTTP/1.1 download was expensive for latency** at 6.548 ms p95 and 317 MiB/s. A continuous HTTP/2 stream on the same socket as the requests reached 0.899 ms p95 at 118 MiB/s.

Source · [Release binaries](sha256.txt) · [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24)

## Listener

The [Node driver](../../../tests/http2/load.mjs) checked 886,208 application requests, 154,934 long-poll heartbeat pairs and 6,995 downloads of 1 MiB each in [90 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/395aaa2/listener.json). Every measured request includes the round trip and client wait. The driver validates the resulting body, every heartbeat reference and the bytes in every finished download. Each trial starts a fresh application, warms it for 200 ms and measures 1,100 ms with one outstanding operation per client. Adapter order rotates across five rounds. Each entry below is a median of five trials, including the per-trial p95s.

Health and lookup throughput use eight inline health clients or two lookup clients respectively. The remaining columns use one delayed client and one lookup client. The heartbeat client continuously issues paired GET and POST requests. Application requests, heartbeats and any HTTP/2 download share one TLS connection. HTTP/1.1 downloads each require a separate TLS connection. The long-poll server and exchange use the same listener throughout.

| Listener and additional clients | Health/s | Lookup/s | Mixed requests/s | Lookup p95 ms | Delayed p95 ms | Heartbeat p95 ms | MiB/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Channels, buffered | 23,498 | 10,230 | 7,169 | 0.263 | 22.646 | — | — |
| Channels, idle exchange | 25,196 | 9,666 | 5,714 | 0.339 | 23.572 | — | — |
| Exchange and heartbeats | 17,933 | 7,285 | 3,885 | 0.505 | 24.402 | 0.478 | — |
| Heartbeats and four paused HTTP/1.1 downloads | 18,929 | 6,569 | 4,847 | 0.425 | 27.463 | 0.378 | — |
| Heartbeats and active HTTP/1.1 | 2,913 | 793 | 466 | 6.548 | 32.534 | 6.118 | 317.4 |
| Heartbeats and active HTTP/2 | 15,891 | 4,780 | 2,379 | 0.899 | 25.862 | 0.757 | 118.5 |

All clients here run in one Node 24.22.3 event loop on the same four-CPU Linux host as the server. Client-side TLS handling, copying, validation and garbage collection can delay other clients. These figures describe the complete workload and cannot isolate server scheduling. Pausing a transfer exercises backpressure. It does not establish that more paused clients increase throughput.

## Optional channel workers

The [wire driver](../../../tests/chat/worker_bench.py) checked 15,750 operations in three independent [first](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/395aaa2/admission-1.json), [second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/395aaa2/admission-2.json) and [third](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/395aaa2/admission-3.json) runs. Each case uses 250 timed operations after 12 warmups. Initial WebSocket and long-poll lookups cover both application-local decisions and the bounded task pool. A separate connection with a pending lookup tests whether established clients can still advance. Reported values are medians of per-case quantiles.

| Operation | Median µs | p95 µs |
| --- | ---: | ---: |
| Local WebSocket connection | 117.62 | 279.47 |
| Worker WebSocket connection | 243.12 | 553.99 |
| Local long-poll connection | 143.68 | 350.37 |
| Worker long-poll connection | 302.27 | 619.81 |
| Heartbeat during pending connection | 41.46 | 106.00 |
| Heartbeat during pending join | 41.08 | 97.12 |
| Direct event | 48.65 | 106.44 |
| Worker event | 136.59 | 333.32 |

Keep cheap decisions local. Moving a lookup into a bounded task costs queueing, task dispatch and a wakeup. It lets unrelated clients advance while the lookup waits. This comparison uses synthetic work, so the latency to an application's identity provider is additional.

## Encrypted peer routing

The [route benchmark](../../../tests/cluster/routes_bench.py) sends 500 measured broadcasts after 32 warmups per case on three local TLS peers. It checks that a viewer receives each event, counts data sent to the unrelated third peer and rejects delivery gaps or overflow. The [12 cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/395aaa2/mesh.json) cover 6,000 measured deliveries. Counts include synchronization and presence traffic. The table gives medians of three trials for each size and policy.

| Body bytes | Topic filtering | Viewer median µs | Viewer p95 µs | Unrelated peer receives |
| ---: | --- | ---: | ---: | ---: |
| 32 | Off | 69.72 | 173.66 | 537 |
| 32 | On | 60.78 | 180.71 | 3 |
| 1,024 | Off | 146.62 | 346.74 | 537 |
| 1,024 | On | 146.03 | 342.23 | 3 |

The topic policy consistently reduced unrelated traffic. The change in viewer p95 was small and went in opposite directions for the two body sizes. These are short loopback trials with trusted peers.

## Reproduce

Use the pinned source revision. All three release binaries use Blood's default optimized build, four runtime threads and the same checked dependencies.

```sh
mkdir -p build
blood pkg fetch --frozen
blood build multiplex.main -o build/chunks
blood build worker_chat.main -o build/connects
blood build cluster_chat.main -o build/mesh
export BLOOD_THREADS=4
for run in 1 2 3; do
  python3 tests/chat/worker_bench.py build/connects --samples 250 --join-samples 250 --connect-samples 250 > "build/admission-$run.json"
done
python3 tests/cluster/routes_bench.py build/mesh --samples 500 --rounds 3 > build/mesh.json
node tests/http2/load.mjs build/chunks 1100 5 200 --combined > build/listener.json
```
