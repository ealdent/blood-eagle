# Process a complete upload early or wait for the group

An import that must succeed as a unit still needs a [group decision](../../pkg/pulse/upload_group.blood). An image inspector can [release a completed entry](../../pkg/pulse/upload_entry.blood) before the next file finishes. Early release reduces how much file data the server has to keep at once. It costs a decision and an ordered removal for each entry.

The first measurement also revealed a file-sized copy in [per-entry consumption](../../pkg/pulse/upload_entry.blood). The copy also appeared when the callback postponed a decision or ignored the content. Releasing a file directly and reading it through the older `consume` callback both avoided it. Keeping the values view in a local variable before indexing it eliminated the extra allocation. On Blood 0.0.25, assigning a single item from the temporary values view to a local of type `view Transfer` had copied its data. A [native test](../../pkg/pulse/upload_entry_tests.blood) puts a zero-allocation, zero-copy budget around a borrowing callback for both outcomes.

## How much data stays in memory

The [replay](consume.blood) admits three or 32 files of 2,048 bytes each. It submits every body in the original selection order. The final bytes arrive in that same order in both workloads.

- **Sequential** sends each body in a single chunk before starting the next transfer.
- **Mixed** sends 1,536 bytes from every file first. It then sends each 512-byte tail in order. Three quarters of the group are already buffered before any file can finish.

The group path keeps every body until the last file completes. The independent path releases each completed body immediately. The native test reads `Uploads.buffered()` after every final chunk and before retirement. At that point the independent path holds exactly one whole file plus the prefixes still pending. All runs check the same total bytes and end with no remaining reservation.

An arrow shows the original result followed by the result after fixing the copy. One number means both measurements agreed.

| Delivery | Decision | Files | Peak body bytes | Allocations | Heap bytes | Buffer copies | Median µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sequential | Atomic | 3 | 6,144 | 9 | 6,672 | 1 | 2.231 → 2.123 |
| Sequential | Independent | 3 | 2,048 | 12 → 9 | 12,840 → 6,672 | 4 → 1 | 3.388 → 2.843 |
| Sequential | Atomic | 32 | 65,536 | 38 | 70,448 | 1 | 21.984 → 22.189 |
| Sequential | Independent | 32 | 2,048 | 70 → 38 | 136,240 → 70,448 | 33 → 1 | 40.717 → 37.173 |
| Mixed | Atomic | 3 | 6,144 | 12 | 14,376 | 1 | 2.931 → 2.880 |
| Mixed | Independent | 3 | 5,120 | 15 → 12 | 20,544 → 14,376 | 4 → 1 | 4.287 → 3.612 |
| Mixed | Atomic | 32 | 65,536 | 70 | 152,624 | 1 | 38.356 → 38.039 |
| Mixed | Independent | 32 | 49,664 | 102 → 70 | 218,416 → 152,624 | 33 → 1 | 61.142 → 55.361 |

Peak body bytes count only logical payload currently retained. Allocated heap bytes cover the whole batch, including temporary vectors, spare capacity, admission metadata and allocation during transfer. They are different questions. Payload peaks exclude the caller's input array, transport buffers and any application copies. Independent processing cannot reclaim data still in flight. If all files finish before the application starts consuming, the payload peak can equal the group peak.

## What the benchmark times

One timed iteration starts with an empty reusable `pulse.Uploads`. It clones the metadata for a new batch, calls `begin_many`, delivers the chunks and sums the sizes inside the consumer. The timed loop skips the peak scan. No browser, transport, writer, external provider, rendering or disk I/O runs inside it.

Each independent retirement performs a checked lookup and [ordered removal](https://github.com/anomalyco/blood/blob/427981f4d5a53da52eaa1f70b75170bd23c2de46/std/map/table.blood#L85-L114). Removing the oldest item moves all later entries forward. Repeating it for every file can require quadratic work in the number of files. The group callback walks the files once before clearing them together.

After the fix, early processing used exactly the same allocation count, heap bytes and buffer copies as the group path for both sizes and both schedules. Independent callbacks still took longer in 61 of 64 paired rounds. The median ratio of independent to group time was 1.32 at three files and 1.71 at 32 for sequential delivery. With interleaved prefixes it was 1.30 and 1.53. This extra work buys back up to 62 KiB of retained payload in the 32-file example. When the uploads overlap heavily, the saving drops to 15.5 KiB.

For the code change itself, the median independent processing time fell in both run orders at both sizes. Some group timings also shifted even though the group code was unchanged. Treat the copy counts and retention as the reliable difference and the observed time ratios as specific to this host.

The [fixed driver and raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/consume-pairs.json) use a release executable for each version. We ran the two executables twice, first the original followed by the change, then the change followed by the original. Each process runs eight rounds, alternating the displayed benchmark order and its reverse. Each case uses three warmup batches and nine measured batches of 4,096 iterations at three files or 384 iterations at 32 files. Every measured batch processes 24 MiB of payload. The table reports the median of 16 per-round medians for each version. The separate initial runs are included in the record for comparison. Shared CPU load can affect wall time, especially at the upper tail. Compare allocation counts for the change in the borrowing callback. Compare timings for group and independent retirement within a run. A separate Blood benchmark used adaptive iteration counts and yielded the same allocation counts.

## Reproduce

For a current checkout, run the [fixture and its peak assertions](consume.blood) and let Blood choose the iteration counts.

```sh
blood test bench/replay/consume.blood --engine native --frozen
blood bench bench/replay --frozen -k consume_ --samples 15 --warmup-ms 20 --min-ms 75 --json
```

For the fixed run, use the exact fixture and 96 direct framework source files described in the [record](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/consume-pairs.json). Create a separate directory with this structure.

- Copy `pkg/pulse/*.blood` directly from `560c2550b5727a6ea9a686ef87d745f68ceca36b`, including its package manifest. Leave out the separate `phoenix` package. For the second run, copy the same files from `1947456cb14c17a2ff98ed4c28372adceb9c7c50`. All 96 file hashes in each run matched these integrated revisions. Only `upload_entry.blood` and `upload_entry_tests.blood` changed.
- Copy `bench/replay/consume.blood` from `675524fa7166d394de7f209b2d0ffdcf86683945` and verify its Git blob against `source.replay_blob`.
- Write the record's `source.workspace` and `source.lock` as `workspace.blood` and `package.lock`. Use `source.replay_manifest` and `source.driver_manifest` as the respective package files in `bench/replay` and `driver`. Write `driver` from the record as `driver/main.blood`.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood build formrun.main --release --all-errors --frozen -o ../consume-driver
# Build the updated version as ../fast-driver, then run both.
for pair in consume:A fast:A fast:B consume:B
do
  driver=${pair%:*}
  leg=${pair#*:}
  taskset -c 0 nice -n 8 "../$driver-driver" > "../$driver-$leg.ndjson"
done
```

To reproduce the copy failure, use the first workspace with only `pkg/pulse/upload_entry_tests.blood` replaced by the second version. Running `blood test pkg/pulse/upload_entry_tests.blood -k "postponing and releasing" --engine native --frozen` triggered `buffer_copy_budget_exceeded` inside `Uploads.consume_entry`. Restoring the updated implementation passed the same check.

The Blood executable SHA-256 was `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de` on Linux x86-64, Intel Xeon Platinum 8573C. The driver SHA-256 was `e946fa4b101ac3068b2cb53946f1afb66fd833bc0de1d540dc9a8968d7b38a58` before the change and `2dac2c43054f4e4145a2900b7de0007d541c3b82538d199dea3a8d58ef35e494` afterwards. Each record lists the exact local replay and upload revisions. The Git blobs make it possible to reproduce from an integrated checkout with different commit IDs.
