# HTTP/2 uploads across flow-control windows

Thirty-two uploads without declared lengths previously needed a second
allocation for each complete 64 KiB entity. Reserving space for the final
length while the body grows reduced cumulative allocation from 6,476,244
to 4,384,542 bytes per batch. The cleartext listener still used more CPU
than the original receiver in the mixed workload below.

## Compare one change at a time

- `ec2c20a8` is the original adapter. Its open streams already update in place.
- `5e99b0c5` reuses the request head, consumes final DATA directly and
  keeps an offset across decoder turns. See the [five-build comparison](../5e99b0c/).
- `6175aac2` also reserves 40 bytes for a missing Content-Length line
  and the header terminator. Without this allowance, receiving an exact
  power of two in regular chunks can fill the last block before the
  receiver adds that line. No memory is reserved based on a declaration alone.

The [new fixture](../../receiver/paced.blood.in) uses a real Blood client
and server codec to prepare a complete conversation for each case. The
client writes one block on every open stream before receiving credit for
the next turn. The server checks the body length, route and two markers
per block. The client verifies one 204 on each stream. Both sides must
retire their streams. Timed iterations create a server peer, replay the
same input, count output bytes and check that no stream, pending worker
or buffered body remains. They exclude client scheduling and socket I/O.

## Receiver cost

Each row covers a batch of 64 KiB per stream. Times are medians of 12
process medians in microseconds. The first build rotates and the order
reverses every three rounds. Each process measures seven samples with
a target of 10 ms per sample. Unless noted, the input uses 1 KiB blocks
with declared lengths and ends in an empty DATA frame.

| Input | Original | Reused head | Added space | Faster than original | Final allocated bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 stream | 15.43 | 15.84 | 15.96 | 3/12 | 141,182 |
| 8 streams | 126.05 | 105.34 | 106.70 | 12/12 | 1,097,896 |
| 32 streams | 727.93 | 615.21 | 620.91 | 12/12 | 4,391,358 |
| 32, no length | 725.92 | 691.17 | 684.94 | 9/12 | 4,384,542 |
| 32, last seven bytes of each batch split | 785.42 | 638.26 | 676.69 | 12/12 | 4,459,310 |
| 32, last full block ends the stream | 749.01 | 599.87 | 606.49 | 11/12 | 4,391,358 |
| 32, 256 B blocks | 1,118.57 | 1,149.33 | 1,142.44 | 4/12 | 5,300,934 |
| 8, 4 KiB blocks | 102.81 | 86.10 | 90.23 | 11/12 | 1,104,584 |

The final change accounts for the reduction on unknown lengths. Its
time beat the middle build in only five of twelve such rounds. There is
no comparable allocation change for known lengths. These counters sum
heap bytes allocated within an iteration. They do not measure peak memory
or the time spent in ordinary byte copies.

We also repeated the [original burst cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6175aac/bursts.json) for six rounds.
A 48 KiB request without a declaration cost 220,068 → 153,925 → 154,005
bytes. The two buffer growths added 80 bytes where there was already
enough spare capacity. The 32-stream burst went from 736 to 640 allocations
and 166.28 to 135.32 µs. A 48 KiB request with trailers went from 8.97 to
9.52 µs even as heap bytes fell from 221,227 to 155,183.

## Real connections

The [interleaved workload](../../../tests/http2/interleave.mjs) holds all
bodies open on one connection, writes 1 KiB per stream, then waits for an
unrelated health response before sending more data. The client completes
and checks each echo after timing stops. This excludes final dispatch and
the echo worker. It includes scheduling, flow control and health work.
The two ordinary example binaries alternated order over twelve pairs,
nine batches per cell in each run. They completed 82,944 checks, 21,384
byte-exact echoes and 1,368,576 writes (1,401,421,824 bytes).

| Listener | Streams | Health p50 ms | Health p95 ms | Listener µs/write | Writes/s | Lower CPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cleartext | 1 | .155 → .165 | 1.003 → 1.070 | 35.83 → 41.18 | 2,668 → 2,440 | 3/12 |
| Cleartext | 32 | .116 → .130 | .834 → 1.073 | 2.28 → 2.49 | 67,464 → 59,951 | 4/12 |
| Negotiated TLS | 1 | .117 → .117 | .506 → .570 | 39.55 → 42.48 | 3,780 → 3,626 | 5/12 |
| Negotiated TLS | 32 | .195 → .169 | .691 → .651 | 2.84 → 2.81 | 56,379 → 66,644 | 7/12 |
| Channels TLS | 1 | .112 → .111 | .527 → .527 | 42.40 → 42.75 | 4,053 → 4,045 | 6/12 |
| Channels TLS | 32 | .141 → .153 | .542 → .618 | 2.80 → 2.83 | 75,140 → 74,992 | 5/12 |

These [listener measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6175aac/shared.json) compare the original and
final builds. The earlier study also found greater cleartext CPU cost.
The two TLS modes disagree on direction. The measured uploads all declare
a length, so this comparison cannot establish the effect of the extra
space reserved for unknown lengths.

The [individual request workload](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6175aac/bodies.json) completed 38,016 replies
over eight pairs, with no entity bytes sent on refused requests. Median
full upload time on Channels TLS fell from 1.141 to 1.078 ms, while on
negotiated TLS it rose from 1.183 to 1.380 ms. CPU varied even for the
unchanged HTTP/1.1 refusals. None of the four recorded comparisons saw
CPU quota throttling.

## Reproduce

Use a full checkout, Blood 0.0.25 and Node 24.22.3. We used Linux x86-64,
two Blood runtime threads, CPU 4 for the receiver or listener and CPU 1
for the Node client. Choose available CPUs on your machine. The
[receiver runner](../../receiver.py) builds temporary copies at the named
revisions. For the real listeners, build `multiplex.main` separately at
`ec2c20a8` and `6175aac2` with `blood pkg fetch` and
`blood build multiplex.main --release --frozen -o OUTPUT`. Set `BEFORE`
and `AFTER` to those executables.

```sh
# Check the archived samples
python3 bench/raw.py fetch
python3 bench/results/6175aac/verify.py

# Collect new measurements
export BLOOD_THREADS=2
taskset -c 4 python3 bench/receiver.py --paced ec2c20a8 5e99b0c5 6175aac2 \
  --rounds 12 --samples 7 --min-ms 10 > paced.json
taskset -c 4 python3 bench/receiver.py ec2c20a8 5e99b0c5 6175aac2 \
  --rounds 6 --samples 7 --min-ms 10 > bursts.json
taskset -c 1 python3 bench/body_limits.py "$BEFORE" "$AFTER" \
  --both-early --samples 36 --rounds 8 --listener-cpu 4 > bodies.json
taskset -c 1 python3 bench/interleave.py "$BEFORE" "$AFTER" \
  --rounds 12 --batches 9 --listener-cpu 4 > shared.json
```

The [verification script](verify.py) reads the four saved reports,
including the [paced cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6175aac/paced.json), and recomputes the summaries.
The listener reports include the source commit IDs alongside the measured
binary hashes and thread count.
