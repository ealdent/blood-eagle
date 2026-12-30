# WebSocket memory after large messages

With 128 open WebSockets, a 60 KiB binary echo per connection left
**256 KiB of additional private dirty memory with reuse**, down from
**16,516 KiB**. Reuse won all 28 large-message pairs across two optimized
runs. The 512-byte control stayed at a median of 132 KiB in both builds.
The [buffer policy](../../../pkg/channels/socket/#idle-websocket-memory)
keeps a limited spare per direction on the listener. Earlier versions
retained each connection's largest buffers.

## What changed for the client

The 128 clients occupy separate rooms. After the memory probe, the first
client repeatedly sends the same size of binary message and checks the
entire response while the others are idle. The driver prepares independently
masked frames ahead of timing. It checked **73,728 timed round trips**
across [12 pairs per size](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/78640ff/release.json) and [16 more](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/78640ff/repeat.json).
Each variant starts a fresh process. Order reverses on alternate pairs.

| Payload and run | CPU µs per echo, before → reuse | Median paired CPU change | Median latency µs, before → reuse | p95 µs, before → reuse |
| --- | ---: | ---: | ---: | ---: |
| 512 bytes, first | 9.82 → 8.73 | −0.29 | 14.30 → 13.80 | 44 → 40 |
| 512 bytes, repeat | 8.35 → 9.01 | +0.39 | 14.09 → 14.04 | 29 → 38 |
| 60 KiB, first | 149.99 → 179.36 | +21.60 | 153.46 → 165.35 | 1,509 → 2,386 |
| 60 KiB, repeat | 152.61 → 147.09 | −8.43 | 150.98 → 148.49 | 1,469 → 541 |

CPU is the Linux listener main thread's scheduled time divided by completed
round trips. Each before and after column shows the median of the per-run
statistics. The paired column subtracts within each pair first. CPU and
latency differences changed sign across runs. The data support retaining
the change for memory use. They do not establish a consistent speedup.
This probe measures post-burst memory with one exchange at a time.
It leaves peak memory under concurrent sends and maximum throughput open.

For the memory probe, warm the connections with heartbeats, exchange one
binary frame per connection, wait 25 ms, then run another heartbeat round.
The reported change compares private dirty bytes after the second round
to the warm baseline. It includes allocator behavior. The [independent
development probe](../../../examples/chat/#websocket-buffer-retention)
also exercised 65,500-byte frames and a longer idle interval.

## Reproduce

Use Linux and Blood 0.0.25. The measurements used an optimized chat build
from each commit, with the workspace reduced to the six packages below.
The driver and server shared logical CPU 4 and one Blood runtime thread.
Choose an available CPU on your host. Other builds were active. Existing
compiler jobs were moved to three other CPUs during the first round and
two during the repeat. Newly started jobs could still contend.

```sh
mkdir -p build
for revision in 1d8a24a 78640ff; do
  dest="$PWD/build/chat-$revision"
  mkdir -p "$dest"
  git archive "$revision" workspace.blood package.lock pkg examples/chat | tar -C "$dest" -xf -
  (
    cd "$dest"
    sed -i '/^    members: \[/,/^    \]/c\    members: ["pkg/pubsub", "pkg/presence", "pkg/channels", "pkg/channels/socket", "pkg/channels/secure", "examples/chat"]' workspace.blood
    sed -i '/sql.sqlite/d' workspace.blood
    blood pkg lock
    BLOOD_THREADS=2 blood build chat.main --frozen -o ./chat --all-errors
  )
done
export BLOOD_THREADS=1
taskset --cpu-list 4 python3 tests/chat/compare_retention.py build/chat-1d8a24a/chat build/chat-78640ff/chat --clients 128 --pairs 12 --samples 512 > build/release.json
taskset --cpu-list 4 python3 tests/chat/compare_retention.py build/chat-1d8a24a/chat build/chat-78640ff/chat --clients 128 --pairs 16 --samples 768 > build/repeat.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 tests/chat/compare_retention.py --check bench/results/78640ff/release.json
python3 tests/chat/compare_retention.py --check bench/results/78640ff/repeat.json
```

The check recomputes the summaries from saved per-process measurements.
Both reports identify each executable by SHA-256.
