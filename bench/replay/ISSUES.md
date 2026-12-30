# Upload admission diagnostics

Use [FileSet.upload_errors](../../pkg/pulse/phoenix/FILE_SET.md) to explain a rejected group of files in the application's own words. The ordinary picker can stop at the first error. Asking for details after a refusal reads the decoded metadata again, checks every new entry and allocates a list of issues. Neither call writes file data. A successful admission reserves capacity, which the fixture releases before the next iteration.

The [normal event](selection.blood) offers three lists totaling 6,144 bytes to a component. The [policy event](policy.blood) runs the same input with an application callback that checks the field, path, time and metadata on each list. It permits all three or declines the last. The [invalid event](selection_reject.blood) offers one good list, an image with an unacceptable type and an oversized list. The [explanation](selection_issues.blood) checks that the report identifies both invalid entries in selection order with no active reservation.

## Optional report

Each row comes from [15 samples of the indexed reader](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-indexed-errors.json) in one optimized build with adaptive iteration counts. The last two cases replay the same invalid event. Only the last requests a report. Component setup and JSON parsing lie outside the timed loop. These are server-side costs per group, including fixture checks. The shared host can affect timings and especially the upper tail.

| Case | Allocations | Heap bytes | Buffer copies | Median µs | p95 µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| `three` | 12 | 1,392 | 0 | 4.378 | 15.409 |
| `validated` | 12 | 1,392 | 0 | 6.454 | 24.437 |
| `declined` | 12 | 1,392 | 0 | 5.516 | 25.348 |
| `invalid` | 12 | 1,392 | 0 | 3.694 | 28.018 |
| `explained` | 24 | 2,656 | 0 | 7.263 | 28.766 |

Requesting both entry errors after a rejection added 12 allocations and 1,264 heap bytes per group in this fixture. The buffer copy count stayed the same.

## Costs when the caller skips the report

All builds use the same four input fixtures. The first version of the shared decoder returned a new optional tuple with owned metadata for each file. Compared with the previous admission code, median paired time increased by 5.4% on an ordinary selection, 9.5% with a validator, 10.3% on application rejection and 11.4% on a built-in type rejection. The [initial comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fixed-pairs.json), [reversed run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fixed-repeat.json) and [adaptive samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-errors.json) preserve that experiment.

The indexed variant keeps owned metadata in the caller. A helper borrows the key and file to check active entries. The duplicate table now returns each insertion position in one operation. Every existing position falls before the previous table length. This also preserves the index required to read the original browser metadata during application validation.

The following tables compare that variant with the same earlier baseline. [Paired run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fixed-indexed-pairs.json) and [reverse-order run](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fixed-indexed-repeat.json) each execute eight pairs. Within each process, three warmup batches precede eleven recorded batches of 4,096 iterations per case. Every pair uses the same counts and checksums. Time columns are medians of sixteen process medians in µs. Ratios are medians of the per-pair ratio of after over before.

| Benchmark | Before µs | After µs | First ratio | Repeat ratio | Overall | After faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `replay.bench_selection_three` | 4.836 | 5.203 | 1.113 | 1.000 | 1.022 | 7/16 |
| `replay.bench_selection_validated` | 6.457 | 6.837 | 1.117 | 1.014 | 1.040 | 4/16 |
| `replay.bench_selection_declined` | 6.261 | 6.053 | 0.964 | 1.010 | 1.010 | 7/16 |
| `replay.bench_selection_invalid` | 3.816 | 3.570 | 0.914 | 0.965 | 0.927 | 9/16 |

| Case | Allocations before → after | Heap bytes before → after | Buffer copies before → after |
| --- | ---: | ---: | ---: |
| `three` | 12 → 12 | 1,392 → 1,392 | 0 → 0 |
| `validated` | 12 → 12 | 1,392 → 1,392 | 0 → 0 |
| `declined` | 12 → 12 | 1,392 → 1,392 | 0 → 0 |
| `invalid` | 12 → 12 | 1,392 → 1,392 | 0 → 0 |

The ordinary path took 2.2% longer by the paired median. With an application validator the increase was 4.0% on acceptance and 1.0% on refusal. A built-in rejection took 7.3% less time. The two eight-pair runs disagreed on the size of the ordinary-path cost. We cannot infer an application latency change from this sample. No allocation, heap-byte or buffer-copy counter changed for any of these four cases.

## Aggregate CPU time

The individual wall times varied across runs on this shared host. To help distinguish scheduling delays from work done, we repeated the four fixed cases together in one process per build. We ran all six possible executable orders once and again in reverse sequence. [The raw process data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-cpu.json) records user and kernel CPU time, elapsed time, execution order, checksums and executable hashes for each of the 12 rounds.

| Build | Median process CPU ms | Paired CPU ratio vs before | Less CPU |
| --- | ---: | ---: | ---: |
| `before` | 1,145.608 | 1.000 | — |
| `after` | 1,185.677 | 1.044 | 3/12 |
| `indexed` | 1,125.219 | 0.987 | 8/12 |

Each figure includes process start, warmups, all four equal-count cases and report encoding. The paired ratios use the median of the 12 per-round ratios. This helps account for preemption. It does not remove CPU frequency changes, cache contention or other shared-host effects. The process figures cannot isolate a particular case.

The first implementation used 4.4% more CPU at the paired median. The indexed reader used 1.3% less than the baseline, with lower CPU time in eight of twelve rounds. We kept the indexed reader because it avoids the extra ownership transfer, keeps the existing allocation profile and still lets the caller skip a second metadata pass. Any CPU benefit is small relative to fluctuations on this host.

## Reproduce

Start with the [input benchmark workspace](INPUTS.md#reproduce). Keep the same manifests, CPU and exclusions, including the earlier core upload files. We used Blood 0.0.25, executable SHA-256 `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de`. Include all direct Blood files in the selected packages under those instructions, including `inputs.blood`, `paths.blood` and `selection_reject.blood`. The two subsequent revisions also include the issue types and diagnostics, their tests and `selection_issues.blood`.

| Executable | Local revision | Integrated revision | Direct Blood files | Executable SHA-256 |
| --- | --- | --- | ---: | --- |
| `selection-fixed-before` | `f04b3e549cab0de6f1e436144e14c5cbf5cd1116` | `3338a798c1e1e7ee7b42457d1ae6fc243690c798` | 390 | `cdf2055e7d2d7745576b401807c3fe3819d93db42ae55d7b7457f2b922348c36` |
| `selection-fixed-after` | `1b3889543f67df096487a718825dc45ae393022f` | `6cf90d313e59d964c3dc428b74949a615bbe4c88` | 395 | `9f270148bbec7ad4915f9415a1b7946809c39d21ea609c24acb71ea725aca35d` |
| `selection-fixed-indexed` | `f8d878bfafa75ca15bd9a3bf49f70b95810bbbf5` | `9ed70ba05d8f790a78f1bd8c1746647aad701ead` | 395 | `426b188a7a6cbeafc326005cc5f48bd56b4c702523c0d55819e3397f0a9578a8` |

For the fixed comparison, use this `driver/main.blood` in all three workspaces.

```blood
namespace formrun

pub fn main() -> u8 fails { std.sys.IoError } {
    for name in ["three", "validated", "declined", "invalid"] {
        let config = std.perf.BenchConfig { samples: 11, warmup_batches: 3, fixed_batch_iters: .Some(4096) }
        let cursor = std.perf.Bencher.with_config("replay.bench_selection_$name", config)
        let checksum = match name {
            "three" => replay.bench_selection_three(mut cursor),
            "validated" => replay.bench_selection_validated(mut cursor),
            "declined" => replay.bench_selection_declined(mut cursor),
            "invalid" => replay.bench_selection_invalid(mut cursor),
            _ => return 1,
        }
        if checksum == 0 { return 1 }
        let report = cursor.finish()
        report.checksum = checksum.black_box()
        provide { std.sys.Host } {
            std.sys.Stdio.write_out("${report.to_json()}\n")?
        }
    }
    0
}
```

Run the following build in each workspace. Use the executable names above. Run the last command in the two builds that include diagnostics. Name the indexed output `selection-indexed-errors.json`.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
taskset -c 0 nice -n 8 blood build formrun.main --frozen --opt 3 -o ../selection-fixed-before
taskset -c 0 nice -n 8 blood bench bench/replay --frozen -k bench_selection_ --samples 15 --warmup-ms 20 --min-ms 80 --json > ../selection-errors.json
```

Use the [paired runner](FORMS.md#reproduce-the-fixed-work-runs) with labels `before` and `after` in place of `wider` and `small`, prefix `build/selection-fixed-` in place of `build/form-`, four cases and four repetitions of the two orders. Reverse the initial order and write the second run to `selection-fixed-repeat.json`. To repeat the second comparison, keep `before`, replace `after` with `indexed` and write `selection-fixed-indexed-pairs.json` and `selection-fixed-indexed-repeat.json`.

Run the following CPU check from the repository root with the three named executables in `build/`.

```sh
taskset -c 0 nice -n 8 python3 - <<'BENCH_CPU'
from pathlib import Path
from itertools import permutations
import subprocess, resource, hashlib, json, os, time, statistics
names = ["before", "after", "indexed"]
bins = {k: Path("build/selection-fixed-" + k) for k in names}
hashes = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k,p in bins.items()}
orders = list(permutations(names))
rounds = []
checksums = None
for order in orders + list(reversed(orders)):
    round = {}
    for name in order:
        start = time.perf_counter_ns()
        prior = resource.getrusage(resource.RUSAGE_CHILDREN)
        output = subprocess.check_output([bins[name]], text=True)
        final = resource.getrusage(resource.RUSAGE_CHILDREN)
        elapsed = time.perf_counter_ns() - start
        cases = [json.loads(line) for line in output.splitlines()]
        observed = {item["name"]: item["checksum"] for item in cases}
        assert len(observed) == 4 and all(len(item["batch_ns"]) == 11 for item in cases)
        if checksums is None: checksums = observed
        assert checksums == observed
        round[name] = dict(
            user_us=int(1e6 * (final.ru_utime - prior.ru_utime) + .5),
            system_us=int(1e6 * (final.ru_stime - prior.ru_stime) + .5),
            elapsed_ns=elapsed)
    rounds.append(round)
details = dict(sha256=hashes, cpus=sorted(os.sched_getaffinity(0)), nice=os.nice(0),
               checksums=checksums, rounds=rounds)
Path("build/selection-cpu.json").write_text(json.dumps(details,indent=2) + "\n")
for name in names:
    def cpu(row,key): return row[key]["user_us"] + row[key]["system_us"]
    print(name, "median CPU ms", statistics.median(cpu(r,name) for r in rounds)/1000,
          "median paired CPU ratio", statistics.median(cpu(r,name)/cpu(r,"before") for r in rounds))
BENCH_CPU
```
