# Vitals counters after registration

All eight [completion paths](../../layers/vitals.blood) used zero
measured heap allocations and zero buffer copies across **577,536**
timed iterations. The [allocation checks](../../allocations.py)
enforce both limits. These measurements exclude the meter and event
setup and any rendering of snapshots or exports.

Each operation starts a request and finishes it with status 200. The
[optional failure counters](../../../pkg/vitals/#separate-failure-causes-from-response-codes)
record a fallback status of 404 independently of the final status.
The driver visits 128 labels across four methods, except in the single
label and aggregate cases.

| Suffix after `complete_` | What the meter does | Timed iterations |
| --- | --- | ---: |
| `aggregate` | No route labels | 48,128 |
| `label_1` | One registered label | 48,128 |
| `label_128` | 128 registered labels | 48,128 |
| `label_full` | 16 slots for 128 labels, overflow counted without a label | 48,128 |
| `active_128` | Tracks active requests by route | 48,128 |
| `watch_128` | Failure counting enabled with no reported cause | 192,512 |
| `cause_128` | Records a reported fallback | 48,128 |
| `ignore_128` | Receives the same fallback with counting off | 96,256 |

The [raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/4a0e5e9/completions.json) came from Blood 0.0.25 with one
runtime thread on a shared Linux build host. Scheduling dominated
several samples. Use this run for allocation counts only.

To reproduce the filter from the repository root, use the driver at
`4a0e5e96`. The recorded run compiled the driver and its four local
dependencies in a smaller workspace with identical Blood sources.

```sh
BLOOD_THREADS=1 blood bench bench/layers/vitals.blood -k bench_complete_ \
  --frozen --samples 47 --min-ms 225 --warmup-ms 80 --json
```
