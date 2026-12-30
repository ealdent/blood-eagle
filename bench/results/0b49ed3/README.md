# Memory and CPU cost of sharing the access log

A socket observer can now send connection and channel events to the same writer as HTTP request records. The first version reserved room for both kinds of data in each queue slot. The [current version](../../../pkg/telemetry/records.blood) uses a slot for one of three cases, an inline request, a request with a measured worker delay, or a socket signal. The distinction between no timing and a measured zero survives the round trip.

The default 256-entry queue again reserves **50,448 bytes** on this Linux x86-64 build. This saves 48 bytes per slot over the first socket version. A complete HTTP cycle still takes zero heap allocations. The [release test](cycle.blood.in) measured about **17 ns more CPU** per offer and removal compared with the original request-only version. We kept the compact layout because it removes the per-slot cost at all capacities, including a 3 MiB difference at 65,536 slots. Applications without a logger allocate no queue.

| Version | 256-entry creation, heap bytes | Allocations per creation | Allocations and copies per HTTP cycle | Median CPU ns per mixed HTTP cycle | Median wall ns per mixed HTTP cycle |
| --- | ---: | ---: | ---: | ---: | ---: |
| Request only, `c4559f9d` | 50,448 | 2 | 0 and 0 | 193.1 | 243.3 |
| Expanded, `b9520d95` | 62,736 | 2 | 0 and 0 | 192.0 | 246.0 |
| Compact, `0b49ed36` | 50,448 | 2 | 0 and 0 | 210.0 | 262.5 |

See the [three source revisions](samples/revisions), [raw samples](https://github.com/ealdent/blood-eagle-benchmarks/tree/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/0b49ed3/samples) and [release CPU measurements](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/0b49ed3/samples/cpu.json). The setup fetches no application dependencies. All variants use the [same benchmark functions](../../layers/telemetry.blood) from `0b49ed36` and one Blood runtime thread.

## Reproduce with Blood 0.0.25

From the repository root, run both commands on the same available CPU. Replace 3 with your CPU number.

```sh
taskset -c 3 bash bench/results/0b49ed3/run.sh
taskset -c 3 bash bench/results/0b49ed3/cpu.sh
```

The first command runs all six orderings, 33 samples per run. A cycle offers and immediately removes one HTTP record on the same thread in a 32-entry queue. The creation test separately opens and releases a 256-entry queue. Median cycle times across the six runs were 196.7, 211.5 and 264.8 ns for the three versions in table order. The median of the six p95 values was 326.3, 337.1 and 384.8 ns. The host was also compiling other applications. Even the unchanged parameter-filter median varied from 527.4 to 579.8 ns.

To separate scheduling delays, the second command builds release executables, warms each up, then runs all six orderings twice. Each invocation checks two million offers and removals in a 256-entry queue, alternating between an untimed request and a timed one. All 72 million measured cycles returned the expected request ID, worker timing and status. The [driver](cpu.py) counts child user and system CPU, including process startup and exit. CPU sample ranges overlap. The medians show the observed cost on this host and are unsuitable as a timing threshold.

Neither measurement includes writing to a sink or network I/O. The [generated server checks](../../../tests/generator/logging_test.py) exercise HTTP while the sink is blocked, closed readers, socket and long-poll events, privacy, and a graceful drain.
