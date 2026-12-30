# Streaming and long polling on a shared HTTP/2 connection

Pausing four 8 MiB downloads left lookup latency close to the plain binary's baseline. With two lookup clients, p95 was **0.335 ms** with stalled downloads and **0.348 ms** without streaming support enabled. Actively transferring 139 MiB/s raised p95 to **0.720 ms** and cut lookup throughput from 10,144 to 5,861/s. The same connection still served the lookup and the deliberately delayed worker. Bandwidth, TLS work and client time are all shared.

Source · [Load driver](../../../tests/http2/load.mjs) · [Streaming policy](../../../pkg/endpoint/http2/STREAMS.md) · [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24)

## Pull and event streams

The [75 trials](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c82f88e/streams.json) returned 1,099,928 checked application responses and 2,730 separately verified 1 MiB downloads. Each row is the median of five trials. All rates use measured time including the last completion. Ranges cover the minimum and maximum fast rate. CPU includes other activity in the server process, divided by the number of ordinary application replies. The download and heartbeat columns measure separate traffic excluded from that denominator.

- `h2` runs the regular HTTP/2 listener. `streams` also registers the [streaming exchange](../../../examples/multiplex/reports.blood) with no active streams.
- `stalled` starts four 8 MiB downloads and pauses reads on each after headers. The driver checks all are still open at the end and cancels them.
- `events` keeps eight event feeds open. The driver checks each initial event and heartbeat. This measures idle subscriptions with 100 ms heartbeats. It does not measure continuous broadcast traffic.
- `download` repeatedly requests a 1 MiB response. The driver checks every byte. Median trial p95 for these transfers was 19.044 ms during health checks, 12.041 ms during lookups and 8.207 ms in the mixed workload.

| Workload | Mode | Fast/s | Range | p95 ms | p99 ms | Server µs/app reply | Delayed/s | MiB/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| health | h2 | 20,707 | 19,500–26,197 | 0.559 | 0.961 | 8.42 | — | — |
| health | streams | 25,642 | 20,199–31,549 | 0.519 | 1.036 | 6.73 | — | — |
| health | stalled | 22,806 | 17,500–29,256 | 0.526 | 1.060 | 8.45 | — | — |
| health | events | 27,250 | 22,120–29,104 | 0.486 | 0.977 | 6.06 | — | — |
| health | download | 17,560 | 16,211–21,310 | 0.786 | 1.417 | 15.15 | — | 86.8 |
| lookup | h2 | 10,144 | 9,186–13,098 | 0.348 | 0.668 | 44.20 | — | — |
| lookup | streams | 11,454 | 9,308–11,754 | 0.328 | 0.673 | 38.60 | — | — |
| lookup | stalled | 10,534 | 7,859–10,994 | 0.335 | 0.600 | 42.09 | — | — |
| lookup | events | 9,888 | 5,005–11,217 | 0.410 | 0.731 | 42.71 | — | — |
| lookup | download | 5,861 | 3,927–8,307 | 0.720 | 1.493 | 86.03 | — | 139.0 |
| mixed | h2 | 6,933 | 6,206–7,851 | 0.286 | 0.539 | 47.25 | 48.3 | — |
| mixed | streams | 5,391 | 4,993–5,904 | 0.335 | 0.608 | 67.93 | 48.2 | — |
| mixed | stalled | 6,619 | 5,867–7,897 | 0.281 | 0.598 | 52.36 | 48.6 | — |
| mixed | events | 6,418 | 5,504–8,090 | 0.294 | 0.657 | 53.28 | 48.4 | — |
| mixed | download | 5,128 | 3,771–5,230 | 0.480 | 0.981 | 98.56 | 48.3 | 249.9 |

## Negotiation and simultaneous long polling

The [48 trials](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/c82f88e/channels.json) returned 725,159 checked application responses and 47,794 separately checked heartbeat pairs. Each row is the median of four trials. `negotiate` allows HTTP/1.1 or HTTP/2 on a TLS port. `channels` also serves WebSocket and long-poll routes. All measured requests use HTTP/2. The `heartbeat` variant adds a loop of paired long-poll GET and POST requests carrying Phoenix V2 heartbeats. This deliberately saturated loop is much busier than an ordinary idle client.

During lookup, enabling channels alone produced p95 of 0.342 ms. Running 3,723 heartbeat pairs/s raised lookup p95 to 0.493 ms. Median trial p95 for the pair was 0.453 ms. In the mixed case the 20 ms route still completed 47.5 replies/s. A single latency number for all paths would hide which work slowed down.

| Workload | Mode | Fast/s | Range | p95 ms | p99 ms | Server µs/app reply | Delayed/s | Pairs/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| health | h2 | 22,931 | 18,645–24,588 | 0.603 | 1.311 | 7.21 | — | — |
| health | negotiate | 25,749 | 20,982–30,312 | 0.595 | 1.312 | 5.72 | — | — |
| health | channels | 28,122 | 24,852–29,903 | 0.488 | 0.875 | 5.54 | — | — |
| health | heartbeat | 18,184 | 11,386–21,437 | 0.716 | 1.266 | 12.10 | — | 2,260 |
| lookup | h2 | 11,139 | 10,074–13,050 | 0.320 | 0.645 | 37.17 | — | — |
| lookup | negotiate | 9,787 | 8,557–11,302 | 0.397 | 0.971 | 44.54 | — | — |
| lookup | channels | 11,371 | 10,084–12,455 | 0.342 | 0.636 | 38.24 | — | — |
| lookup | heartbeat | 7,070 | 5,750–9,297 | 0.493 | 0.877 | 53.64 | — | 3,723 |
| mixed | h2 | 6,733 | 5,630–8,045 | 0.287 | 0.574 | 50.69 | 48.3 | — |
| mixed | negotiate | 7,256 | 6,832–10,023 | 0.267 | 0.470 | 48.84 | 48.7 | — |
| mixed | channels | 5,622 | 5,182–5,918 | 0.318 | 0.571 | 67.86 | 48.4 | — |
| mixed | heartbeat | 4,257 | 3,314–4,605 | 0.468 | 0.887 | 92.12 | 47.5 | 4,613 |

## Reproduce

```sh
blood pkg fetch --frozen
blood build multiplex.main -o build/multiplex
BLOOD_THREADS=4 node tests/http2/load.mjs build/multiplex 1150 5 200 --streams > streams.json
BLOOD_THREADS=4 node tests/http2/load.mjs build/multiplex 1150 4 200 > channels.json
```

The optimized Linux x86-64 executable ran with two workers, two permits and four runtime threads. Both files record the same executable checksum. Node 24.22.3 and the server shared a machine with a four-CPU quota and a 16 GiB memory limit. Other builds paused during measurement. Host scheduling and the Node client both affect the results. Overlapping ranges make small differences inconclusive.

The driver starts a fresh server for each trial and rotates the adapter order every round. It warms a single TLS connection for 200 ms, then times 1,150 ms of closed-loop traffic. Each client has one outstanding operation. Health runs eight inline requests at a time. Lookup runs two worker requests. Mixed runs one fast lookup and one 20 ms request. Latencies are measured on the client and describe only the fast path in each workload. Linux process CPU measurements have a 10 ms resolution. Re-run longer on the deployment machine before sizing a service.
