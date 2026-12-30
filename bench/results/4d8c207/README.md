# Sharing compact input across a private group

With a byte budget, a selected [inbox worker](../../../pkg/channels/workers/#shared-input-encoding)
keeps compact JSON so jobs waiting behind another message have a bounded
input cost. Originally every recipient encoded the same body before
checking capacity, including recipients who could never fit. The
[socket owner](../../../pkg/channels/state.blood) now prepares one encoding
on the first request for it during a group delivery pass. An accepted
job copies those bytes and pays its own charge. A refusal copies no body.

**For the 64-reader array workload, listener CPU per event fell from 50.99
to 2.40 ms in the last comparison.** The [worker tests](../../../pkg/channels/workers/compact_tests.blood)
bound extra cumulative allocation for 64 refused offers versus one
refused offer to 16 KiB after warming. Repeating even one encoding
would require over 32 KiB for that fixture.

## Measurements

An authenticated HTTP producer posts one private group event. Each
member has its own WebSocket. There are two workers, a 16-job limit and
a shared 98,304-byte input budget. The owner can only apply completions
after visiting the group. We use the example's default membership order
and leave paging disabled. A paged group with several selected receivers
per page prepares its encoding separately on each page. This keeps the
parked cursor from retaining two representations.

* String and numbers use 49,164- and 49,163-byte JSON objects. The
  first has a 49,152-character string. The second has 24,576 zeros.
  One job fits. In the 64-member case, 63 fail admission on every request.
* Shared uses a list of 4,096 zeros in 8,203 bytes. Eight jobs fit.
* Tiny uses a 16-byte flag object. Eight jobs fit.

Each recording uses four runs of 16 timed requests per condition after
four warmups, alternating release order across runs. The [driver](../../../tests/cluster/inbox_encoding.py)
starts a fresh server for each run, checks every admission count and
private state update, then verifies a heartbeat on every connection.
Listener CPU comes from Linux thread scheduling counters over each run,
divided by the request count. Times below are in microseconds. CPU is
the median across runs. Elapsed median and nearest-rank p95 pool all
64 requests. Timing starts before the HTTP write and ends after reading
the acknowledgement and all admitted updates.

Results from the [repeat recording](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4d8c207/repeat.json)

| Body | Readers | Baseline CPU | Revised CPU | Baseline median / p95 | Revised median / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| string | 1 | 467.8 | 481.9 | 1,053.4 / 4,773.5 | 884.5 / 3,077.6 |
| string | 8 | 493.9 | 440.0 | 837.8 / 5,035.4 | 784.7 / 3,651.0 |
| string | 64 | 1,553.6 | 563.9 | 2,395.1 / 5,213.3 | 1,102.6 / 4,169.9 |
| numbers | 1 | 2,468.6 | 2,486.6 | 7,249.0 / 13,503.9 | 7,468.5 / 13,422.4 |
| numbers | 8 | 8,872.7 | 2,299.0 | 12,837.7 / 56,353.3 | 6,731.1 / 9,645.7 |
| numbers | 64 | 50,988.7 | 2,404.6 | 57,746.5 / 77,117.1 | 7,224.5 / 20,811.2 |
| shared | 8 | 2,206.3 | 841.2 | 5,550.4 / 18,258.7 | 4,582.9 / 7,688.7 |
| tiny | 8 | 343.6 | 342.0 | 1,398.6 / 3,919.2 | 1,563.6 / 4,139.9 |

The per-run CPU means for the 64-reader array ranged from
48.71–61.42 ms initially and 1.99–3.58 ms after the change.
The [initial recording](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4d8c207/initial.json) gave CPU medians of
51.52 and 2.26 ms for the same case.

## Limits of this experiment

Client, listener and workers shared CPU 1 on x86-64 Linux with a
four-core quota. Other builds shared the host.
The initial recording saw 48 throttled cgroup periods and 560/1066 CPU ticks marked as stolen.
The repeat recording saw 29 throttled cgroup periods and 508/924 CPU ticks marked as stolen.
Both recordings show that sharing the encoding reduced listener work
for large groups. They provide weak evidence about the relative cost of a single
admission, a small immediate callback or a latency tail.

Peak input reservations matched between releases in every case. The
dense 64-reader case held 49,200 bytes, and all eight shared jobs held
65,920 bytes. All runs ended with no pending worker inputs. These
limits cover the compact job data. They exclude the parsed request,
temporary encoding, socket buffers and active worker memory.
The repeat recording showed median server peak growth for the 64-reader array of 12.28 and 11.65 MiB.
This subtracts pre-warmup resident memory from the process peak.
The process high-water mark cannot identify individual allocations.

## Reproduce

Both releases used Blood 0.0.25, store vintage `e480e909`. Build the
baseline from `a87c43818113cd18d7b97440192895eeb635c691` and the new
binary from `4d8c20753fc646b66dbb752d13cff82c120ac527`. Use separate
checkouts or save the baseline outside the build directory. The raw
files include both binary hashes.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
# In the baseline checkout
taskset -c 1 blood build publisher_chat.main --frozen --release -o build/publisher-rotating
# In the revised checkout after copying the baseline binary into build/
taskset -c 1 blood build publisher_chat.main --frozen --release -o build/publisher-compact
taskset -c 1 python3 tests/cluster/inbox_encoding.py build/publisher-compact \
  --baseline build/publisher-rotating --rounds 4 --samples 16 >build/inbox-encoding.json
python3 tests/cluster/inbox_encoding.py --check build/inbox-encoding.json
taskset -c 1 blood test pkg/channels/workers -k compact --frozen --engine native
taskset -c 1 blood test pkg/channels -k 'compact inbox' --frozen --engine native
```
