# Cleaning up failed long polls

With 1,023 other sessions open, the indexed listener took **70 µs of
main-thread CPU per overflow**, down from 140 µs. Its median round trip
was lower in all eight pairs at that size. With only 64 idle sessions
median CPU was higher in the indexed runs. This change also fixes a
failure that left a session occupied until timeout.

When a full mailbox closes, its Presence departure can fill another
mailbox. The [regression test](../../../tests/chat/poll_sessions.py)
fills both, forces the first overflow in either order and checks that
both slots are available again. The [listener](../../../pkg/channels/socket/sessions.blood)
tracks the affected peers and session deadlines directly. It collects
another batch when a retirement causes more failures.

## Optimized Blood 0.0.25 results

The [paired driver](../../../tests/chat/compare_sessions.py) alternates
the two executables from `52a32c5` and `a9f8ba0`. Each process opens
its bystanders, then creates one new session per trial and queues 128
heartbeat replies. It times the next heartbeat through the protocol's
overflow response (500), checks that the next poll returns 410, and
checks every bystander at the end. This is an isolated overflow.
The cascading Presence case runs separately before timing.

Eight pairs, four sizes, two modes and 100 timed overflows per run
give 6,400 measured round trips after 12 warmups per process.
Each CPU value is the median across eight per-run means from Linux
`/proc/PID/schedstat`. It covers the listener thread only. Latency
columns are medians across runs of each run's median or p95.

| Other sessions | CPU µs before / indexed | CPU lower in pairs | Round trip µs before / indexed | p95 ms before / indexed |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 93.93 / 89.49 | 3/8 | 335.12 / 305.12 | 7.94 / 8.03 |
| 64 | 78.28 / 89.91 | 4/8 | 257.21 / 264.72 | 7.07 / 8.65 |
| 512 | 92.62 / 70.88 | 6/8 | 302.86 / 245.94 | 7.39 / 6.90 |
| 1,023 | 140.29 / 70.09 | 7/8 | 400.47 / 233.82 | 7.23 / 4.24 |

The driver and server shared CPUs 3 and 4 on a host also running
compilers. The tail includes scheduling delay. [Raw optimized runs](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a9f8ba0/sessions-release.json)
include all elapsed times and executable digests. A separate earlier
[development run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a9f8ba0/sessions-dev.json) used six pairs with a different
schedule, alternating executables across whole size sweeps. At 1,023
idle sessions median main-thread CPU fell from 464 to 287 µs while
median wall time increased from 2.18 to 2.98 ms. Keep these builds
separate when interpreting the results.

## Reproduce

Run from the repository root with the pinned Blood compiler on Linux.
Both optimized builds used the same [workspace](workspace.blood.in)
and [lockfile](package.lock.in). Use CPUs available on your host.

```sh
set -eu
export BLOOD_THREADS=2
b=bench/results/a9f8ba0
for v in 52a32c5 a9f8ba0; do
    target=build/polls/$v
    mkdir -p "$target"
    git archive "$v" pkg/channels pkg/pubsub pkg/presence examples/chat | tar -x -C "$target"
    cp "$b/workspace.blood.in" "$target/workspace.blood"
    cp "$b/package.lock.in" "$target/package.lock"
    (cd "$target" && blood pkg fetch --frozen && blood build chat.main -o ./chat --frozen)
done
taskset -c 3,4 python3 tests/chat/compare_sessions.py \
    --before build/polls/52a32c5/chat --indexed build/polls/a9f8ba0/chat \
    --pairs 8 --overflows 100 --output build/sessions.json
python3 tests/chat/compare_sessions.py --check build/sessions.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 tests/chat/compare_sessions.py --check "$b/sessions-release.json"
python3 tests/chat/compare_sessions.py --check "$b/sessions-dev.json"
```
