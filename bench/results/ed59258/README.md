# Private group delivery over multiple socket turns

The local [publisher](../../../pkg/channels/publisher/#limiting-private-callbacks-per-turn)
normally runs every private callback selected by a notification before
checking another socket. A single owner turn can take up to 16 commands
by default. With 64 recipients on each command this allows 1,024 callbacks.

The new visit budget is optional. At eight visits, the
[native workload](../../../pkg/channels/publisher/group_delivery_tests.blood)
took exactly 128 turns to apply those same 16 commands and 1,024 callbacks.
The test also checks that a timer gets a turn and that a timed-out call
behind the notification cannot consume the next caller's reply. A visit
bound limits work between other socket operations. Each callback still
runs synchronously and needs to return promptly.

A 32-visit budget put the guest heartbeat median under 0.5 ms in both
64-panel burst comparisons, down from over 1.1 ms on the default.
Getting all 512 updates to the client took about 20% longer at the
median. Listener CPU per update rose from 250 to 368 µs in the third
run, with wide variation. Eight visits gave inconsistent heartbeat
results and higher completion times. The default stays unchanged.
Measure with representative callbacks before selecting a visit limit.

## Eight simultaneous producers

Each sample starts eight posts on separate persistent HTTP connections,
then requests a heartbeat on a guest WebSocket. The client reads the
heartbeat reply, all eight HTTP responses and then every panel update.
One burst with 64 panels therefore produces 512 private updates.
The [driver](../../../tests/cluster/group_bench.py) checks all admission
tickets, panel versions, receipts and queue occupancy. It does not force
a particular ordering between the guest and the producers.

| Run | Panels | Visits | Listener CPU per POST µs | Heartbeat median / p95 µs | Heartbeat run medians µs | All updates median / p95 µs | All update run medians µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 64 | Earlier | 307.5 | 1,173.3 / 20,506.3 | 1,105–1,327 | 5,943.8 / 29,762.4 | 5,569–7,450 |
| First | 64 | Default | 438.0 | 1,179.9 / 9,830.9 | 1,081–1,581 | 7,006.5 / 45,789.5 | 5,743–22,164 |
| First | 64 | 8 | 777.9 | 1,744.6 / 11,897.1 | 436–3,160 | 10,685.0 / 54,924.8 | 7,126–32,785 |
| Second | 1 | Earlier | 45.0 | 263.6 / 423.5 | 241–297 | 1,320.8 / 2,221.3 | 1,196–1,442 |
| Second | 1 | Default | 36.0 | 270.6 / 506.2 | 255–274 | 1,420.1 / 2,216.6 | 1,189–1,663 |
| Second | 1 | 8 | 35.4 | 267.7 / 509.8 | 248–276 | 1,339.2 / 2,395.2 | 1,177–1,468 |
| Second | 1 | 32 | 37.3 | 282.8 / 484.8 | 258–307 | 1,356.8 / 2,249.6 | 1,244–1,417 |
| Second | 64 | Earlier | 202.2 | 1,101.9 / 1,796.0 | 1,078–1,120 | 5,203.2 / 26,557.6 | 4,782–5,392 |
| Second | 64 | Default | 320.7 | 1,171.2 / 8,460.8 | 1,104–1,243 | 5,431.1 / 30,903.4 | 5,268–5,855 |
| Second | 64 | 8 | 475.6 | 927.5 / 6,709.6 | 428–1,655 | 7,027.8 / 31,238.7 | 6,672–7,660 |
| Second | 64 | 32 | 316.7 | 463.8 / 2,649.3 | 405–491 | 6,534.9 / 26,892.1 | 6,112–6,985 |
| Third | 64 | Earlier | 268.6 | 1,125.6 / 4,654.3 | 1,009–1,221 | 5,722.9 / 27,639.0 | 5,312–6,267 |
| Third | 64 | Default | 249.8 | 1,135.8 / 4,093.2 | 1,044–1,223 | 5,485.7 / 25,108.5 | 5,078–5,912 |
| Third | 64 | 32 | 368.3 | 449.6 / 2,974.6 | 380–1,025 | 6,568.3 / 28,233.6 | 6,311–7,628 |

## One producer

One HTTP request starts each update. These samples have no guest
heartbeat. The single-panel case includes the cost of the optional
queue accounting even when no second turn is needed.

| Run | Panels | Visits | Listener CPU per POST µs | All updates median / p95 µs | All update run medians µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 64 | Earlier | 582.1 | 1,266.5 / 2,568.3 | 1,222–1,320 |
| First | 64 | Default | 398.1 | 1,285.7 / 1,890.3 | 1,204–1,339 |
| First | 64 | 8 | 493.0 | 1,328.4 / 2,919.5 | 1,238–1,538 |
| Second | 1 | Earlier | 81.0 | 261.2 / 509.5 | 246–287 |
| Second | 1 | Default | 82.5 | 283.3 / 532.3 | 224–319 |
| Second | 1 | 8 | 74.4 | 265.2 / 526.8 | 221–305 |
| Second | 1 | 32 | 78.0 | 270.5 / 517.1 | 209–317 |
| Second | 64 | Earlier | 426.2 | 1,261.3 / 2,100.6 | 1,160–1,329 |
| Second | 64 | Default | 733.1 | 1,355.3 / 5,649.3 | 1,167–1,915 |
| Second | 64 | 8 | 526.3 | 1,373.7 / 3,855.6 | 1,267–1,496 |
| Second | 64 | 32 | 693.6 | 1,310.0 / 6,457.3 | 1,199–1,995 |

The first two runs used one and 64 panels. The first compared the earlier
release, current default and eight visits. The second added 32 visits.
The third checked the 32-visit result with 64 panels and both controls.
The tables include both panel sizes for the second run and every
64-panel comparison. The earlier server is `317dcb07`, and the current
release is `ed59258`. Each notification contained a private JSON field
of 32 ASCII bytes. Each output carried only the panel's current version.

Each setting used four fresh listeners in runs one and two, then six
in run three, with the order reversed on alternating rounds. Every
listener got 12 warm-up operations before 100 single requests or 48
bursts. Medians pool samples from the same setting. p95 is the
nearest-rank 95th percentile. Ranges cover per-round medians. Listener
CPU is the average of the Linux main thread's scheduler time per POST,
excluding the HTTP workers and client. The single-panel burst includes
a guest heartbeat. Its values are a check on overhead for small groups.

The Linux server and driver shared CPU 1 with a four-core group quota
and other builds on the host. Wall times include socket writes, reads
and sequential client decoding. CPU contention was high and p95 varied
widely. In particular, the first burst run lost 434 of 1,420 CPU 1 ticks
to steal time. The other two lost 166 of 1,338 and 163 of 1,208 ticks.
The control group recorded throttling in 142 of 142, 135 of 137 and
122 of 122 periods respectively. These counters cover all workloads in
the control group. Treat these results as workload examples, with no
conclusion about small differences between releases.

| Run | Raw samples | Host counters |
| --- | --- | --- |
| First | [Single](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/first-1.jsonl), [burst](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/first-8.jsonl) | [First](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/first-host.json) |
| Second | [Single](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/second-1.jsonl), [burst](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/second-8.jsonl) | [Second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/second-host.json) |
| Third | [Burst](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/third-8.jsonl) | [Third](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/third-host.json) |

## Memory

The [warmed owner fixture](../../../examples/publisher_chat/bench_notify.blood)
checked a 32 KiB binary and 64 recipients. Transferring the payload in
one pass and advancing it eight recipients at a time both used one
32,776-byte heap allocation, including creation of the input. Borrowing a
new payload used two allocations and 65,552 bytes. See [the counters](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/ed59258/owner.json)
and [allocation checks](../../../tests/cluster/group_allocations.py).
These values exclude the publisher queue, socket output and registration.
A separate [queue test](../../../pkg/channels/publisher/group_delivery_tests.blood)
checks that parking a 60,000-byte binary across eight turns allocates
less than another copy of its payload.

A private membership stores one additional 64-bit registration counter.
A partial command keeps one bounded list of selected membership IDs
and one prepared payload until completion or cancellation. The queue
keeps charging its original slot and encoded size during this interval.
That can increase refusals for later producers.

## Reproduce

Blood 0.0.25, store vintage `e480e909` on Linux x86-64.
Build the earlier server at `317dcb07` and the new one at
`ed59258279c8737dade29c4beb9885231500e4f9`. Use the driver and allocation fixture from the checkout containing this report. The earlier server ignores
the new environment variable. Use separate checkouts and a shared
output directory for the binaries.

```sh
export BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 1 blood build publisher_chat.main --release --frozen -o /tmp/publisher-before
# Repeat that command in the newer checkout with -o /tmp/publisher-after.
for burst in 1 8
do
    samples=100
    if [ "$burst" = 8 ]
    then
        samples=48
    fi
    taskset -c 1 python3 tests/cluster/group_bench.py /tmp/publisher-after \
        --baseline /tmp/publisher-before --notify-batch 0 8 32 \
        --panels 1 64 --bytes 32 --rounds 4 --burst "$burst" --samples "$samples"
done
# Omit 32 from --notify-batch for the first run. Repeat the burst for the third.
taskset -c 1 python3 tests/cluster/group_bench.py /tmp/publisher-after \
    --baseline /tmp/publisher-before --notify-batch 0 32 --panels 64 \
    --bytes 32 --rounds 6 --burst 8 --samples 48
taskset -c 1 blood bench examples/publisher_chat -k notify_ --frozen \
    --samples 3 --warmup-ms 1 --min-ms 1 --json > /tmp/notify.json
python3 tests/cluster/group_allocations.py /tmp/notify.json
```
