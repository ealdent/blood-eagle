# Retaining a bounded set of job IDs

Blood 0.0.25 on Linux x86-64, framework revision.
Each iteration admits 16 new IDs, claims and completes their jobs, and
retires 16 terminal records. The full batch also checks rejection at
capacity and a retired replay. The sliding batch retains 16 newer jobs
and admits new work into the freed slots.

| Implementation | Iterations | Heap allocations per batch | Heap bytes per batch |
| --- | ---: | ---: | ---: |
| [Initial full batch](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f5b6191/retain-baseline.json) | 14,336 | 1 | 24 |
| [Full batch](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f5b6191/retention.json) | 3,584 | 0 | 0 |
| [Sliding batch](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/f5b6191/retention.json) | 3,584 | 0 | 0 |

The initial version of [retirement](../../../pkg/work/job.blood) used
`q.jobs.retain { id, _ => id > last }` after checking for live jobs.
[Blood's retain implementation](https://github.com/anomalyco/blood/blob/v0.0.25/std/map/table.blood#L343-L357)
records decisions before moving any entry. Its temporary storage scales
with retained jobs. The measured version reuses the existing table when
clearing it and removes a partial batch in descending slot order. The
validation pass still happens before any mutation. The [tests](../../../pkg/work/retention_tests.blood)
exercise overlapping newer jobs, blocked retirement and stale tickets.

Run the [benchmark](../../../examples/worker/queue_bench.blood) from the repository root.

```sh
blood bench examples/worker --frozen -k queue_retention --samples 7 --warmup-ms 25 --min-ms 25 --json
```

The counters describe steady-state heap use after warmup. Initial map
growth, callback payloads, scheduling and persistent queues are outside
the measurement. Concurrent compiler jobs caused large differences in
elapsed time between samples. Use these records only for allocations.
