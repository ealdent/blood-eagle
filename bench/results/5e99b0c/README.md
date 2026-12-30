# Buffering HTTP/2 requests across decoder turns

A 48 KiB upload split into three DATA frames used 154,000 cumulative
heap bytes, down from 220,108. For 32 interleaved uploads the receiver
took 125 µs per batch, down from 157 µs. **The improvement stops short
of a consistent win on real connections.** On cleartext, 32 concurrent
uploads used more listener CPU in seven of eight pairs. Both TLS
listeners had mixed results.

## What changed

We compared five revisions with one dependency lock and Blood 0.0.25 on
Linux x86-64. The first revision already includes the [earlier change
to per-stream storage](../d5db3b5/).

1. `ec2c20a8` gathered DATA, copied it into a new request and parsed it.
2. `be9908bf` passed the last DATA frame directly to the parser.
3. `4685e523` reused the checked request head and grew the buffer as bytes
   arrived. A declaration alone reserves no storage. If the length is
   unknown the receiver writes it at the end.
4. `87d16554` kept a read position across turns. A connection still yields
   after 32 decoder events. Resuming it can skip already consumed bytes.
5. `5e99b0c5` kept room for a small trailer when a growing buffer reached
   the declared entity size. It can insert an unknown length in place if
   space permits. Before this adjustment a single trailer increased the
   48 KiB case from 221,227 to 253,567 heap bytes. It now takes 155,183.

The [driver](../../receiver/driver.blood.in) creates each request batch
with Blood's HTTP/2 client before timing. The timed operation copies the
incoming flight into a new peer, decodes, routes, checks selected body
bytes, replies inline and prepares the wire response. Before timing, the
client checks a 204 for every stream and the peer must release all buffered
inputs. The loop checks the response byte count. There is no socket, TLS
or application worker in this part.

## Receiver measurements

Each cell is the median of ten process medians in µs. Each process took
seven samples per fixture with a 10 ms target per sample. All five
revisions ran once per round on CPU 4. The first build rotated and the
order reversed for the second five rounds. The last column counts rounds
where the final revision took less time than the first. Heap bytes are
cumulative allocation per batch, including the receive copy. They do not
measure peak or retained memory.

| Input | Start | Last DATA | Reuse head | Resume | Final | Heap bytes, first → final | Faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 KiB | 2.92 | 2.75 | 2.66 | 2.73 | 2.68 | 10,536 → 8,992 | 8/10 |
| 16 KiB | 4.41 | 3.72 | 3.75 | 3.73 | 3.72 | 55,970 → 38,878 | 10/10 |
| 48 KiB | 8.27 | 7.28 | 7.87 | 7.97 | 8.01 | 220,108 → 154,000 | 7/10 |
| Unknown length, 48 KiB | 8.53 | 7.81 | 7.86 | 7.68 | 7.67 | 220,068 → 153,925 | 10/10 |
| Last seven bytes arrive later | 11.75 | 9.33 | 10.04 | 9.50 | 9.50 | 269,348 → 203,240 | 9/10 |
| Trailer, 48 KiB | 8.73 | 9.01 | 8.28 | 8.17 | 8.48 | 221,227 → 155,183 | 7/10 |
| 192 × 256 bytes | 20.52 | 21.25 | 22.91 | 19.47 | 19.78 | 237,985 → 204,717 | 7/10 |
| 768 × 64 bytes | 58.88 | 60.75 | 64.56 | 51.58 | 51.64 | 243,377 → 209,901 | 8/10 |
| 16 streams × 12 × 256 bytes | 61.84 | 61.72 | 55.97 | 54.96 | 54.31 | 300,613 → 294,853 | 9/10 |
| 32 streams × 24 × 64 bytes | 156.79 | 155.34 | 140.31 | 130.37 | 125.22 | 371,685 → 353,493 | 10/10 |

These [measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5e99b0c/receiver.json) had no CPU throttling. An [earlier
run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5e99b0c/shared.json) recorded three throttled periods. The two runs use
the same binaries. Neither run isolates the physical host. The runtime's
buffer copy counter stayed zero even when the code explicitly copied
slices. Treat the traffic, timings and heap totals as separate evidence.

## Real listeners

The [interleaved client](../../../tests/http2/interleave.mjs) uses a
different workload. It tests 64 writes of 1 KiB per upload, each round of
writes followed by a health check on the same connection. It verifies the
complete echoes separately. Eight alternating pairs with six batches per
case covered 608,256 writes, 36,864 checks and 9,504 echoes. Each cell
compares the first and last revisions. CPU is listener µs per write.
Latencies are health checks. Rates include waiting for those replies.

| Listener | Streams | CPU | p95 ms | Writes/s | Lower CPU |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cleartext | 1 | 33.82 → 34.90 | 0.756 → 0.818 | 2,946 → 2,809 | 2/8 |
| Cleartext | 32 | 2.36 → 2.54 | 1.510 → 1.678 | 58,122 → 47,594 | 1/8 |
| Negotiated TLS | 1 | 40.25 → 37.17 | 0.572 → 0.459 | 3,513 → 4,260 | 6/8 |
| Negotiated TLS | 32 | 2.88 → 2.71 | 0.897 → 1.193 | 55,959 → 53,845 | 5/8 |
| TLS with channels | 1 | 43.70 → 39.13 | 0.656 → 0.616 | 2,997 → 3,605 | 6/8 |
| TLS with channels | 32 | 3.03 → 3.11 | 0.706 → 0.674 | 59,387 → 57,557 | 4/8 |

[Single-request results](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5e99b0c/contiguous.json) cover 19,008 replies in six
alternating pairs. Every refused 131,073-byte request sent zero entity
bytes. For accepted 128 KiB requests the negotiated listener took
404 → 442 µs CPU and 1.344 → 1.178 ms median elapsed. The channel listener
took 388 → 392 µs CPU and 1.234 → 1.122 ms median elapsed. Small negotiated
HTTP/2 requests took 35 → 42 µs CPU. The unchanged HTTP/1.1 refusal path
also varied, from −20% on the channel listener to +11% on the negotiated
listener. These are short runs on a shared host. Neither these results
nor the [concurrent measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/5e99b0c/interleaved.json) recorded throttling.

## Repeat

Use a full Git checkout with the five revisions. The [runner](../../receiver.py)
builds a temporary archive per revision. It adds the fixture to the HTTP/2
package and replaces the multiplex example's entry point in the archive
only. For the two listener commands build the ordinary `multiplex.main`
program from `ec2c20a8` and `5e99b0c5` in separate directories with
`blood pkg fetch` and `blood build multiplex.main --release --frozen -o OUTPUT`.
Set `BEFORE` and `AFTER` to their paths and select two available CPUs.
We used Node 24.22.3 and two Blood runtime threads.

```sh
# Check the archived samples
python3 bench/raw.py fetch
python3 bench/results/5e99b0c/verify.py

# Collect new measurements
export BLOOD_THREADS=2
taskset -c 4 python3 bench/receiver.py ec2c20a8 be9908bf 4685e523 87d16554 5e99b0c5 \
  --rounds 10 --samples 7 --min-ms 10 > receiver.json
taskset -c 1 python3 bench/body_limits.py "$BEFORE" "$AFTER" \
  --both-early --listener-cpu 4 > contiguous.json
taskset -c 1 python3 bench/interleave.py "$BEFORE" "$AFTER" \
  --rounds 8 --batches 6 --listener-cpu 4 > interleaved.json
```

The saved listener files include the source revisions and thread count
alongside the binary hashes recorded by the clients. The verifier checks
the workload, ordering, identities and summaries. It does not time new runs.
