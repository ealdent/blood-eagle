# HTTP/2 listener CPU during interleaved uploads

The [previous run](../6175aac/) found a cleartext CPU penalty during
concurrent uploads despite better memory use for bodies of unknown length.
The [isolated repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/e820a23/controlled.json) measured 2.161 → 1.888 µs of listener
time per 1 KiB write at 32 streams. The cleartext listener did less work
in eight of ten paired rounds. The median rate changed by less than 1%.
Median sibling health latency went from 0.107 to 0.111 ms.

The improvement is specific to concurrent uploads. In the same run a
single upload over negotiated TLS went from 4,174 to 3,831 writes/s.
The [overlapping run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/e820a23/balanced.json) showed a slowdown on that path too.
No one-stream case shows consistent progress across both runs.

## Changes under test

Each column adds to the previous one. All five are release builds of the
same multiplexing demo with the same package lock.

| Column | Revision | Change |
| --- | --- | --- |
| Initial | `ec2c20a8` | Receiver before the previous two memory changes |
| Current | `6175aac2` | Bounded growth and room for deferred Content-Length |
| Append | `fb9c4032` | Move buffer growth to a cold helper |
| Deadlines | `1d025d50` | Skip scans of buffered uploads until expiry or drain and ignore an empty input timer |
| Reads | `e820a239` | Allow one larger cleartext receive after a full read with admitted bodies |

The append change alone did little for this workload. At 32 concurrent
uploads both TLS paths spent less CPU on the deadlines build in both runs.
On cleartext the larger read was the more consistent win compared with
the deadlines build. The TLS transport uses its ordinary read method
in all five builds. A change between the last two TLS columns can reflect
dispatch overhead, code placement and noise. It cannot show the benefit
of reading a larger TLS record.

## Isolated repeat

Each CPU value is the median of ten runs in µs per write. The final column
counts rounds where Reads used less CPU than Current for the same workload.

| Listener | Streams | Initial | Current | Append | Deadlines | Reads | Lower CPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cleartext | 1 | 34.212 | 34.276 | 33.849 | 34.121 | 34.491 | 7/10 |
| Negotiated TLS | 1 | 43.051 | 37.493 | 37.419 | 38.370 | 39.399 | 3/10 |
| Channels TLS | 1 | 39.142 | 38.687 | 38.899 | 38.326 | 36.828 | 6/10 |
| Cleartext | 32 | 2.062 | 2.161 | 2.273 | 2.401 | 1.888 | 8/10 |
| Negotiated TLS | 32 | 2.519 | 2.614 | 2.646 | 2.276 | 2.297 | 9/10 |
| Channels TLS | 32 | 2.913 | 2.695 | 2.702 | 2.433 | 2.299 | 9/10 |

The following pairs compare Current → Reads. The rates include waiting
for a sibling request between groups of writes. Health percentiles are
medians of per-run percentiles.

| Listener | Streams | Writes/s | Health p50 ms | Health p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Cleartext | 1 | 2715 → 2946 | 0.136 → 0.132 | 0.919 → 0.883 |
| Negotiated TLS | 1 | 4174 → 3831 | 0.117 → 0.123 | 0.463 → 0.534 |
| Channels TLS | 1 | 4580 → 4703 | 0.101 → 0.097 | 0.413 → 0.394 |
| Cleartext | 32 | 81512 → 82066 | 0.107 → 0.111 | 0.523 → 0.531 |
| Negotiated TLS | 32 | 72935 → 75713 | 0.146 → 0.141 | 0.586 → 0.592 |
| Channels TLS | 32 | 60356 → 71207 | 0.172 → 0.176 | 0.566 → 0.545 |

## Overlapping run

The first series overlapped an independent long-poll benchmark on
different CPUs. Across the 50 measured intervals, the cgroup recorded
1,721 µs of throttling in one of 2,511 periods, in round two of Initial.
The repeat recorded no throttling in 1,433 periods. No samples were
removed. Absolute times varied enough to warrant reporting the runs
separately. In particular, Channels throughput at 32 streams moved in
opposite directions.

| Listener | Streams | Initial | Current | Append | Deadlines | Reads | Lower CPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Cleartext | 1 | 55.723 | 47.622 | 54.731 | 52.754 | 54.822 | 6/10 |
| Negotiated TLS | 1 | 62.747 | 62.617 | 61.376 | 55.105 | 58.515 | 6/10 |
| Channels TLS | 1 | 49.123 | 65.603 | 58.241 | 56.438 | 59.191 | 8/10 |
| Cleartext | 32 | 2.983 | 3.080 | 3.572 | 2.956 | 2.710 | 9/10 |
| Negotiated TLS | 32 | 3.401 | 3.646 | 3.598 | 3.155 | 3.127 | 9/10 |
| Channels TLS | 32 | 3.453 | 3.579 | 4.029 | 3.443 | 3.349 | 7/10 |

| Listener | Streams | Writes/s | Health p50 ms | Health p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Cleartext | 1 | 1773 → 1610 | 0.218 → 0.223 | 1.795 → 1.858 |
| Negotiated TLS | 1 | 1845 → 1749 | 0.205 → 0.230 | 1.555 → 1.576 |
| Channels TLS | 1 | 2127 → 2268 | 0.182 → 0.164 | 1.411 → 1.157 |
| Cleartext | 32 | 45880 → 47928 | 0.200 → 0.188 | 1.767 → 1.699 |
| Negotiated TLS | 32 | 40140 → 43304 | 0.252 → 0.230 | 1.582 → 1.635 |
| Channels TLS | 32 | 37790 → 36406 | 0.285 → 0.262 | 1.633 → 1.717 |

## Workload and replication

The [driver](../../interleave_series.py) balances the order of five builds
over ten rounds. Each build occupies each position twice and each ordered
pair occurs twice at adjacent positions within rounds. Every run has
three adapters at two widths. The [original client](interleave.mjs.txt)
warms each case once and measures 12 batches. It opens the uploads with a
declared size of 64 KiB, awaits an initial health check, then sends
64 groups of 1 KiB per stream. After each group it waits for a successful
health reply before continuing.

CPU comes from the Linux listener thread's `/proc/PID/schedstat`.
The measurement ends before the client sends END_STREAM and reads each
echo. The client checks all bytes, completing uploads one at a time so the
two demo workers can respond. Together the recorded series cover 460,800
timed health checks, 7,603,200 writes and 118,800 complete echoes. They
measure receive scheduling on loopback. They do not measure total CPU of
the server process, peak upload throughput or performance over a WAN.

Use Blood 0.0.25 and Node 24.22.3 on Linux x86-64. Choose available cores
for the client and listener. The following builds archived revisions via
[body_commits.build](../../body_commits.py) and runs one series. Reuse
the same five binaries to repeat it. The [current client](../../../tests/http2/interleave.mjs)
has since added pending-byte controls. The [verifier](verify.py) checks the
archived client's digest before recomputing both saved summaries.

```sh
# Check the archived samples
python3 bench/raw.py fetch
python3 bench/results/e820a23/verify.py

# Collect new measurements
export BLOOD_THREADS=2
unset BLOOD_RT_LOCKDEP
mkdir -p build/reads
python3 - <<'PY'
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
import sys
sys.path.insert(0, "bench")
from body_commits import build, git
for rev in ("ec2c20a8", "6175aac2", "fb9c4032", "1d025d50", "e820a239"):
    with TemporaryDirectory() as tmp:
        result = build(Path(tmp), git("rev-parse", rev))
        copy2(result, Path("build/reads") / rev)
PY
taskset -c 3 python3 bench/interleave_series.py \
  "$(git rev-parse ec2c20a8)=build/reads/ec2c20a8" \
  "$(git rev-parse 6175aac2)=build/reads/6175aac2" \
  "$(git rev-parse fb9c4032)=build/reads/fb9c4032" \
  "$(git rev-parse 1d025d50)=build/reads/1d025d50" \
  "$(git rev-parse e820a239)=build/reads/e820a239" \
  --cycles 1 --batches 12 --listener-cpu 4 > build/reads/series.json
```

The reports add the compiler version and package lock hashes, and store
the build order explicitly. The command records the client and binary
hashes automatically. Compiler store paths may affect binary hashes.

After these runs the listener began [releasing empty burst buffers](../../../pkg/endpoint/http2/io.blood)
above 16 KiB when the last upload finishes. That change happens after
END_STREAM and was absent from every build in these tables.
