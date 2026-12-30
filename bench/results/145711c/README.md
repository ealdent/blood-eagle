# PubSub task inboxes with a shared message

The [task broker](../../../pkg/pubsub/) uses an immutable handle for messages of at least 256 logical bytes when two or more eligible inboxes can receive them. The receiver can [read the publication](../../../pkg/pubsub/README.md#inspecting-a-delivery-in-place) during a callback or request an owned copy. The full logical size counts against each mailbox even while sharing the physical buffer.

[Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/145711c/broker-origin.json) and [after](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/145711c/broker-final.json) use the same [owned delivery fixtures](../../layers/broker.blood) on Blood 0.0.24. The [new read fixture](../../layers/broker_read.blood) consumes every delivery in a callback. We ran the benchmark in focused workspaces on a shared Linux host. This measures cumulative allocations per iteration. Task scheduling and network latency need separate measurements.

| Subscribers × body | Previous owned calls / bytes | Current owned calls / bytes | Current borrowed calls / bytes |
| --- | ---: | ---: | ---: |
| 16 × 16 KiB | 16 / 262,272 | 17 / 262,392 | 2 / 16,512 |
| 64 × 16 KiB | 64 / 1,049,088 | 65 / 1,049,208 | 2 / 16,512 |

Most of the allocation savings require the application to finish using the delivery inside the callback. When every receiver retains the message, sharing moves copying to the receiver side at a cost of one extra 120-byte handle per publication. Oversized messages refused by every inbox allocated nothing.

Run the following on 145711c or later. For the earlier owned cases use e4f50d1. Run the checker on the final report only.

```sh
mkdir -p build
blood bench bench/layers -k broker_ --samples 3 --warmup-ms 1 --min-ms 1 --json > build/broker.json
python3 tests/cluster/broker_allocations.py build/broker.json
```
