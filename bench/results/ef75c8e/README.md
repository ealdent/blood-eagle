# Keeping an unrelated channel responsive

The [loopback comparison](../../../tests/chat/topic_bench.py) runs the
same release server twice per pair. Two workers handle channel lookups
and up to four jobs can be pending. A one-job limit per socket is always
active. Two WebSocket clients ask for independent 250 ms lookups in
`room:books`. A third client asks for an immediate lookup in `room:quiet`.

At zero, both workers can serve the first room. The third client waits
behind that work. At one, the second reader gets a correlated `busy`
reply before the third client submits its request. That leaves a worker
available. Over 16 waves the price was 16 refused lookups. Every lookup
in the other room succeeded. The cap does not reserve a worker against
several busy rooms or promise a latency bound.

| Per topic | Completed | Refused | Other room median ms | Range ms | Idle median µs | Range of idle medians µs | Idle server CPU µs |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 48 | 0 | 248.658 | 231.753–249.577 | 112.3 | 89.1–122.0 | 89.7 |
| 1 | 32 | 16 | 0.349 | 0.181–0.952 | 91.5 | 73.8–127.8 | 89.9 |

Each setting ran four times in alternating order, with a fresh server
each time. Each run began with 12 warm-up and 200 timed idle lookups,
followed by four waves. The idle time and summed server thread CPU
columns are medians of the four per-run statistics. Idle CPU is the
elapsed scheduler time of all stable server threads per request.
The other-room timer starts after observing two active callbacks or
a refusal with one active callback. It ends on that user's reply.
Completion and refusal counts cover the waves alone. The checker
recomputes the latency summaries and verifies admission and cleanup
counters without imposing an absolute time threshold.

The Linux run pinned the client and server to CPU 1. During this run that CPU
reported 37 steal ticks out of 878 total, with 84 new throttle
periods in the shared control group. Other builds ran on the host.
The idle latency ranges overlap and do not establish a speedup. The
[native tests](../../../pkg/channels/workers/topic_tests.blood) also
check that additional readers of an active topic require no extra
allocations for the shared name.

## Reproduce

Blood 0.0.25, store vintage `e480e909`, at `ef75c8e28a9d6a84aacf0964db6175ab112bd681`.
Use [the raw comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ef75c8e/topics.json) or build and rerun on Linux.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 1 blood build worker_chat.main --release --frozen -o build/worker-topics
taskset -c 1 python3 tests/chat/topic_bench.py build/worker-topics > build/topic-comparison.json
python3 tests/chat/topic_bench.py --check build/topic-comparison.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 tests/chat/topic_bench.py --check bench/results/ef75c8e/topics.json
```
