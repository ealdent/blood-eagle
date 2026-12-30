# Conditional writes, channel state and rendering

A second writer let an unrelated book save while a transaction held a row lock. It also uses an extra PostgreSQL connection and allows independent writes to complete out of order. Common Shelf keeps one writer by default. Use an explicit transaction for changes that have to commit together.

Blood 0.0.24 on Linux, Xeon Platinum 8573C, four CPU quota. The Python clients, Blood servers and disposable PostgreSQL 17.12 cluster shared the host. Other Blood builds were paused for the database measurements. The local latency numbers include client scheduling. The separate Blood microbenchmarks ran with competing builds, so the comparisons below use allocation counts.

## One locked row and one independent edit

The [driver](../../../tests/library/writers.py) starts two application processes with the same release executable at 6e4d328. They have the same two HTTP workers for writes, eight write admissions and two independent read owners. One process has a single database writer. The other has two. Both use local TCP to talk to the same database.

The client creates two books. Another transaction locks the first. The driver starts a conditional PATCH and waits for PostgreSQL to report a lock wait. A second client starts its timer and patches the other book. The driver holds the lock for another 120 ms, confirms the first request is still pending and releases the lock. It checks both responses and reads both books back with their new values and versions. The second edit must finish before release to count as independent progress.

Each run warms up both servers once and alternates their order over 20 paired observations. These are pooled samples from [run one](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/paired-1.json), [two](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/paired-2.json) and [three](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/paired-3.json). The p95 uses the nearest rank.

| Writers | Finished before release | Median interval before release | Median PATCH | p95 | Max |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0 / 60 | 120.29 ms | 123.984 ms | 156.537 ms | 200.802 ms |
| 2 | 60 / 60 | 120.31 ms | 2.586 ms | 7.266 ms | 18.937 ms |

One writer serializes mutations even when a different row is free. With two, one task waits for the lock while the other takes the next command. Multiple blocked writes can still occupy both tasks. A second connection alone gives no per-book fairness. The [integration suite](../../../tests/library/postgres.py) also exercises concurrent edits to the same row and different application processes.

## Independent edits with no induced wait

Each of one, two or six clients gets a separate book and a persistent HTTP connection. It warms up with ten checked updates and waits at a barrier. It then sends 200 PATCH requests in sequence, each with the previous version in `If-Match`. The [driver](../../../tests/library/write_load.py) checks every reply, including the ETag and full JSON body. It reads the final versions back after timing. Throughput divides the number of responses by the interval from the first client start to the last finish. Latencies include client encoding and verification.

[Six rounds](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/unlocked.json) reverse both the client order and which server runs first in each pair. Values are medians of the six rates and six within-run percentiles. There were 21,600 timed updates, excluding warmups.

| Clients | Writers | Updates/s | Median / p95 / p99 µs |
| ---: | ---: | ---: | ---: |
| 1 | 1 | 779 | 1,165 / 1,882 / 3,364 |
| 1 | 2 | 798 | 1,131 / 1,839 / 2,806 |
| 2 | 1 | 1,109 | 1,504 / 2,523 / 4,731 |
| 2 | 2 | 1,186 | 1,533 / 2,313 / 2,862 |
| 6 | 1 | 1,424 | 3,934 / 5,723 / 8,078 |
| 6 | 2 | 1,460 | 3,743 / 5,930 / 8,476 |

The differences in median rate were small compared with the effect of blocking one writer. At six clients the second writer had a higher p95 and p99. Six short rounds on one machine cannot establish that the small throughput differences will persist. Clients, local storage and WAL flushes all contribute. Measure the database and request mix you plan to use.

## Allocations per operation

The [initial channel fixtures](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/assign-origin.json) and [revised implementation](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/assign-budgets.json) exercise the same event inputs. The revisions are 4fe7444 and 1968e21. Synchronous callbacks can borrow state for the duration of an event. Updating membership state still needs owned data.

| Work | Before, allocations / bytes | After, allocations / bytes |
| --- | ---: | ---: |
| Carry a 1 KiB socket assignment, v1 or v2 | 2 / 1,680 | 1 / 136 |
| Read membership state | 6 / 472 | 1 / 136 |
| Replace membership state | 11 / 808 | 6 / 472 |

The [server callback baseline](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/cast-alloc-origin.json) at c7e0ebf includes the new callback fixtures from 1466a9b. Reading two membership fields and a 1 KiB assignment in a call, a cast or a private message took 6 allocations and 1,880 bytes. [Borrowing the fields](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/cast-alloc-new.json) eliminated all six in these synchronous handlers. This excludes enqueueing, transmission and application work that retains a copy.

Draining the same broadcast for 16 recipients still takes one shared encoding per JSON version. One version uses 1 allocation and 1,544 bytes, both versions use 2 and 3,088 bytes. Owning a separate frame per client uses 16 and 24,704 bytes. These figures cover encoding and draining only. Each client still receives its own bytes.

The [controller cases](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/group.json) compare the same six form pairs. Parsing and selecting a title uses 2 allocations and 592 bytes. Building the nested book object, scrubbing blank fields and selecting its title takes 26 and 3,744 bytes. Choose the scalar path for a single field. The separate `controller_form_fields` fixture has fewer inputs.

[Field log](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/phx-combined-bench.json) at 0c070a4 combines a changed component and a stream. Encoding directly uses 11 allocations and 6,526 bytes. Retaining an editable update takes 48 and 13,454 bytes. The three-file external uploader fell from [94 and 9,694](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/phx-external-compare.json) to 58 and 6,278 by moving final grants and staging only the new file. An ordinary component upload uses 49 and 3,948. The asynchronous tally round trip fell from [167 and 61,784](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/6284087/phx-async-tally.json) to 107 and 50,068.5.

In the [follow-up at a8b9347](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/1968e21/phx-fields-template.json), a compiled four-field layout reuses literal offsets. Rendering takes 1 allocation and 200 bytes, down from 2 and 264. Keeping field boundaries for a sparse LiveView update takes 2 and 264. Recompiling for each render rose from 9 and 1,184 to 10 and 1,248. Reuse the layout to benefit.

## Reproduce

From the repository root, use Blood 0.0.24 and an unprivileged account with PostgreSQL tools in PATH or `PG_BINDIR`. The drivers use fresh temporary clusters. Use the application revision above for the measured binary and keep the current test drivers. The saved samples share one executable hash, which [summarize.py](summarize.py) checks.

```sh
mkdir -p build
blood pkg fetch --frozen
blood build library.main -o build/library
export BLOOD_THREADS=4
for run in 1 2 3; do
  python3 tests/library/writers.py build/library --rounds 20 --hold-ms 120 > "build/paired-$run.json"
done
python3 tests/library/write_load.py build/library --rounds 6 --count 200 > build/unlocked.json

BLOOD_RT_LOCKDEP=strict blood bench bench/layers --samples 3 --warmup-ms 1 --min-ms 1 --json > build/layers.json
python3 tests/chat/allocations.py build/layers.json
blood bench bench/layers -k controller_form --samples 15 --min-ms 100 --json > build/group.json
blood bench examples/pulse/phoenix --samples 15 --min-ms 100 --json > build/fields.json

# Analyze the archived samples
python3 bench/raw.py fetch
python3 bench/results/1968e21/summarize.py
```

The saved socket and controller runs used focused copies of the layer fixtures with their package dependencies. The commands above run them in place. The three short channel samples are allocation checks. The longer controller and LiveView runs use 15 samples per case.
