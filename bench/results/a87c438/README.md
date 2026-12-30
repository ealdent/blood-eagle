# Private group admission under pressure

The [release test](../../../tests/cluster/inbox_rotation.py) puts four
WebSockets and four long-poll sessions into one private group in
alternating order. Each reader has its own channel state. Eight
notifications carry 48 KiB of synthetic string data each. Once event and
addressing bytes are included, one recipient fits in the example's
96 KiB worker input allowance. A second recipient would exceed it.
The test waits for a full drain between publications.

| Group order | Visits per turn | Visible counts, in join order | Accepted | Refused |
| --- | ---: | --- | ---: | ---: |
| Membership | All | 8, 0, 0, 0, 0, 0, 0, 0 | 8 | 56 |
| Membership | 2 | 8, 0, 0, 0, 0, 0, 0, 0 | 8 | 56 |
| Rotating | All | 1, 1, 1, 1, 1, 1, 1, 1 | 8 | 56 |
| Rotating | 2 | 1, 1, 1, 1, 1, 1, 1, 1 | 8 | 56 |

Each accepted callback slept for 120 ms to keep its slot through all
four pages. The [recorded outcomes](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a87c438/inbox-rotation.json) show a peak
of one accepted job and 49,201 input bytes on all four runs. The test
reads each private refresh counter, then a heartbeat to delimit the
reader's output.

Moving the first visit shares opportunities under a recurring cap. It
doesn't add capacity or recover missed updates. A group with changing
membership or budgets can still miss some recipients. The default order
remains unchanged. Opt in for refreshes that read current state and can
tolerate missing intermediate events.

## Owner cost

The [owner fixture](../../../examples/publisher_chat/bench_notify.blood)
sets up one group of 64 panels. Each direct handler checks its topic and
reference, then returns an empty action. Each row covers 11 batches of
256 full group notifications. These timings include selection, dispatch
and membership checks. They exclude transport and worker scheduling.

| Order | Median µs per notification | Min–max µs | Warm allocations | Warm heap bytes |
| --- | ---: | ---: | ---: | ---: |
| Membership | 8.31 | 7.97–17.34 | 0 | 0 |
| Rotating | 8.71 | 7.96–10.29 | 0 | 0 |

The [native samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/a87c438/owner.json) overlap substantially. Other builds
shared the host, so the median difference does not establish a stable
cost. The warmed allocation result omits initial setup. Rotation can
retain one map key and position per active multi-member private group.
[Native tests](../../../pkg/channels/rotation_tests.blood) check
overlapping groups, departures during delivery and 256 successive
group names under a two-group limit.

## Reproduce

Blood 0.0.25, store vintage `e480e909`, isolated revision
`a87c43818113cd18d7b97440192895eeb635c691`. Client and server shared
CPU 1 on x86-64 Linux with a four-core quota.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
mkdir -p build
taskset -c 1 blood test pkg/channels -k rotating --frozen --engine native
taskset -c 1 blood build publisher_chat.main --frozen --release -o build/publisher-rotating
taskset -c 1 python3 tests/cluster/inbox_rotation.py build/publisher-rotating >build/inbox-rotation.json
python3 tests/cluster/inbox_rotation.py --check build/inbox-rotation.json
taskset -c 1 blood bench examples/publisher_chat -k notify_ --frozen \
  --samples 11 --warmup-ms 10 --min-ms 20 --json >build/rotate-owner.json
python3 tests/cluster/group_allocations.py build/rotate-owner.json
```
