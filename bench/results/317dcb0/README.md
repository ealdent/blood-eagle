# Updating one pending channel reminder

An HTTP producer can replace a pending private inbox event and move
its deadline at once. The previous reminder remains queued if an update
cannot fit. The [one-slot example](../../../examples/publisher_chat/#replace-one-reminder)
also needs only one authenticated HTTP request for each change.

| Producer operation | Median µs | Range of run medians µs | Server CPU µs |
| --- | ---: | ---: | ---: |
| Cancel then add, two requests | 333.9 | 305.5–399.8 | 134.2 |
| Replace, one request | 156.6 | 145.2–176.8 | 61.0 |

The [driver](../../../tests/cluster/timer_update.py) used one persistent
HTTP connection and a separate WebSocket subscriber. Each run began
with a single 60-second reminder. After 20 warm-up changes it measured
250 updates to that reminder. The driver timed each complete operation
through its last HTTP reply. Each run ended with one short replacement
outside the timed section. The subscriber received only that final state.
Peak queue depth stayed at one.

Each setting used four fresh servers, alternating which ran first in each
pair. The table shows the median of each run's median latency and the
median of per-run CPU averages summed over the same server threads.
The raw results include every interval and final timer counters.
Cancellation followed by admission worked in these uncontended runs.
The [competing producer test](../../../tests/cluster/publisher.py) and
[native tests](../../../pkg/channels/publisher/replacement_tests.blood)
check that only one producer can use the original ticket, even with
no spare slot. A failed size or ownership check leaves it usable.

This measures an application operation including the saved HTTP round
trip. The difference cannot be attributed to the timer heap alone.
The Linux run pinned the server and client to CPU 1, which showed
6 steal ticks out of 104. The shared control group
reported throttling in 11 of 11 periods.
Use [the raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/317dcb0/updates.json) to check the range on this host.

## Reproduce

Blood 0.0.25, store vintage `e480e909`, at `317dcb07d3fd3558ca5f741a8474425f7ce2f6a7`.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 1 blood build publisher_chat.main --release --frozen -o build/publisher-replace
taskset -c 1 python3 tests/cluster/timer_update.py build/publisher-replace > build/updates.json
python3 tests/cluster/timer_update.py --check build/updates.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 tests/cluster/timer_update.py --check bench/results/317dcb0/updates.json
```
