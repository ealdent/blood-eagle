# Reusing a template after visiting its children

A reader can open [Field log](../../examples/pulse/phoenix/outline.blood) with sightings grouped by star or species. With one species per sighting, a render walks a group, its one child, then another group and child. A page of 40 sightings has 81 components including the heading.

The earlier join writer remembered the most recent complete template. The intervening child displaced its parent's template, and the next parent displaced the child's. LiveSocket received a complete wrapper and form for every component. The 40-sighting species join needed 92,109 bytes.

[TreeSources](../../pkg/pulse/phoenix/tree_sources.blood) keeps the most recent complete component at each depth while encoding a single message. It checks for a match at the same depth, then the previous complete template across depths if different. A match needs identical separators around every substitution. A positive `s` value refers to a complete component within this reply. It never refers to an earlier visit or to another reference. The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L216-L247) resolves the source and merges the new keys and changed fields.

This leaves just three complete templates on the species page. The heading, the first group and the first sighting are the sources. Each further group and sighting receives its own ID, changed values and child references. The [native check](../../examples/pulse/phoenix/outline_tests.blood) verifies the other 78 source references after a full join.

## Initial response

All sizes are bytes. The document column counts the complete HTTP response body, including the LiveSocket bootstrap tag. The same controls also work with scripts disabled. The join is the WebSocket reply after the initial page load. The percentage uses the initial join as the denominator.

| Grouping | Sightings | Document, both | Earlier join | Updated join | Bytes saved | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Star | 3 | 6,489 | 6,790 | 5,174 | 1,616 | 23.8% |
| Species | 3 | 6,693 | 8,185 | 4,921 | 3,264 | 39.9% |
| Star | 40 | 35,402 | 17,559 | 15,941 | 1,618 | 9.2% |
| Species | 40 | 67,091 | 92,109 | 28,422 | 63,687 | 69.1% |

The updated species join at 40 sightings sends 63,687 fewer bytes. Ordinary star grouping saves 1,618. The projection still retains 59,089 bytes of sealed component bodies using 1,254 pairs of offsets in the 40-sighting species case. Both counts were identical before and after the change. Neither count includes component state, duplicate frame storage, row IDs or allocator overhead.

## Later actions

A new group can also share the surrounding form when only one sibling has a [keyed toolbar](SHEET.md). A changed list supplies its complete row template. An identical list can reuse the sibling's contents only if its keys and offsets also agree. Later updates and moves use the receiving component's own row history. The [replay tests](../../pkg/pulse/phoenix/shared_repeated_tests.blood) change the second component's rows and check that the first stays unchanged.

The next table follows a normal visit starting with the two star groups. The two directions of each operation use separate means. Reopening creates fresh sighting components.

| Action | Sightings | Earlier reply | Updated reply |
| --- | ---: | ---: | ---: |
| From star to species | 3 | 2,098 | 2,098 |
| From species to star | 3 | 3,175 | 2,348 |
| Reverse order | 3 | 272 | 272 |
| Restore order | 3 | 265 | 265 |
| Fold | 3 | 253 | 253 |
| Reopen | 3 | 2,243 | 2,243 |
| Show detail | 3 | 268 | 268 |
| Hide detail | 3 | 233 | 233 |
| From star to species | 40 | 15,453 | 15,453 |
| From species to star | 40 | 3,690 | 2,863 |
| Reverse order | 40 | 780 | 780 |
| Restore order | 40 | 773 | 773 |
| Fold | 40 | 253 | 253 |
| Reopen | 40 | 13,165 | 13,165 |
| Show detail | 40 | 270 | 270 |
| Hide detail | 40 | 234 | 234 |

Switching from species back to star saves 827 bytes for 40 sightings. The larger group now borrows the single-sighting group's form and supplies its four buttons. This addresses the earlier [regrouping cost](SHEET.md#how-interaction-frequency-changes-the-result). The 40-sighting visit that opens the ordinary page, switches to species and then switches back now totals 69,659 response bytes, down from 72,104. That sum includes one document, its join and both changes. It excludes other assets and request bytes. Ordinary detail edits, reversals, folds and reopens keep the same response sizes.

Every tree join and structural reply uses a temporary table with 64 positions and the last complete position, all unsigned 64-bit integers. A miss can require one more template comparison. A page with a distinct template for each component can pay that cost without saving any bytes. No entry survives the reply. A leaf edit uses the ordinary sparse field path. These measurements concern response sizes. The raw click-to-update times include delays on a shared host and do not establish a latency change.

## Native encoding

The [Blood driver](sharing.blood.in) replaces the server entry point in an isolated copy of Field log. It reopens the same page with a retained projection. It uses the same three or forty labels, root length and token lengths as the browser visit. Star and species both track fields. Plain uses species grouping with one complete string per component, so no component can borrow another's fields. There are six components in the three-sighting star case, seven in the species case, 43 in the full star case and 81 in the full species case.

The measured loop calls `outline_join`, checks success and size, and accumulates a checksum. Its output size excludes the enclosing socket reply. The setup creates the board, groups it, joins once and records the size to check on every iteration. Each row shows earlier → updated per operation. Allocated bytes measure allocator traffic. The table does not measure retained memory.

| Group and sightings | Payload bytes | Allocations | Allocated bytes | Buffer copies | Median µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Star 3 | 6,699 → 5,083 | 1 → 1 | 6,707 → 5,091 | 0 → 0 | 73.7 → 69.3 |
| Species 3 | 8,094 → 4,830 | 1 → 1 | 8,102 → 4,838 | 0 → 0 | 78.5 → 70.3 |
| Plain 3 | 6,791 → 6,791 | 1 → 1 | 6,799 → 6,799 | 0 → 0 | 39.8 → 43.1 |
| Star 40 | 17,468 → 15,850 | 1 → 1 | 17,476 → 15,858 | 0 → 0 | 248.4 → 254.6 |
| Species 40 | 92,018 → 28,331 | 1 → 1 | 92,026 → 28,339 | 0 → 0 | 1086.9 → 418.4 |
| Plain 40 | 76,766 → 76,766 | 1 → 1 | 76,774 → 76,774 | 0 → 0 | 443.1 → 443.4 |

Every join allocated once. The allocator charged the payload size plus eight bytes. The full species join allocates 63,687 fewer bytes and now sends a smaller payload than a plain render of the same index. Plain still avoids retaining field boundaries and comparing templates. With three sightings the plain path spent less time encoding, even though it sent more than either updated structured layout.

Encoding 40 sightings by species took less time in all six pairs. The earlier turn medians ranged from 980 to 1,194 µs and the updated ones from 402 to 445 µs. At the same size the star grouping improved in three pairs and took longer in the other three. Even the flat control that toggles a single star twice at three sightings ranged from 30 to 206 µs across both builds. This shared host makes small timing differences inconclusive.

Each executable gets six turns. Turn order alternates between builds. The timer warms up for three batches, then records nine. Each batch runs 512 small joins or 64 large ones. The same driver also measures 24 pairs of edits in an ordinary flat projection. A pair toggles one star twice or switches from the full list to starred sightings and back. Neither operation changed its allocation or copy counts. Elapsed time is the median of six turn medians. The [raw data](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/tree-sources.json) includes every batch. Payload sizes and counters stayed fixed through all turns. Browser visits and native joins save the same number of bytes independently of the different reply envelopes.

## Reproduce

The development and release builds used Blood 0.0.25, revision `#e480e909`, and the same 13 local packages. The [record](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/tree-sources.json) includes both executable SHA-256 values, the browser and driver versions, raw timings, frame sizes and the two exact source manifests. `--species` sends an ordinary HTTP form before the measured page request. Each operation runs ten warm-up actions and records four more at each size. The [driver](../../tests/pulse/phoenix-bench.mjs) checks component counts and the current DOM after applying the changes. It also checks identity through moves and the retirement of removed sightings.

The baseline uses support packages from `a323a2f1aabdadfe2afa203f228caba13e6d115a` and Pulse, the Field log and the replay package from `7e64d10b24cbd29b89b6a8f77226ac2bee9c1b63`. Explicit file overrides and omissions keep the same upload and replay code and exclude independent work on Pages. The updated build changes only the projection and its tests. The changed adapter and test files match the corresponding inputs at `7f1297d7a5b506a303b34c9237cedf20430b8c25` before and `e2e07d84e1a307e8a45c0c2e04bdf383359f878c` after integration. Both also contain the browser driver used here. The raw browser records preserve the hashes of two local commits before integration. The commands use the shared source history and exact Git blob IDs to verify every input without those local commits. They copy the same locked dependency list. Run from the full checkout that published this report with fresh output directories under `build`. Install the [browser dependencies](../../examples/pulse/phoenix/package.json) and make Chromium available first.

```sh
set -eu
python3 bench/raw.py fetch
python3 - <<'PY'
import hashlib, io, json, subprocess
from pathlib import Path

report = json.loads(Path("bench/replay/tree-sources.json").read_text())
for path, expected in report["driver_blobs"].items():
    actual = subprocess.check_output(["git", "hash-object", path], text=True).strip()
    assert expected == actual, "Run in the checkout that published these results: " + path
driver = Path(report["native"]["driver"])
assert hashlib.sha256(driver.read_bytes()).hexdigest() == report["native"]["driver_sha256"]
data = report["inputs"]
source = {}
for directory in data["source_directories"]:
    group = "feature" if directory in data["feature_directories"] else "base"
    listing = subprocess.check_output(
        ["git", "ls-tree", data[group] + ":" + directory], text=True
    )
    for line in listing.splitlines():
        meta, name = line.split("\t")
        path = directory + "/" + name
        if path in data["omit"] or not name.endswith((".blood", ".css", ".html", ".js")):
            continue
        source[path] = meta.split()[2]

for stage in ("before", "after"):
    inputs = data if stage == "before" else data["after"]
    source.update(inputs["overrides"])
    assert len(source) == inputs["source_count"]
    digest = hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
    assert digest == inputs["source_sha256"]
    dest = Path("build") / ("tree-" + stage)
    dest.mkdir(parents=True, exist_ok=True)
    for directory in data["source_directories"]:
        for candidate in (dest / directory).glob("*.blood"):
            assert str(candidate.relative_to(dest)) in source, "Unexpected input: " + str(candidate)
    for name in ("workspace.blood", "package.lock"):
        (dest / name).write_text(data[name])
    refs = "\n".join(source.values()) + "\n"
    chunks = io.BytesIO(subprocess.check_output(["git", "cat-file", "--batch"], input=refs.encode()))
    for name, ref in source.items():
        sha, kind, count = chunks.readline().split()
        assert kind == b"blob" and ref == sha.decode()
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(chunks.read(int(count)))
        assert chunks.read(1) == b"\n"
PY
export BLOOD_CACHE_MAX_GB=10 BLOOD_THREADS=2 BLOOD_RT_LOCKDEP=strict
for stage in before after
do
  (
    cd "build/tree-$stage"
    taskset -c 0 nice -n 8 blood build phxboard.main --dev --all-errors --frozen -o "../phxboard-field-$stage"
  )
  for action in species regroup index reorder collapse
  do
    taskset -c 0 nice -n 8 node tests/pulse/phoenix-bench.mjs "build/phxboard-field-$stage" 4 --"$action" > "build/levels-$stage-$action.json"
  done
  mkdir "build/rejoin-$stage"
  cp -R "build/tree-$stage/." "build/rejoin-$stage/"
  sed -i '/^pub fn main()/,$d' "build/rejoin-$stage/examples/pulse/phoenix/main.blood"
  cp bench/replay/sharing.blood.in "build/rejoin-$stage/examples/pulse/phoenix/sharing_bench.blood"
  (
    cd "build/rejoin-$stage"
    taskset -c 0 nice -n 8 blood build phxboard.main --release --frozen --all-errors -o "../rejoin-$stage-release"
  )
done
for round in 1 2 3 4 5 6
do
  if [ "$((round % 2))" = 1 ]; then pair="before after"; else pair="after before"; fi
  for stage in $pair
  do
    taskset -c 0 nice -n 8 "build/rejoin-$stage-release" > "build/rejoin-$stage-$round.jsonl"
  done
done
```
