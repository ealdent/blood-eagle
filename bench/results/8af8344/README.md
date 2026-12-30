# How much JSON should a waiting job retain?

A positive [channel input budget](../../../pkg/channels/workers/README.md) reduced median resident memory growth from **32.07 MiB to 1.86 MiB** with 48 waiting messages. A 4,096-number lookup also ran faster through this representation. Tiny requests cost a little more. The feature remains opt-in.

Source · [Binary checksum](sha256.txt) · [Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24)

## Hold a queue full, then leave

The [driver](../../../tests/chat/worker_memory.py) opens a WebSocket and starts one slow job on a channel. It queues 48 copies of a 24,077-byte frame containing 12,000 JSON numbers each. Only the first job can run. After recording the process's resident set size from Linux `/proc`, it leaves the channel and verifies that all 49 jobs are cancelled and the input charge returns to zero.

| Waiting representation | Median RSS increase | Three runs, MiB | Median RSS still above baseline after leaving |
| --- | ---: | --- | ---: |
| Decoded tree | 32.07 MiB | 32.07, 32.10, 31.98 | 22.18 MiB |
| Compact text | 1.86 MiB | 1.85, 2.48, 1.86 | 1.86 MiB |

[Six samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/8af8344/memory.json) alternate which representation runs first. A budget of 49 × 65,536 bytes enabled compact storage. The charge at peak was 1,155,375 bytes. This accounting covers logical job inputs, including identifying fields, and excludes allocator and transport costs. Released allocations can remain resident. RSS alone cannot distinguish reusable heap space from live objects.

## Execute the jobs

The [second driver](../../../tests/chat/worker_bench.py) measures acknowledged requests with no backlog. Each row summarizes six samples of 200 round trips after 12 warmups each, covering 4,800 input operations in [run 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/8af8344/input-1.json), [run 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/8af8344/input-2.json) and [run 3](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/8af8344/input-3.json). Durations and rates are medians of per-sample summaries. Server CPU uses the listener thread. One all-thread metric in the raw results is missing because the thread set did not remain stable.

| Representation | Frame bytes | Median µs | p95 µs | Listener CPU µs per job | Round trips/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Decoded | 78 | 106.52 | 241.69 | 40.61 | 7,682 |
| Compact | 78 | 113.95 | 367.66 | 42.01 | 5,487 |
| Decoded | 8,269 | 1,052.57 | 2,520.06 | 902.63 | 776 |
| Compact | 8,269 | 531.41 | 1,001.68 | 292.99 | 1,638 |

The [compact path](../../../pkg/channels/workers/input.blood) encodes a queued JSON value once. Only the worker that runs the job decodes it again. A job cancelled before dispatch skips that decode. The measured trade-off depends on JSON shape and how long jobs wait. The absolute numbers are specific to this host, client and runtime. A separate per-peer limit can keep one client from taking every outstanding job across several topics.

## Reproduce

```sh
mkdir -p build
blood pkg fetch --frozen
blood build worker_chat.main -o build/compact-release
export BLOOD_THREADS=4
python3 tests/chat/worker_memory.py build/compact-release --rounds 3 > build/memory.json
for run in 1 2 3; do
  python3 tests/chat/worker_bench.py build/compact-release --samples 200 --input-samples 200 > "build/input-$run.json"
done
```
