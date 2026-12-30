# What retained rows cost

A single Field log [progress update](../../examples/pulse/phoenix/transfer_bench.blood) shrank from 2,187 to 75 encoded bytes. The optimized direct response takes **36 allocations instead of 23**. The application still builds and escapes three rows, and the projection compares them to the last delivered form. The timing samples below include contention from other compiler jobs.

Use [retained rows](../../pkg/pulse/KEYED.md) for small regions with stable keys and frequent, sparse changes. Keep an ordinary field for infrequent edits where repeated markup fits comfortably on the wire. Use a [stream](../../pkg/pulse/phoenix/STREAMS.md) to send individual insertions and discard their bodies on the server.

## Progress in a three-file upload

Each iteration renders one update to the middle of three 2,500-byte files. The count alternates between 1,024 and 2,048 bytes. Names include Unicode, ampersands and angle brackets. The test starts after the transfer list is visible. It exercises Field log's normal state transition, escaping, comparison and response encoding. File handling, channel framing, network and browser work are outside the loop.

| Response | Reply bytes | Allocations | Heap bytes | Buffer copies | Median µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct, before | 2,187 | 23 | 15,059 | 2 | 88.8 |
| Direct, initial | 75 | 52 | 17,648 | 13 | 108.9 |
| Direct, optimized | 75 | 36 | 15,000 | 2 | 50.4 |
| Editable, before | 2,187 | 32 | 18,587 | 2 | 72.6 |
| Editable, initial | 75 | 68 | 20,592 | 13 | 124.8 |
| Editable, optimized | 75 | 52 | 17,944 | 2 | 51.5 |

The direct path builds a channel payload. The editable path builds a JSON value and encodes it. Both use the same sparse progress field. A new connection still needs the full list.

## Changing a retained list

The [list workload](../../examples/pulse/phoenix/rows_bench.blood) runs **two responses per iteration**, a change and its inverse. Both paths rebuild the complete ordered list with the same HTML, including a stable DOM ID, an escaped label and a numeric count. The plain path builds one interpolated field. The keyed path also records three fields per row, reserves space for the known row count and uses a 256-slot budget. The 40-row case would exceed the default 64-slot budget.

An edit changes one count near the middle of the list. A move takes the final row to the front and changes its count. An insert prepends a new row and the inverse removes it. Bytes cover both encoded responses. [Replay tests](../../examples/pulse/phoenix/rows_bench_tests.blood) compare the reconstructed list to the server render.

| Change | Reply bytes | Allocations | Heap bytes | Buffer copies | Median µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Edit 6, plain | 1,318 | 38 | 12,406 | 0 | 33.0 |
| Edit 6, keyed initially | 122 | 112 | 20,800 | 34 | 42.5 |
| Edit 6, keyed optimized | 122 | 68 | 15,792 | 0 | 36.0 |
| Edit 40, plain | 8,510 | 174 | 80,190 | 0 | 166.9 |
| Edit 40, keyed initially | 126 | 478 | 153,200 | 170 | 235.2 |
| Edit 40, keyed optimized | 126 | 278 | 110,928 | 0 | 215.8 |
| Move 40, plain | 8,510 | 174 | 80,190 | 0 | 240.3 |
| Move 40, keyed initially | 720 | 478 | 153,792 | 170 | 271.3 |
| Move 40, keyed optimized | 720 | 288 | 118,384 | 0 | 270.2 |
| Insert 40, plain | 8,616 | 178 | 97,096 | 0 | 173.0 |
| Insert 40, keyed initially | 780 | 485 | 170,748 | 172 | 349.3 |
| Insert 40, keyed optimized | 780 | 294 | 135,308 | 1 | 208.3 |

Editing one of 40 rows and reversing that edit saved 8,384 response bytes at an extra 104 allocations and 30,738 heap bytes. Replacing many rows together will change the trade-off.

The initial implementation copied the temporary list's key index and row fields at binding, then copied them again into the projection on each edit. The measured version takes ownership of the first index. For unchanged key order it updates the retained projection's offsets in place. On a reorder it rebuilds the key index and reuses storage for the offsets at each position, replacing every value from the new render. The projection and frame still own separate copies of their current layout so a failed update can leave the last delivery intact.

## Pages without retained rows

These controls exercise the same application and the same adapters with ordinary fields, one-shot streams or plain HTML. Each triple is **before support / initial implementation / optimized**. Single numbers apply to all three runs. Heap bytes are rounded to the nearest whole byte. The allocation count was unchanged on each path.

| Workload | Allocations | Heap bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| `detached_filter` | 158 | 106,903 / 108,463 / 108,463 | 2 |
| `detached_mark` | 5 | 3,368 | 0 |
| `mark_forty_payload` | 6 | 3,632 | 0 |
| `mount_plain` | 1 | 15,356 | 0 |
| `nested_wire_fields` | 10 | 2,576 | 0 |
| `review_join_forty_payload` | 107 | 81,245 / 85,109 / 81,245 | 0 |
| `review_saved_star` | 47 | 17,247 / 17,831 / 17,319 | 22 |
| `tally_round_trip` | 97 | 45,557 / 46,141 / 45,637 | 29 |
| `tally_species` | 8 | 6,072 | 0 |
| `validate_forty_payload` | 5 | 1,880 | 0 |

The initial implementation increased heap bytes for the forty-row review join by 3,864 even though that stream never asks to retain a list. A one-shot insertion now takes just the sealed markup and outer field offsets. The join returned to its previous size. Two paths retain small extra costs. A detached filter rebuild allocated 1,560 more bytes (1.5%), and a saved review star used 72 more bytes (0.4%). The queued count includes variable bookkeeping, so use the allocation count for that comparison.

## Compare the reports

[Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/keyed/before.json), [initial](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/keyed/initial.json) and [optimized](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/keyed/final.json) are native Blood 0.0.25 reports on Linux. Allocation and copy counts are per iteration. Heap bytes measure allocation traffic, including temporary buffers, and say nothing about peak live memory. The host also ran compiler jobs. The sample timings fluctuate substantially even for unchanged code. An idle host is needed for a latency comparison.

All three measured workspaces shared the same dependencies. Only the Pulse and Field log source and the benchmark fixtures varied. These revisions identify the corresponding source in the main repository. The optimized revision also contains a new regression test for resizing moved rows, added after timing.

| Input | Source |
| --- | --- |
| Before | `fec0ab345ac28071ec1ee2781b36e113f68c86b3` plus the transfer fixture |
| Initial | Pulse from `1b23943c6c0125e8813cc03a8e4ffd5487d6379d` and application from `02f26f940faa0199a50c1f3b116774af64b082db` plus the transfer and list fixtures at `beb2955ec38c42ba10aeeab86301d61acf96b0aa` |
| Optimized | Pulse and application at `08a4136758ca51ef8b90f36400a5e9b92a314a69` |
| Unchanged dependencies | Sources from the before revision, except `pkg/channels/socket` at `fe2c12abd77b906b25620ae1226bb23d802bc447`. Locked Blood packages at `427981f4d5a53da52eaa1f70b75170bd23c2de46` |

To reproduce the earlier runs, prepare each tree separately. Copy `transfer_bench.blood` into the before application and run only `ordinary` there. At the initial revision add `rows_bench.blood` and `rows_bench_tests.blood` as well. The optimized list fixture uses the new consuming API, so use the initial fixture when measuring the initial revision. The transfer fixture stays identical.

The reports use a reduced workspace to keep the driver small. Include `pkg/pulse`, `pkg/pulse/phoenix`, `pkg/channels`, `pkg/channels/secure`, `pkg/channels/socket`, `pkg/channels/publisher`, `pkg/presence`, `pkg/pubsub`, `pkg/views`, `pkg/controller`, `pkg/contentcoding` and `examples/pulse/phoenix`. Keep the `http` → `schedule` clock grant and the `html`, `http`, `schedule`, `semver`, `tls` and `tls.io` lock entries. The same benchmark names work in the full repository.

Run from the repository root with Blood 0.0.25 and the locked dependencies. The driver accepts full benchmark names. This example collects the two transfer paths, all list cases and ten controls on one CPU.

```bash
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
ordinary=(
  phxboard.bench_mark_forty_payload phxboard.bench_validate_forty_payload
  phxboard.bench_mount_plain phxboard.bench_nested_wire_fields
  phxboard.bench_detached_mark phxboard.bench_detached_filter
  phxboard.bench_review_saved_star phxboard.bench_review_join_forty_payload
  phxboard.bench_tally_round_trip phxboard.bench_tally_species
  phxboard.bench_transfer_progress phxboard.bench_transfer_progress_payload
)
rows=(phxboard.bench_list_{6_edit,40_edit,40_move,40_insert}{,_keyed})
taskset -c 0 nice -n 8 blood bench --frozen --samples 15 --warmup-ms 30 \
  --min-ms 120 --all-errors --json "${ordinary[@]}" "${rows[@]}" > costs.json
```
