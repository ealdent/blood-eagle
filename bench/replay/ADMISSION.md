# Selecting three files for one Pulse component

The [fixture](selection.blood) replays one decoded LiveView change from a multiple-file input in an editor component. The three text files total 6,144 bytes. Each successful iteration reserves all three, checks their combined size, and cancels the selection. The [optional policy](policy.blood) checks the form field name, relative path, file timestamp and metadata on every new entry. Its refusal case rejects the last file and checks that no reservation survived.

The timed loop includes the component check, metadata extraction, validation and cleanup. The page, file input and decoded event are reused. JSON decoding, network activity and file bytes are outside the loop. The input names correspond to four revisions. `before` predates application policy support. `initial` adds the callback. `final` removes the extra 56 heap bytes. `fast` also skips unnecessary lookups without a policy.

All timings are per group of three files on a shared host with concurrent builds. With nine samples the reported p95 is the maximum. These samples do not establish a latency improvement.

| Input | Blood benchmark | Allocations | Heap bytes | Buffer copies | Median µs | p95 µs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Before](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-before.json) | `replay.bench_selection_three` | 12 | 1,392 | 0 | 1.07 | 1.72 |
| [Initial](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-initial.json) | `replay.bench_selection_three` | 12 | 1,448 | 0 | 7.53 | 11.79 |
| [Initial](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-initial.json) | `replay.bench_selection_validated` | 12 | 1,448 | 0 | 4.16 | 190.52 |
| [Initial](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-initial.json) | `replay.bench_selection_declined` | 12 | 1,448 | 0 | 6.28 | 14.77 |
| [Final](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-final.json) | `replay.bench_selection_three` | 12 | 1,392 | 0 | 3.12 | 4.34 |
| [Final](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-final.json) | `replay.bench_selection_validated` | 12 | 1,392 | 0 | 3.06 | 4.03 |
| [Final](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-final.json) | `replay.bench_selection_declined` | 12 | 1,392 | 0 | 3.72 | 10.51 |
| [Fast](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fast.json) | `replay.bench_selection_three` | 12 | 1,392 | 0 | 1.41 | 1.47 |
| [Fast](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fast.json) | `replay.bench_selection_validated` | 12 | 1,392 | 0 | 1.77 | 2.30 |
| [Fast](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-fast.json) | `replay.bench_selection_declined` | 12 | 1,392 | 0 | 1.64 | 2.40 |

The first implementation kept an extra index for each entry, even if the application supplied no validator. In this fixture the index added 56 heap bytes to every batch. The final implementation uses the position already recorded by the [duplicate check](../../pkg/pulse/phoenix/file_set.blood). Every entry appears once in browser order, and no removal occurs until validation ends. This recovers the 56 bytes while keeping the correct metadata when [earlier entries are repeated](../../pkg/pulse/phoenix/file_validation_tests.blood). With and without the fast path, all three cases use 12 allocations, 1,392 heap bytes and zero buffer copies. Application policy code can allocate independently.

See [upload admission diagnostics](ISSUES.md) for a later comparison with read-only group and per-entry error reporting.

## Reproduce

| Input | Local Git source | Integrated Pulse source | Git blob of `file_set.blood` |
| --- | --- | --- | --- |
| Before | `3f72549f5031fe6bf24a64f1ee09903af760ff39` | `ccd16d617fa8074935bb776b03d72f42b392af2d` | `b0f3aaaeeba37e147f04e6226bf0e76a89fe9c0f` |
| Initial | `d8fca004d2aa798a343d74726ea40f93c8fd9af9` | `2a6887b0c149cf0b0928b5b53f52c778b08b4d3d` | `429763590ae32d173e2ea9f4f37b6fc122ae5df1` |
| Final | `fa235572251e69221273b1d9f33b67ba2de1b8c5` | `b1a9ac1922af1bc9ab1b34de7d92eccd15259d03` | `835f57919b637a681fee2537dc4b4415fa2fa0b7` |
| Fast | `32d7c0915a31616e9c1673c46bc4008986380c48` | `cea4ff191b1814d65ce811fff669fd4b9669bce0` | `566918cb851e7c2f6a981d6b716e993b4f7f7852` |

The measured workspaces used an isolated subset of the framework. For the first three revisions, copy direct `*.blood` files from `pkg/pulse` and `pkg/pulse/phoenix` at the corresponding integrated commit. Exclude the independently developed `pages.blood` and `pages_tests.blood`. For `fast`, start with `final` and replace only `pkg/pulse/phoenix/file_set.blood` from the `fast` source. That integration also followed a separate test helper change, which the measured build omitted. Use `pkg/pubsub`, `pkg/presence`, `pkg/channels`, the original `bench/replay` package, workspace members and the `html` lock entry as detailed in steps 2–3 of the [stream replay instructions](README.md#reproduce).

The corresponding reconstructed framework files matched by path and Git blob, 343 before, 346 initially, and 347 in each later build.

Overlay `selection.blood` (blob `8c08f3e0e108cf39ca92e2dc99a28190a41b6e76`) in every run and `policy.blood` (blob `33834444792dd29c8ff61fa1a55aac79da299aef`) in each run after the initial baseline. Keep the same directory paths. We used the same host as the stream replay and Blood 0.0.25 with SHA-256 `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de`.

```sh
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
blood test bench/replay --engine native
taskset -c 0 nice -n 8 blood bench bench/replay --frozen -k selection --samples 9 --warmup-ms 20 --min-ms 50 --json > selection.json
```

## Fixed work on retained binaries

In the initial adaptive run the validated path appeared faster at the median than selecting files with the default policy. The compiler was sharing the host with other builds. To compare the ordinary path under similar conditions, we ran `replay.bench_selection_three` in a separate release executable per revision. Each process performs four warm-up batches and seventeen recorded batches of 4,096 iterations. Each round runs three binaries sequentially on CPU 0. All six possible orders run twice.

The [first comparison](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-pairs.json) includes `before`, `initial` and `final`. We retained those labels for reproducibility. The [follow-up](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/selection-default.json) includes `before`, `final` and `fast`. Both runs reused the same `before` and `final` executables. Each timing is the median of the twelve process medians in µs. The ratio is the median of the time relative to `before` within the same round.

| Input | First µs | First ratio | Follow-up µs | Follow-up ratio |
| --- | ---: | ---: | ---: | ---: |
| `before` | 2.608 | 1.000 | 2.565 | 1.000 |
| `initial` | 2.730 | 1.050 | — | — |
| `final` | 2.843 | 1.100 | 2.742 | 1.053 |
| `fast` | — | — | 2.541 | 0.987 |

In the first comparison, `final` took longer than `before` in 10 of 12 rounds, with a median within-round increase of 10%. The duplicate check had recovered the extra memory, but the ordinary path still looked up each file’s metadata to call an empty validator. The `fast` change skips this lookup for applications with no validator, sharing the same parsing and reservation code. It ran faster than `final` in 9 of 12 rounds in the follow-up, with a median within-round difference of 8%. It ran faster than `before` in 6 of 12. These samples support removing the extra work. They give no clear evidence of a speedup over the original baseline.

## Reproduce fixed work

| Input | Executable SHA-256 |
| --- | --- |
| `before` | `4dcd61f31be3d060651ec4b49953082e2967c33a0f30b24890cc7509de4d780f` |
| `initial` | `0fbddb568e7e7f35b2b1638293be53b1089f980fcdfe6835a2faa9d90fcc7cbb` |
| `final` | `073877ef18eb4bbcc2411f4574f844ff7a1058843be07088c98c3746337ad18f` |
| `fast` | `2d48a00b96b34a0087ac799e59d6db487da82fe68341a7682e5f928ed9bd1e0d` |

For each measured workspace, add `driver` to its members. Save this manifest as `driver/package.blood`.

```blood
Package { name: "selectionrun", entry: "selectionrun.main", deps: [Dep { name: "replay", caps: [] }] }
```

Save the driver as `driver/main.blood`.

```blood
namespace selectionrun

pub fn main() -> u8 fails { std.sys.IoError } {
    let config = std.perf.BenchConfig { samples: 17, warmup_batches: 4, fixed_batch_iters: .Some(4096) }
    let cursor = std.perf.Bencher.with_config("replay.bench_selection_three", config)
    let checksum = replay.bench_selection_three(mut cursor).black_box()
    if checksum == 0 { return 1 }
    let report = cursor.finish()
    report.checksum = checksum
    provide { std.sys.Host } {
        std.sys.Stdio.write_out("${report.to_json()}\n")?
    }
    0
}
```

Create a `build` directory and build with `blood build selectionrun.main --frozen --opt 3 -o build/driver-before`. Substitute `initial`, `final` and `fast` in the corresponding workspace. Put the four binaries together in a single directory named `build`. This command repeats the first comparison.

```sh
taskset -c 0 nice -n 8 python3 - <<'ADMISSION_PY'
import hashlib,itertools,json,statistics,subprocess
from pathlib import Path
binary={k:Path("build/driver-"+k) for k in ["before","initial","final"]}
results={"sha256":{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in binary.items()},"rounds":[]}
for order in list(itertools.permutations(binary))*2:
    sample={}
    for key in order:
        report=json.loads(subprocess.check_output([str(binary[key])],text=True))
        assert report["name"]=="replay.bench_selection_three" and report["checksum"]>0
        assert len(report["batch_ns"])==17 and report["stats"]["iters_per_sample"]==4096
        sample[key]=report
    results["rounds"].append(sample)
assert len({r[k]["checksum"] for r in results["rounds"] for k in r})==1
Path("build/selection-pairs.json").write_text(json.dumps(results,indent=2)+"\n")
print(results["sha256"])
def med(report): return report["stats"]["median_ns_per_iter"]
for k in binary:
    timings=[med(r[k]) for r in results["rounds"]]
    print(k,"median of medians",statistics.median(timings),"samples",min(timings),max(timings),"ratio",statistics.median([med(r[k])/med(r["before"]) for r in results["rounds"]]))
ADMISSION_PY
```

For the second comparison change `["before","initial","final"]` to `["before","final","fast"]` and the output path to `build/selection-default.json`.
