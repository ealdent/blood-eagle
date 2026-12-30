# WebSocket control callbacks and idle probes

The [socket options](../../../pkg/channels/socket/README.md#websocket-controls-and-idle-probes)
allow an application to observe control frames and detect a silent peer.
Both are off by default. A connection tracks at most one server Ping and
one deadline. An ordinary Phoenix heartbeat cannot acknowledge that Ping.

## Active connection

The [driver](../../../tests/chat/controls_bench.py) opened 256 connections,
verified a heartbeat on each, then used one for 1,000 client Pings and
1,000 Phoenix heartbeats. Each operation had 12 warmups. Four passes
alternated the order of the four configurations, for 32,000 measured
round trips. These are medians across passes on Linux with Blood 0.0.25,
two runtime threads and a shared host.

| Server | Private dirty KiB | Resident KiB | Ping µs | Heartbeat µs | Main thread µs per Ping | Main thread µs per heartbeat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Before | 1,384 | 1,388 | 13.85 | 22.85 | 9.23 | 14.67 |
| New default | 1,384 | 1,420 | 13.60 | 22.07 | 8.00 | 9.38 |
| Callbacks | 1,386 | 1,440 | 14.65 | 18.64 | 8.45 | 8.99 |
| Callbacks and a 45 s idle timer | 1,386 | 1,454 | 14.16 | 21.94 | 7.37 | 8.52 |

Memory measures growth from readiness to the warmed group across the
whole process. The two KiB difference is close to the resolution of
the measurement. No timer expired in the active runs. Server CPU is
the main thread's scheduler time only. Round trips include the client.
The [individual passes](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/204ad36/controls.json) vary considerably. For example,
the new default's heartbeat p95 ranged from 39 to 153 µs. These runs
suggest similar typical costs, with insufficient evidence of a speedup
or a stable tail difference.

## Idle connections

A separate run used a 200 ms idle interval and a five-second response
deadline on 64 connections. The client returned the matching payload for
all 320 probes over five rounds and verified a final Phoenix heartbeat
on every connection. The observed median interval was 200.60 ms and the
95th percentile was 202.81 ms. The server main thread used 11.63 ms
including the final heartbeats. The client visits sockets in order, so
these intervals include delivery and client scheduling.

## Reproduce the matched sources

Both binaries started at `c1b84ea` with the serializer changes. Applying
only the control changes to the second tree excludes the independent
Presence work that landed during the experiment. Run from a full Git
checkout. Keep the driver and client at the newer revision.

```sh
tmp=$(mktemp -d)
git archive c1b84ea | tar -xf - -C "$tmp"
git diff 6afc594 ecad353 -- '*.blood' | git -C "$tmp" apply
(cd "$tmp" && blood pkg lock && blood build examples/chat --release --frozen -o before)
git diff 28b4fec 204ad36 -- '*.blood' | git -C "$tmp" apply
(cd "$tmp" && blood build examples/chat --release --frozen -o after)
BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict python3 tests/chat/controls_bench.py \
  "$tmp/before" "$tmp/after" --clients 256 --samples 1000 --pairs 4 \
  --rounds 5 --interval-ms 200 > "$tmp/controls.json"
```

The recorded processes shared an affinity mask of three logical CPUs.
The report includes the two binary hashes and each process's opening
and final memory samples.
