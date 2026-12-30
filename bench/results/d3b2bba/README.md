# What happens to other requests while a profile is loading?

[The listener](../../../examples/publisher_chat/) sends Presence membership immediately. A worker can look up public profiles and return them later. In six runs with a 2.5-second lookup outstanding, the listener served **1,200 sets** of unrelated WebSocket, long-poll and HTTP requests. Every set finished before the profile result reached the listener. Expensive lookups therefore need no socket owner time while they wait.

## Presence profiles

[Recorded samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d3b2bba/profiles.json) in nanoseconds. The table gives the median of six per-run medians and the median of six per-run p95s, in microseconds. The final column counts listener thread CPU for the three operations together.

| Publisher configuration | WebSocket median / p95 | Long poll median / p95 | Health median / p95 | CPU µs |
| --- | ---: | ---: | ---: | ---: |
| Before profile support | 55 / 217 | 505 / 1,078 | 212 / 568 | 288 |
| Current, disabled | 49 / 171 | 436 / 952 | 180 / 531 | 227 |
| Lookup in progress | 49 / 172 | 457 / 968 | 183 / 498 | 223 |
| Profile returned | 53 / 154 | 519 / 1,085 | 212 / 591 | 265 |

The [driver](../../../tests/cluster/profiles.py) joins a reader, then checks one WebSocket heartbeat, a separate polling client's heartbeat and `GET /health` in sequence. It excludes eight warmup sets and checks 200 sets per configuration per round. The pending case checks that the worker has taken its request and the result has yet to arrive when measurements end. The completed case first checks the event, the public label and the unchanged device references.

These figures measure the time to serve unrelated clients. They exclude the cost of sending the initial profile update. Small differences vary more between runs than between settings. For example, median health latency with the feature disabled ranged from 159 to 353 µs. The separate [browser and lifecycle tests](../../../tests/cluster/profiles.py) cover stale membership, a full inbox, worker shutdown and the fields visible across a peer link.

## Polling a second listener

[Round summaries](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d3b2bba/relay.json) for two listeners on loopback with an authenticated TLS peer link. The driver opens two new HTTP connections per sample. It checks the response to a heartbeat POST and the message returned by the next GET. Each listener pair is fresh for a configuration and round. After 25 warmup pairs the driver measures 750 pairs, including connection setup, Python parsing and both replies. Each row summarizes 4,500 checked pairs. The CPU columns count only time on the corresponding main threads, from Linux `/proc/PID/schedstat`.

| Cluster build | Destination | Median µs | p95 µs | Owner CPU µs | Second listener CPU µs |
| --- | --- | ---: | ---: | ---: | ---: |
| Before routing | Owner | 766 | 1,924 | 203 | 1 |
| First routing implementation | Owner, routing off | 903 | 2,457 | 252 | 2 |
| First routing implementation | Owner, routing on | 796 | 2,094 | 240 | 1 |
| First routing implementation | Second listener | 1,141 | 2,697 | 145 | 322 |
| Updated routing | Owner, routing off | 937 | 2,206 | 265 | 1 |
| Updated routing | Owner, routing on | 741 | 1,720 | 244 | 1 |
| Updated routing | Second listener | 1,089 | 2,314 | 150 | 315 |

When the owner receives the request directly, the other listener does almost no work. Forwarding buys the ability to use a different listener on every HTTP request. It adds a round trip through the owner for **each** request. Median pair latency rose from 741 to 1,089 µs in the updated build. The extra listener CPU is visible even on loopback. Prefer directing polls to the owner when possible.

Earlier comparisons used the first implementation with [one runtime thread](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d3b2bba/initial-one.json) and [two runtime threads](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/d3b2bba/initial-two.json). The respective owner and forwarded medians with routing on were 524 and 799 µs, then 631 and 1,062 µs. The original pre-routing median and the routing-disabled median were 514 and 604 µs on one thread, then 661 and 682 µs on two. The data leave open the size of the disabled cost. No sample measures a long-lived empty GET. The change to skip guards on parked remote readers needs a separate workload.

## Reproduction

Blood 0.0.25, Linux on a shared Xeon Platinum 8573C, four CPUs of quota. The release executables were built in separate checkouts. These revisions reproduce the application and package sources used by the two drivers.

| Executable | Build command | Revision |
| --- | --- | --- |
| `before` | `blood build cluster_chat.main --release -o /tmp/before` | `46912fa` |
| `prior` | `blood build cluster_chat.main --release -o /tmp/prior` | `5b61627` |
| `current` | `blood build cluster_chat.main --release -o /tmp/current` | `7de7ce8` |
| `plain` | `blood build publisher_chat.main --release -o /tmp/plain` | `db644a6` |
| `profiles` | `blood build publisher_chat.main --release -o /tmp/profiles` | `d3b2bba` |

Run the current drivers from the repository root. Choose a CPU available on your machine.

```sh
export BLOOD_RT_LOCKDEP=strict BLOOD_THREADS=1
taskset -c 4 python3 tests/cluster/profiles.py /tmp/profiles \
  --baseline /tmp/plain --samples 200 --rounds 6
taskset -c 4 python3 tests/cluster/relay_bench.py /tmp/current \
  --prior-routed /tmp/prior --baseline /tmp/before --samples 750 --rounds 6
taskset -c 4 python3 tests/cluster/relay_bench.py /tmp/prior \
  --baseline /tmp/before --samples 750 --rounds 6
BLOOD_THREADS=2 python3 tests/cluster/relay_bench.py /tmp/prior \
  --baseline /tmp/before --samples 1000 --rounds 6
```

Both drivers reverse the order on alternate rounds. In the main comparison the harness and listeners shared a single logical CPU. Background compilers were restricted to a different CPU, with browser checks still active. The two-thread cross-check ran without affinity and overlapped some compilation. These are sequential latency measurements on a shared machine. They cannot predict network latency, saturation throughput or a production capacity limit.
