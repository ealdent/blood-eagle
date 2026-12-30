# Returning work to a joined Pulse page

The [two paths](completion.blood) each flip the same counter and produce
one LiveSocket diff. One knows the current revision. The other selects the
counter, gives up its turn on the page and reacquires it with the captured
reference. That leaves the page available to receive events during a slow
calculation. [The queue tests](../../pkg/pulse/phoenix/completion_tests.blood)
show which result wins if a user edits or reconnects before it completes.

| Path | Allocations | Heap bytes | Buffer copies | Median µs | Maximum µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Immediate push | 15 | 3,024 | 0 | 2.36 | 3.01 |
| Capture and complete | 15 | 3,024 | 0 | 2.11 | 2.27 |

The [13 samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/completion-25.json) show no extra heap allocations for
capturing this counter and short owner key. The immediate path had a
faster best sample (1.56 µs versus 2.05 µs). Other builds shared the host
and batch sizes differed. The timings do not establish which is faster.

Setup opens and joins a single page outside the loop. Each step checks
the event name and the new value in its JSON body and adds its length
to the checksum. There is no worker, queue, network or browser in the
timed region. A larger selected input or owner key can cost more.

```sh
BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict blood bench bench/replay --frozen \
  -k page_tick_ --samples 13 --warmup-ms 20 --min-ms 50 --json
```

Recorded with Blood 0.0.25 on one Linux CPU.
