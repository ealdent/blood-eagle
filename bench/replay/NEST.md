# Keep the row index when a neighboring form expands

A [Pulse template](../../pkg/pulse/KEYED.md) can display a form and a list in the same component. `take_rows` gives the template ownership of the list's keys and row boundaries. A later `nest(form)` expands the form into individual dynamic fields. This can move the list to a new field number without changing any row.

The old merge operation built another vector of groups and copied all the parent's keys and row metadata. The [current implementation](../../pkg/pulse/keyed_rows.blood) moves the parent's indexes into their final positions. When a child replaces the same field, its hints supersede the old parent entry. Lists inside a borrowed child still need independent storage for each occurrence.

Two [native checks](../../pkg/pulse/keyed_rows_tests.blood) give `nest` one allocation for the combined field offsets and zero buffer copies when the child holds no lists. Both exceeded the copy budget at the old merge call. Both pass with the fix. The larger fixture binds two independent lists in reverse order and expands the same form twice around them.

## A toolbar with optional buttons

The [Field log](../../examples/pulse/phoenix/outline.blood) groups sightings. When an expanded group has at least two members, its form also has four external submitters to show details, hide details, change the order and print. These controls make a short list of distinct actions. The form exposes its own fields. The fixture compares three ways to render the buttons.

- **Whole toolbar** uses one sealed HTML value for all four buttons.
- **Nested substitutions** expands the toolbar's dynamic values and the form's fields in the enclosing template.
- **Keyed buttons** gives each action its own key and fields within one list. The form expansion follows the list binding. A folded group retains an empty list. A single sighting never needs the list.

The render uses the reverse direction throughout. Each iteration checks the same total frame size as its initial render. The fixture also checks the order and print actions, the use of independent fields in the nested case and the number of retained buttons in the keyed case before timing.

## What the component costs to render

The native fixture builds the group component, including its associated form and all buttons. The enclosing frame receives one component. Session dispatch, reconciliation, JSON encoding, child bodies and the network are outside the measured loop.

Each cell lists **whole toolbar / nested substitutions / keyed buttons** in that order. For keyed buttons an arrow shows the cost before and after reusing the parent indexes. The whole and nested figures use the updated build. Each renderer's allocation count was unchanged between builds. All three produce the same controls. The keyed version omits three bytes of inter-button whitespace. The example's stylesheet uses a flex layout with an explicit gap.

| Group | Allocations | Allocated bytes | Buffer copies | Median ns |
| --- | ---: | ---: | ---: | ---: |
| 2 rows | 21 / 23 / 47 → 37 | 7,808 / 8,464 / 12,104 → 10,696 | 0 / 0 / 9 → 0 | 63,213 / 70,240 / 90,025 → 73,098 |
| 39 rows | 21 / 23 / 47 → 37 | 7,808 / 8,464 / 12,104 → 10,696 | 0 / 0 / 9 → 0 | 64,484 / 67,278 / 83,208 → 76,732 |
| 39 rows, folded | 19 / 19 / 22 → 21 | 4,720 / 4,720 / 6,792 → 6,016 | 0 / 0 / 0 → 0 | 38,023 / 37,656 / 40,563 → 40,965 |
| 1 row | 19 / 19 / 19 → 19 | 4,720 / 4,720 / 4,720 → 4,720 | 0 / 0 / 0 → 0 | 39,432 / 41,848 / 39,440 → 40,187 |

The updated keyed panel with four actions allocates **1,408 fewer bytes** per render, avoids **10 allocations** and removes **all nine buffer copies**. It still allocates 2,888 bytes more than the whole-toolbar version. Retaining even an empty key group costs 1,296 bytes compared with a plain empty field in this fixture. An application that needs no row identity can pass plain HTML.

The 39-row keyed median fell from 83.2 to 76.7 µs. The unchanged whole-toolbar code also moved from 71.6 to 64.5 µs. This run establishes the saved copies and allocations. It does not establish a latency improvement from the merge change.

The [later list storage comparison](LISTS.md) measures reserving the first index independently. The results here cover only the change to the merge operation.

## Reproduce the allocation comparison

The release builds use Blood 0.0.25, store vintage `#e480e909`, on Linux 6.18.64 x86-64, Intel Xeon Platinum 8573C. The compiler executable SHA-256 was `1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de`.

Start with the direct Pulse package from `c323c99bac9ed054d880cd7e4eec1f37815f1a09`, the Print action revision. The second build replaces just `keyed_rows.blood` and `keyed_rows_tests.blood` from `fa2cc1e088ced92f58b92847e37841cbfa1978f7`. This keeps all unrelated changes out of the comparison.

The [native data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/nest-reports.json) includes the driver, fixture, package manifests, dependencies, executable hashes and raw batches. The two release executables differ only in the implementation and tests in `keyed_rows.blood` and `keyed_rows_tests.blood`. Each variant runs three warmup batches followed by nine timed batches of 2,048 iterations. The driver rotates and reverses candidate order across six rounds. Each time is the median of the six round medians. These are elapsed times on a busy shared host. Compare counts when deciding whether a rendering change is useful. The allocations and copies were stable across rounds. They describe work done per render and exclude retained client layout state.

Use a checkout with the **Print action** commit and the updated keyed sources available in its history. These commands copy all 94 direct Pulse sources and the six files for the fixed benchmark to two new workspaces. Each uses the same locked HTML dependency as the application.

```sh
set -eu
python3 bench/raw.py fetch
python3 - <<'PY'
import json, hashlib, subprocess
from pathlib import Path

data = json.loads(Path("bench/replay/nest-reports.json").read_text())
for n, run in enumerate(data["runs"]):
    dest = Path("build") / ("group-" + str(n))
    for name, source in data["sources"].items():
        file = dest / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source)
    for name, digest in run["framework_sha256"].items():
        file = Path("pkg/pulse") / name
        source = data["framework_revision"] + ":" + str(file)
        if n and name in data["changes"]:
            source = data["changes"][name]["git_blob"]
        body = subprocess.check_output(["git", "cat-file", "blob", source])
        assert hashlib.sha256(body).hexdigest() == digest, file
        (dest / file).parent.mkdir(parents=True, exist_ok=True)
        (dest / file).write_bytes(body)
PY
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
for trial in 0 1
do
  (
    cd "build/group-$trial"
    taskset -c 0 nice -n 8 blood build formrun.main --release --frozen --all-errors -o toolbar-driver
    taskset -c 0 nice -n 8 ./toolbar-driver > toolbar-native.ndjson
  )
done
```
