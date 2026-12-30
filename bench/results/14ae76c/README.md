# Private channel reads after queued work

A server task can send a change to a channel and then ask it for state.
The listener receives both commands in order. With an asynchronous update
and a direct call, it could answer from the earlier state while a worker
was still computing the change. The new [call adapter](../../../pkg/channels/workers/#order-private-server-calls)
lets applications put both operations into the same membership queue.
The selected read loads the latest state after the previous action has
finished on the owner. Calls still run directly by default.

The [transport tests](../../../tests/cluster/inbox_work.py) check two
updates with a query after each. They also switch between a WebSocket
and a poll target while both have work in flight. Each HTTP task receives
its own result. The clients see only explicit channel effects.
[Native checks](../../../pkg/channels/workers/call_tests.blood) cover the
result budget, authorization loss, stale state, cancellation and shutdown.

## Synchronous and queued reads

[Each run](../../../tests/cluster/call_workers.py) opens a fresh listener,
joins a WebSocket to `room:books` and saves its membership as the private
target. One producer uses a persistent HTTP connection to POST a request
containing an index and either 16 or 8,192 text bytes. The callback
returns this data under a `query` key. The driver checks all response
bodies, queue counts, cancellations and final heartbeats on both sockets.

The [recording](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/calls.json) starts with four ordering checks outside
the timed runs. The producer waits until the worker reports one active
update before asking the channel for its state. Both baseline queries returned
the old state with one change pending. Both revised queries included
the change and returned with no pending work. Each test checked the
actual client event separately.

The latency test then runs six rounds, one per ordering of
baseline, direct and workers. Each server handles four warmups, then 32
measured requests. Each latency pair below is median and p95 over 192
samples. CPU columns are medians over six runs, using Linux scheduling
time for the owner and for all server threads divided by the number of
measured requests. The same task IDs must span both samples for a sum.
Units are microseconds per request.

| Text bytes | Mode | HTTP round trip | Listener CPU | Server CPU |
| ---: | --- | ---: | ---: | ---: |
| 16 | Previous direct | 344.53 / 3,509.17 | 229.27 | 362.01 |
| 16 | Revised direct | 368.70 / 4,974.79 | 212.12 | 299.30 |
| 16 | Ordered worker | 488.38 / 4,968.62 | 280.76 | 577.15 |
| 8,192 | Previous direct | 413.84 / 4,896.79 | 368.33 | 502.45 |
| 8,192 | Revised direct | 393.08 / 3,491.65 | 211.86 | 368.86 |
| 8,192 | Ordered worker | 554.24 / 4,544.10 | 252.71 | 593.55 |

A selected worker added 120 µs to the median small read and 161 µs
to the larger one compared with the revised direct path. The ordinary
small read rose from 345 to 369 µs while the larger one fell from
414 to 393 µs. These shifts are smaller than the spread between runs.
For example, the revised small read's median varied from 303 to 568 µs
across six runs. Shared host delays also affected scheduling counters,
so the CPU samples cannot establish a small difference in baseline cost.

## An independent socket beside a slow read

The revised server simulates a 10 ms delay during an inspection. It runs
on the listener in direct mode and in a two-worker pool when selected.
Each round alternates the two variants. The driver sends the HTTP request,
asks the operating system to wait 2 ms, times a Phoenix heartbeat on an
independent socket, then reads the HTTP response. The HTTP interval
includes that probe, so the two latencies overlap.

| Mode | Observed probe delay | Heartbeat | HTTP interval |
| --- | ---: | ---: | ---: |
| Revised direct | 2,137.87 / 4,111.55 | 8,203.53 / 11,397.90 | 10,912.63 / 21,054.97 |
| Ordered worker | 2,201.50 / 4,127.40 | 186.11 / 3,976.01 | 11,304.50 / 25,253.24 |

The median independent heartbeat fell from 8.20 ms to 0.19 ms.
A busy listener still has work to do on every call, including target
checks, queue management and applying the result. The driver waited
after submitting the producer request without waiting for a signal
from the callback. An individual probe can land before or after the
simulated delay. The short direct read remains useful when a channel
does not depend on an earlier worker action.

## Ordinary client work and memory

The call path is absent in [worker chat](../../../examples/worker_chat/).
[The ordinary event driver](../../../tests/chat/worker_bench.py) ran the
old release, new release, new release and old release. It alternates
direct events and worker lookups per connection and also checks the
lookup of a second channel while a long lookup holds the first.
There are 300 requests per event group and 100 per input representation.
Each group starts with 12 warmups. Latency pairs show the median and p95
across each group. Server CPU is the median across runs. All values are
microseconds per request.

| Requested work | Previous latency | Revised latency | Previous CPU | Revised CPU |
| --- | ---: | ---: | ---: | ---: |
| Direct client event | 32.77 / 118.28 | 34.51 / 191.50 | 33.34 | 48.51 |
| Worker lookup | 91.30 / 1,920.37 | 88.23 / 1,857.41 | 188.35 | 153.74 |
| Second channel lookup | 81.46 / 1,899.09 | 91.52 / 1,893.84 | 136.52 | 190.82 |
| Heartbeat beside lookup | 29.64 / 197.87 | 31.16 / 112.55 | 108.97 | 43.80 |
| Decoded, 4,096 numbers | 313.90 / 3,786.38 | 326.71 / 3,425.63 | 727.50 | 615.43 |
| Compact, 4,096 numbers | 613.80 / 5,629.47 | 568.99 / 4,163.66 | 1,021.85 | 934.40 |

[Before 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/before1.json) · [After 1](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/after1.json) · [After 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/after2.json) · [Before 2](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/before2.json)

The [resident memory check](../../../tests/chat/worker_memory.py)
holds one worker and queues 48 frames of 24,077 bytes behind it.
The driver checks an independent heartbeat, leaves the channel and
verifies zero pending jobs or charged bytes. Two runs reverse the order
of decoded and compact inputs. Values show the range of increases in
process resident memory, in MiB, between the running head alone and the
occupied queue.

| Event inputs | [Previous](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/memory-before.json) | [Revised](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/14ae76c/memory-after.json) |
| --- | ---: | ---: |
| Decoded | 34.18–35.27 | 33.87–34.05 |
| Compact | 3.20–3.31 | 3.23–3.28 |

Jobs and heads carry an extra eight-byte ticket. The owner allocates
reply slots only for selected server calls. One successful private
worker answer uses one heap box. The native test limits every completion
slot to the size of a normal action plus one word. Resident memory covers
the entire process, including allocator reuse and temporary decoding,
so the experiment cannot isolate individual field or allocation costs.

## Limits and reproduction

The client, producer and server all ran on CPU 1 on a shared x86-64 Linux
host with four cores of quota. Across the timed private calls, 238 of 827 scheduling ticks on the measured
CPU counted as stolen and the overall cgroup was throttled in
74 periods. The probe delay reached 10 ms in 2 of 384 attempts.
These short serial samples exercise the costs of a read and a single
waiting callback. They do not measure maximum throughput. Each waiting
producer occupies an HTTP worker in this example. A call can still time
out or fail if either bounded queue fills.

Build the baseline at `a7df3264c93990945dd8905e9064223b3c0b1f0d`
and the revised pair at `14ae76cd982df85adf637648a71eed3d822603bc`. The previous publisher binary was
built at `4d8c20753fc646b66dbb752d13cff82c120ac527`. The following
commit added only a results report and a link. Both used Blood 0.0.25,
store vintage `e480e909`. Save the binaries between checkouts.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
# In the baseline checkout
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-compact
taskset -c 1 blood build worker_chat.main --release --frozen -o build/work-compact-final
# In the revised checkout with both prior binaries available under build/
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-calls
taskset -c 1 blood build worker_chat.main --release --frozen -o build/work-call
taskset -c 1 python3 tests/cluster/call_workers.py build/publisher-calls \
  --baseline build/publisher-compact --rounds 6 --samples 32 >build/calls.json
python3 tests/cluster/call_workers.py --check build/calls.json
for run in before1 after1 after2 before2; do
  case "$run" in
    before*) binary=build/work-compact-final ;;
    after*) binary=build/work-call ;;
  esac
  taskset -c 1 python3 tests/chat/worker_bench.py "$binary" \
    --samples 300 --input-samples 100 >"build/$run.json"
done
taskset -c 1 python3 tests/chat/worker_memory.py build/work-compact-final --rounds 2 >build/memory-before.json
taskset -c 1 python3 tests/chat/worker_memory.py build/work-call --rounds 2 >build/memory-after.json
```

The private read data includes the publisher hashes. The worker chat
SHA-256 values were `b8e78e42a42ea047dbe8efc445fb5390aa69d406986705271bd5a6b4abd95582` and `2aff9d584ffcf5587d7e87f67caa69bbe62706da7962b3d819164826a87fe9e8` in build order.
