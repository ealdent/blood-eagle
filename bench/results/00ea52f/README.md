# Sharing one HTTP/2 connection with live traffic

The book lookup completed in under a millisecond at the median of the four run-level 95th percentiles while a second stream waited 20 ms and a Phoenix client exchanged heartbeats continuously. Adding that active client reduced measured application throughput from 4,799 to 3,620 requests/s. The client also exchanged 3,675 heartbeat pairs/s. Count that extra work when comparing the two rows.

## Sustained traffic

[The TLS driver](../../../tests/http2/load.mjs) verifies every status and response, including heartbeat references and acknowledgements. [The 48 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/00ea52f/busy.json) include 602,815 application requests and 41,415 heartbeat pairs, each pair consisting of an overlapping long-poll GET and POST. All samples ran on one fresh connection per sample. Each stream submits its next request on completion. These are closed-loop measurements. A saturated client slows its own arrival rate.

| Load | Adapter | Application requests/s | Fast p95 ms | Slow p95 ms | Heartbeat pairs/s | Pair p95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 8 inline probes | H2 | 19,809 | 1.044 | | | |
| | Negotiate | 19,948 | 0.704 | | | |
| | Channels | 23,207 | 0.580 | | | |
| | Channels + active client | 14,965 | 1.438 | | 1,843 | 1.457 |
| 2 worker lookups | H2 | 7,746 | 0.827 | | | |
| | Negotiate | 8,695 | 0.451 | | | |
| | Channels | 7,767 | 0.512 | | | |
| | Channels + active client | 4,741 | 1.151 | | 2,613 | 0.923 |
| 1 wait + 1 lookup | H2 | 5,235 | 0.534 | 21.793 | | |
| | Negotiate | 5,370 | 0.414 | 22.533 | | |
| | Channels | 4,799 | 0.461 | 23.986 | | |
| | Channels + active client | 3,620 | 0.696 | 25.514 | 3,675 | 0.648 |

Each cell is a median across four rotated rounds with 250 ms of warm-up and 1,200 ms of traffic plus completion. H2 serves only HTTP/2. Negotiate also accepts HTTP/1.1 on the port. Channels adds WebSocket upgrades and long polling. Only the active case sends heartbeats. A client issuing heartbeats continuously exaggerates traffic relative to a browser sending one every few seconds. The server and client share the host. Short runs, scheduling and client overhead make this unsuitable for ranking adapters by small differences. The data supports keeping real-time work optional and measuring it with the application's traffic.

## Arrival order

[The pair test](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/00ea52f/pairs.json) issued 100 pairs in each of eight cases after ten warm-ups. A lookup finished before its 20 ms companion **799 out of 800 times**. The exception occurred with the Channels adapter, the delayed request on HTTP/1.1 and the lookup on HTTP/2 over a different connection. The lookup p95 across cases ranged from 2.066 to 4.037 ms. This tests isolation, with no promise of scheduling order. The same-version tests use two streams on one connection. Cross-version cases use two connections and one shared pool.

## Publishing and replies

[The publisher samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/00ea52f/publisher.jsonl) include 300 checks per row. Time starts at the HTTP client. A private call ends at the synchronous application answer. For broadcast, `request_to_both` ends when the client has read both the HTTP queue ticket and the observer’s WebSocket frame. The sender’s echo is verified separately, outside that timing. The earlier HTTP acknowledgement measures admission alone. The cluster case includes a peer hop on loopback.

| Payload | Operation | Median µs | p95 µs | HTTP acknowledgement p95 µs |
| --- | --- | ---: | ---: | ---: |
| 32 B | Private call | 170.75 | 653.11 | |
| 32 B | Local broadcast | 134.72 | 383.50 | 367.18 |
| 32 B | Peer broadcast | 191.22 | 470.60 | 417.86 |
| 1,024 B | Private call | 236.82 | 921.09 | |
| 1,024 B | Local broadcast | 180.39 | 742.28 | 719.53 |
| 1,024 B | Peer broadcast | 247.95 | 1,570.29 | 1,441.43 |

## Costs inside the application

All [57 layer benchmarks](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/00ea52f/layers.json) returned nonzero checksums. Resolving a route in a 128-entry table took a median 156 ns and one allocation. The in-memory telemetry cycle took 115 ns and no allocations. Decoding, dispatching and draining a 16-frame long-poll batch took 19.7 µs and 100 allocations (29,600 bytes). The latter includes construction of the replies and excludes the socket, TLS and HTTP transport.

In a [separate 40-row LiveView join benchmark](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/00ea52f/join.json), encoding the editable reply took 381 allocations and 161,005 bytes. Direct encoding from the same regions took one allocation and 43,885 bytes. Keep the structured API for applications that edit responses before encoding. The direct path suits the common case of sending an already complete view. This separate run shared the host with builds, so compare allocations only.

## Reproduce

The driver revision and the layer benchmarks used Blood 0.0.23 on Linux x86-64, Intel Xeon Platinum 8573C, four CPU quota, Node 24.22.3, default Blood runtime width, two application workers and two admitted requests in the HTTP/2 example. The [optimized server hashes](SHA256SUMS) identify the executables. The corresponding multiplex and publisher changes were built separately before running the drivers. All HTTP/2 variants used the same executable. Builds were paused for the listener, publisher and layer runs. The join measurement used the direct encoding change before later navigation changes to the sample application.

```sh
mkdir -p build
blood build multiplex.main -o build/room-release
blood build publisher_chat.main -o build/publisher-release
node tests/http2/load.mjs build/room-release 1200 4 250 >build/busy.json
node tests/http2/bench.mjs build/room-release 100 --compare >build/pairs.json
python3 tests/cluster/publisher.py build/publisher-release --samples 300 >build/publisher.jsonl
blood bench bench/layers --samples 7 --warmup-ms 25 --min-ms 25 --json >build/layers.json
blood bench examples/pulse/phoenix -k join --samples 7 --min-ms 25 --json >build/join.json
```

For each workload and adapter in [`busy.json`](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/00ea52f/busy.json), group the four rows by `scenario` and `adapter`. Take the median of `application_rps`, each path's `p95_ms`, and the heartbeat fields where present. CPU counters use 10 ms ticks on this host.
