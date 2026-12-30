# Listener count, file transfers and server subscriptions

Two listeners improved pooled JSON throughput at 32 clients on this host. They cost more CPU per reply and helped little when all workers were busy waiting. **Keep one listener as the default.** For file delivery the strongest result was memory use. Two stalled 8 MiB transfers grew peak resident memory by about 40 MiB with buffered delivery and 698 KiB with streaming.

Source at 1b5012d, [executable checksums](sha256.txt), [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24). Release builds used workspaces reduced to the relevant dependencies. The Linux x86-64 container had a four-CPU quota and 16 GiB memory limit. The server and Python clients shared the machine. Other local builds and tests were paused. The host itself was shared. Treat these as short loopback experiments.

## How much parallel HTTP work helps

The [client](../../traffic.py) checked 6,182,617 measured responses across [96 runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1b5012d/many.json) and [16 delayed runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1b5012d/slow.json). It cycled the order forward and backward over four rounds. Each cell below is a median of four per-run values, except the range of rates. Each run reused connections for 200 ms of warmup and 1,150 ms of measurement. The final response on each connection counts toward elapsed time. All configurations used eight workers and 32 total permits.

- `serve` uses the standard worker pool. `compact` uses the [optional dispatch package](../../../pkg/endpoint/dispatch/). Multiple compact listeners share one worker queue. The kernel chooses a listener once per connection.
- `json` mixes book lookups, missing books and bad IDs. `health` runs inline. `slow` waits 10 ms on every request.
- `isolation` dedicates half the clients to a 10 ms lookup. The p95 column measures the **fast** lookup in this workload. Rates and CPU include both paths. No workers were reserved.

| Work | Clients | Pool | Listeners | Replies/s | Range | p95 ms | Server µs/reply | Client cores |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| json | 8 | serve | 1 | 44,288 | 42,714–45,942 | 0.325 | 28.32 | 0.58 |
| json | 8 | compact | 1 | 46,908 | 46,185–52,030 | 0.311 | 26.93 | 0.62 |
| json | 8 | compact | 2 | 63,088 | 27,571–63,882 | 0.258 | 31.55 | 0.82 |
| json | 8 | compact | 4 | 46,517 | 33,621–54,152 | 0.354 | 41.32 | 0.82 |
| isolation | 8 | serve | 1 | 36,662 | 31,314–39,171 | 0.224 | 31.42 | 0.50 |
| isolation | 8 | compact | 1 | 36,096 | 34,130–38,710 | 0.214 | 31.13 | 0.45 |
| isolation | 8 | compact | 2 | 32,242 | 25,433–36,627 | 0.248 | 41.52 | 0.63 |
| isolation | 8 | compact | 4 | 31,372 | 27,053–40,348 | 0.258 | 47.88 | 0.64 |
| health | 8 | serve | 1 | 95,136 | 83,871–108,556 | 0.182 | 7.97 | 0.89 |
| health | 8 | compact | 1 | 90,517 | 84,743–102,556 | 0.170 | 7.97 | 0.95 |
| health | 8 | compact | 2 | 73,943 | 62,448–86,681 | 0.215 | 8.94 | 0.97 |
| health | 8 | compact | 4 | 59,302 | 49,332–71,008 | 0.286 | 11.75 | 0.99 |
| json | 32 | serve | 1 | 56,895 | 54,086–68,684 | 0.903 | 24.09 | 0.58 |
| json | 32 | compact | 1 | 56,360 | 51,522–75,242 | 0.930 | 23.87 | 0.61 |
| json | 32 | compact | 2 | 81,473 | 79,709–83,642 | 0.742 | 27.01 | 0.92 |
| json | 32 | compact | 4 | 78,904 | 69,712–82,026 | 0.779 | 32.87 | 0.97 |
| isolation | 32 | serve | 1 | 2,074 | 2,065–2,090 | 18.377 | 92.55 | 0.06 |
| isolation | 32 | compact | 1 | 2,123 | 2,014–2,141 | 17.340 | 86.63 | 0.05 |
| isolation | 32 | compact | 2 | 2,123 | 2,117–2,128 | 18.544 | 82.80 | 0.06 |
| isolation | 32 | compact | 4 | 2,166 | 2,122–2,175 | 17.669 | 92.47 | 0.06 |
| health | 32 | serve | 1 | 111,371 | 106,425–114,300 | 0.507 | 7.18 | 0.98 |
| health | 32 | compact | 1 | 117,736 | 86,143–133,422 | 0.533 | 6.72 | 0.95 |
| health | 32 | compact | 2 | 85,397 | 80,626–93,019 | 0.646 | 8.04 | 0.99 |
| health | 32 | compact | 4 | 85,405 | 77,896–119,748 | 0.663 | 9.77 | 1.00 |
| slow | 8 | serve | 1 | 751 | 726–760 | 11.756 | 174.98 | 0.02 |
| slow | 8 | compact | 1 | 726 | 624–760 | 11.647 | 196.29 | 0.03 |
| slow | 8 | compact | 2 | 750 | 739–762 | 11.511 | 259.46 | 0.03 |
| slow | 8 | compact | 4 | 752 | 748–753 | 11.459 | 241.10 | 0.03 |

At 32 JSON clients the two-listener minimum exceeded both single-listener maxima. At eight clients its minimum fell below both single-listener minima. A few persistent connections can land on the same listener. The client also used almost a whole core for several workloads, so these numbers cannot establish peak server capacity.

Sixteen delayed clients can occupy all eight workers. Adding reactors left the fast path waiting for a worker for about 18 ms at p95. With four delayed clients and four fast ones, p95 was under 0.3 ms across all configurations. [Reservations](../../../pkg/endpoint/README.md#reserve-capacity-for-a-second-workload) let applications separate classes of work.

## Backpressure on a file transfer

The [file client](../../../tests/assets/file_bench.py) compared a regular buffered asset and a [bounded file reader](../../../pkg/streams/files/) returning chunked output for the same bytes. Each run started a new process. The [four rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1b5012d/files.json) alternated delivery order. A transfer uses a fresh connection and verifies the response bytes. In the stalled cases two readers took one byte each and stopped. The timed route was then an unrelated small download. The memory sample there was taken while the readers were stalled, before those small downloads.

| Size |Stalled readers | Delivery | Median ms | p95 ms | Peak increase KiB |
| --- | ---: | --- | ---: | ---: | ---: |
| 64 KiB | 0 | buffer | 0.388 | 0.579 | 834 |
| 64 KiB | 0 | stream | 0.412 | 0.921 | 408 |
| 8 MiB | 0 | buffer | 9.988 | 89.139 | 90,340 |
| 8 MiB | 0 | stream | 5.494 | 9.015 | 484 |
| 8 MiB | 2 | buffer | 0.396 | 1.072 | 41,064 |
| 8 MiB | 2 | stream | 0.313 | 1.027 | 698 |

Times are medians of four per-run statistics with 15 timed requests each. The per-run p95 is therefore the slowest sample. Peak increase is the change in the process high-water mark from Linux `/proc/PID/status`. It includes allocator retention and excludes kernel socket buffers. With small files, ordinary buffering avoided some scheduling cost. Streaming limited memory growth for large files and reduced median completion time here.

## PubSub deliveries to application tasks

Each [trial](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1b5012d/subscriptions.jsonl) sent 32 warmups then 300 authenticated HTTP publications to a local [socket owner](../../../pkg/channels/publisher/). A WebSocket client verified every payload. The [driver](../../../tests/cluster/publisher.py) also drained and verified the indicated number of independent task inboxes outside the timed interval every 32 messages. The two intervals share the same start. Payload bytes below count the variable text field only.

| Text bytes | Task inboxes | HTTP 202 median µs | Socket median µs | Socket p95 µs |
| ---: | ---: | ---: | ---: | ---: |
| 32 | 0 | 155.6 | 164.9 | 513.7 |
| 32 | 1 | 152.2 | 163.9 | 492.9 |
| 32 | 2 | 130.4 | 139.9 | 311.4 |
| 1024 | 0 | 287.9 | 311.5 | 676.4 |
| 1024 | 1 | 181.2 | 197.4 | 564.5 |
| 1024 | 2 | 122.1 | 132.2 | 299.9 |

The trials ran in a fixed order. Later ones were faster even with extra receivers. That confounds the cost of adding receivers. The useful result here is the verified delivery at each fanout. The [timer check](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1b5012d/timers.jsonl) separately ran 175 five-millisecond notifications with zero and 128 other timers parked. Median time beyond the requested delay was 444 and 359 µs respectively. Both intervals include local HTTP and socket transport.

## Reproduce

```sh
blood build catalog.main -o build/catalog
blood build streaming.main -o build/streaming
blood build publisher_chat.main -o build/publisher
export BLOOD_THREADS=4
export BLOOD_WORKERS=8 BLOOD_MAX_IN_FLIGHT=32
python3 bench/traffic.py --catalog build/catalog --clients 8 32 --scenarios json isolation health \
  --compare-dispatch --sweep-listeners 1 2 4 --rounds 4 --duration-ms 1150 --warmup-ms 200 > build/many.json
python3 bench/traffic.py --catalog build/catalog --clients 8 --scenarios slow \
  --compare-dispatch --sweep-listeners 1 2 4 --rounds 4 --duration-ms 1150 --warmup-ms 200 > build/slow.json
unset BLOOD_WORKERS BLOOD_MAX_IN_FLIGHT
python3 tests/assets/file_bench.py build/streaming --rounds 4 --samples 15 > build/files.json
python3 tests/cluster/publisher.py build/publisher --subscriber-samples 300 > build/subscriptions.jsonl
python3 tests/cluster/publisher.py build/publisher --timer-samples 175 > build/timers.jsonl
```
