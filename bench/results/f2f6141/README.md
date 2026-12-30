# A byte limit for unfinished HTTP/2 uploads

A connection can stay within its own bounds while several peers together
hold much more data. The [listener option](../../../pkg/endpoint/http2/#limit-pending-http2-request-bytes)
lets the application cap the combined payload awaiting completion. It
defaults to zero. Turn it on when a limit across peers is worth rejecting
an otherwise valid upload. It does not cover resident memory, completed
worker requests or sink-owned bytes.

In both runs below every unrelated health check succeeded, including at
the exact limit. We saw a throughput cost in most pairs on the listener
with channels. The size of the delay depended on the run. Use the
measurements to choose a test for your own workload.

## While 32 uploads were active

One connection carries 32 uploads. Each step sends 1 KiB on each stream
and waits for an inline health response. At the last step the listener
holds 2 MiB. The client then finishes each request and checks the full
echo outside the timed interval. Separate trials run the same sequence
with one stream.

Each arrow compares medians across runs, limit off → 2 MiB. The health
column measures milliseconds to receive the response at the 95th
percentile. CPU is main listener thread time in microseconds per write.
Writes/s includes waiting for health checks. The last two columns count
pairs in which enabling the limit reduced each value.

| Run and listener | Health p95 | CPU/write | Writes/s | Lower p95 | Fewer writes/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| First, cleartext | 4.481 → 3.877 | 16.766 → 9.448 | 15,280 → 22,595 | 3/6 | 4/6 |
| First, negotiated TLS | 3.273 → 2.690 | 7.589 → 7.180 | 24,289 → 25,216 | 5/6 | 2/6 |
| First, TLS with channels | 2.928 → 4.794 | 11.236 → 11.395 | 25,803 → 17,036 | 0/6 | 4/6 |
| Repeat, cleartext | 3.383 → 3.777 | 6.217 → 7.417 | 26,867 → 23,769 | 5/12 | 9/12 |
| Repeat, negotiated TLS | 2.714 → 2.824 | 6.050 → 5.663 | 27,291 → 28,880 | 5/12 | 3/12 |
| Repeat, TLS with channels | 2.570 → 2.613 | 6.507 → 6.881 | 31,020 → 28,686 | 5/12 | 8/12 |

The host CPU quota intervened in 197 of 554 scheduling periods in
[the first run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f2f6141/concurrent.json). We moved other builds off another
core and repeated with twice as many pairs. Quota throttling fell to
15 of 926 periods in [the repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f2f6141/repeat-concurrent.json). Other work
continued in both runs. The client and the server ran on separate
cores. Channels were available without background channel traffic.

An individual pair can move differently from the two independent
medians. On TLS with channels the median within-pair change in health
p95 was +0.402 ms in the first run and +0.186 ms on repeat. Listener
CPU per write changed by +0.611 and −0.060 µs respectively. These runs
do not resolve the cost of a single accounting operation. They do show
why we would check both interactive latency and write throughput.

## One request at a time

[First pass](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f2f6141/serial.json) and [repeat](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f2f6141/repeat-serial.json) alternate
the same executable with the limit off and set to 1 MiB. The repeat's
median HTTP/2 response times in milliseconds were as follows.

| Listener | Health | 1 KiB echo | 128 KiB echo | Excess length |
| --- | ---: | ---: | ---: | ---: |
| Negotiated TLS | 0.373 → 0.382 | 0.423 → 0.417 | 2.922 → 2.880 | 0.539 → 0.579 |
| TLS with channels | 0.239 → 0.259 | 0.351 → 0.352 | 2.931 → 3.183 | 0.191 → 0.185 |

The two series checked 38,016 serial responses, including HTTP/1.1
refusals on fresh connections. An oversized request had to receive 413
before 100 Continue in both configurations. In the concurrent series,
the one-stream and 32-stream trials together checked 55,296 health
responses and 14,256 echoes after 912,384 writes. Counts exclude warmup.

A [separate network test](../../../tests/http2/pending.mjs) fills 1 MiB
across two connections, checks 503 before Continue and during DATA,
and recovers space after a stream reset, peer departure and timeout.
Node can send an empty end-of-stream frame just before CANCEL. In a
frame capture, all eight cancellations first completed their uploads.
Setting `waitForTrailers` on the unfinished requests eliminated all eight
completion frames. This keeps the test focused on pending input instead
of dispatching eight completed requests to a two-worker pool.

## Reproduce

Run [verify.py](verify.py) on the saved data to check workload sizes,
pair order, a single executable hash and the derived tables. For a new
run use Linux x86-64, Blood 0.0.25, Node 24.22.3 and OpenSSL. These
measurements used the HTTP/2 package and main program from
`f2f61414` on top of `595aa83e`, before the later Vitals hook. The
following commands recreate the build in a fresh directory. Run the
drivers from the current checkout. Choose available cores.

```sh
# Check the archived samples
python3 bench/raw.py fetch
python3 bench/results/f2f6141/verify.py

# Collect new measurements
work=$(mktemp -d)
git archive 595aa83e | tar -x -C "$work"
git archive f2f61414 pkg/endpoint/http2 examples/multiplex/main.blood | tar -x -C "$work"
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
(cd "$work" && blood pkg fetch && blood build multiplex.main --release --frozen -o multiplex)
binary="$work/multiplex"
node tests/http2/listener.mjs "$binary"
for n in 6 12
do
  taskset -c 4 python3 bench/body_limits.py "$binary" "$binary" --pending \
    --listener-cpu 3 --samples 16 --rounds "$n" > "$work/serial-$n.json"
  taskset -c 4 python3 bench/interleave.py "$binary" "$binary" --pending \
    --listener-cpu 3 --batches 4 --rounds "$n" > "$work/concurrent-$n.json"
done
```
