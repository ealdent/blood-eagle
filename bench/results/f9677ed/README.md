# Ordered inbox work and an independent socket

An HTTP producer posts one private notification. The socket owner can
process each panel refresh itself or hand the selected callbacks to two
bounded workers. The [application](../../../examples/publisher_chat/inbox_work.blood)
uses the same channel actions in both modes. Selected client state reads
and server messages share the membership queue.

With eight panels and 10 ms of simulated I/O per panel, the median
independent heartbeat took **79.57 ms on the owner and 0.24 ms with
workers**. All updates reached the driver in 82.55 and 42.09 ms
respectively. For immediate callbacks the worker handoff cost more.
Eight immediate updates took 0.49 ms directly and 1.03 ms with workers.
The example keeps synchronous handlers as its default.

## Measurements

This [release workload](../../../tests/cluster/inbox_work_bench.py)
uses one persistent HTTP connection and a separate WebSocket for each
panel and the idle observer. The producer writes its request and the
observer sends a heartbeat before anyone reads the HTTP response.
The observer's own elapsed time starts as it sends that heartbeat.
With an artificial wait, the driver sleeps 2 ms after writing the
request to aim for a callback in progress. Scheduling and routing
can still race. The driver verifies each HTTP ticket and every
panel's private version.

Each row pools four independent runs of 32 timed operations after
four warmups. Each run uses a fresh server. The order of the two modes
alternates between runs. The 95th percentile uses nearest rank.
All timings below are microseconds per publication. CPU columns are
medians of per-run server thread measurements.

| Panels | Delay per panel, ms | Workers | Heartbeat median | Heartbeat p95 | All panels median | All panels p95 | Owner CPU | Server CPU |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0 | 0 | 84.3 | 261.8 | 379.2 | 659.9 | 100.8 | 122.9 |
| 1 | 0 | 2 | 135.3 | 375.3 | 556.7 | 965.7 | 142.9 | 248.0 |
| 8 | 0 | 0 | 94.5 | 272.4 | 486.4 | 921.0 | 131.7 | 155.5 |
| 8 | 0 | 2 | 249.6 | 797.5 | 1,029.6 | 1,731.8 | 309.3 | 635.4 |
| 8 | 10 | 0 | 79,565.7 | 96,167.8 | 82,549.1 | 106,384.3 | 2,628.7 | 2,781.8 |
| 8 | 10 | 2 | 241.7 | 2,483.9 | 42,091.4 | 62,362.8 | 2,015.6 | — |

The four delayed heartbeat medians ranged from 79.54 to 79.58 ms
directly and 0.23 to 0.26 ms with workers. The observed median wait
between writing the notification and sending the heartbeat was 2.13 ms
in each mode. Scheduling stretched individual waits to 7.50 ms.

The all-panels timer starts before the HTTP write and ends after the
driver has read the heartbeat, the HTTP response and all panel pushes.
It includes client work and any deliberate probe delay. The driver starts
the next operation only after finishing these checks. This is a
closed-loop latency comparison. The wait simulates external I/O. It
does not exercise a database or a CPU-bound application.

The [raw rows](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f9677ed/inbox-paired.json) store request write time, delay
before the probe, heartbeat round trip and total time in nanoseconds.
Linux scheduler counters cover the listener thread and the sum across
all server threads whose membership stayed stable. Only one of the four
delayed worker runs had a stable thread list. That run measured 4,189 µs
of server CPU per publication. The table omits a total for that case.
The driver and server shared CPU 1 on x86-64 Linux with a four-core
quota. Other builds ran on the machine. Timed segments observed
56 steal ticks out of 1,755 CPU ticks and one throttled control group
period. Small changes in the fast cases can be sensitive to contention.

## Input pressure

Four additional trials used eight WebSocket readers and two workers
with a 140 ms test wait. Two 10 KiB notifications and one tiny notification
made 24 offers. Nine large jobs fit before the 96 KiB shared input cap
refused seven. Three small jobs filled the 12-job topic quota, which
refused another five. Each trial held two active and ten other jobs,
charged 92,718 input bytes and completed all 12 accepted callbacks.
Every reader got at least one update. All credits returned to zero.

Linux resident memory rose by 376–444 KiB between setup and the occupied
snapshot. This includes HTTP requests, queues, tasks and runtime buffers.
The input byte budget covers compact event data and addressing fields.
It doesn't cap process memory. The resident measurement after draining
was higher than the occupied snapshot in each trial. The driver checks
actual delivery and explicit worker credits independently.

## Existing event queues

The [existing event stress test](../../../tests/chat/worker_memory.py)
holds one callback, queues 48 frames of 24,077 bytes each, checks that a
heartbeat on that connection works, then leaves the channel. Each waiting frame
carries 12,000 zeroes. The compact queue accounted for 1,155,375 bytes
on every run. Each leave cancelled all 49 reservations and returned
the input counter to zero.

| Release | Decoded resident increase, MiB | Compact resident increase, MiB |
| --- | ---: | ---: |
| [Before inbox workers](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f9677ed/work-before-memory.json) | 33.34, 33.88 | 3.12, 3.03 |
| [With inbox support installed](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f9677ed/work-after-memory.json) | 34.12, 33.21 | 3.21, 3.20 |

These are fresh server processes on the regular client event path. The
two runs per setting show the same large cost difference between retaining
decoded values and compact data. This small resident-memory sample cannot
establish a change in per-event overhead.

The baseline worker binary had SHA-256
`e2b9185f7211b5737df9413293c9e065688d09bfbe3406ff7961a2ccf1c82fb4`.
The second was
`7a18db14a7f228399a96e35b4a28ce26b803dfa13769546a1971a7bd3fa11fde`.
The publisher binary hash is in the raw comparison.

## Reproduce

These measurements used Blood 0.0.25, store vintage `e480e909`. The local
implementation revision was `f9677edd9e4cf25b34e38a43e084c3873de73e93`.
For the baseline, put a second checkout from immediately before the
inbox worker change at `../blood-eagle-before`. Its local revision was
`b359ddb78d14b6e05e4d04719d0f1623b1f4d68d`. Integration can change
the commit IDs.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
out="$PWD/build/work-before-origin"
(cd ../blood-eagle-before && taskset -c 1 blood build worker_chat.main --release --frozen -o "$out")
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-work-next
taskset -c 1 blood build worker_chat.main --release --frozen -o build/work-after-origin
taskset -c 1 python3 tests/cluster/inbox_work.py build/publisher-work-next --browser
taskset -c 1 python3 tests/cluster/inbox_work_bench.py build/publisher-work-next \
  --rounds 4 --samples 32 >build/inbox-paired.json
python3 tests/cluster/inbox_work_bench.py --check build/inbox-paired.json
taskset -c 1 python3 tests/chat/worker_memory.py build/work-before-origin --rounds 2
taskset -c 1 python3 tests/chat/worker_memory.py build/work-after-origin --rounds 2
```

The Chromium client check uses the [publisher example setup](../../../examples/publisher_chat/).
Only the optional browser assertion needs the test client dependencies.
