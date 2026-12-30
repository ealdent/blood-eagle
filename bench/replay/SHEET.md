# A print action in a nested toolbar

[Field log](../../examples/pulse/phoenix/outline_sheet.blood) lets the reader print a list in its displayed order. Its native form already works over HTTP. LiveSocket first asks the owner to check the selected group and signal the [same submission](../../pkg/pulse/phoenix/TREE.md#hand-one-component-form-to-http). Both paths recheck the current group and its order before returning the printable sheet.

## What changed on the wire

The first run used the existing **Show all details**, **Hide all details** and **Reverse order** buttons. The second added **Print group** and the optional form handoff attribute. Reversing the list changed the order button's text and value, plus the print action's value. The entire toolbar was one substitution. Sending those changes also repeated two unchanged buttons.

The **nested** renderer exposed all the individual button substitutions to the group template. That kept two whole buttons and the shared markup out of each reorder. An absent toolbar then had a different layout. Folding the group resent the form and its stable fields. Reopening also resent the whole template.

The **keyed** renderer used one list inside a stable template. Each action used the same button layout, a key, a label and an associated form. Reordering changed fields in the order and print buttons. Folding the group removed every button. The ordinary HTTP form still works with scripts disabled.

| Layout | Rows | Document | Join | Offset pairs | One detail | Regroup | Reorder | Collapse | Reopen |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original groups | 3 | 6,315 | 6,670 | 85 | 250.5 | 2,180 | 746 | 241 | 2,171 |
| Print action | 3 | 6,492 | 6,916 | 91 | 250.5 | 2,286 | 932.5 | 241 | 2,369 |
| Nested buttons | 3 | 6,492 | 7,114 | 109 | 250.5 | 2,798.5 | 239.5 | 1,111 | 3,437 |
| Keyed buttons | 3 | 6,489 | 6,790 | 119 | 250.5 | 2,636.5 | 268.5 | 253 | 2,243 |
| Original groups | 40 | 35,191 | 17,402 | 603 | 252 | 9,096.5 | 1,254 | 241 | 13,056 |
| Print action | 40 | 35,405 | 17,685 | 646 | 252 | 9,221 | 1,440.5 | 241 | 13,291 |
| Nested buttons | 40 | 35,405 | 17,883 | 664 | 252 | 9,733.5 | 747.5 | 1,113 | 14,361 |
| Keyed buttons | 40 | 35,402 | 17,559 | 674 | 252 | 9,571.5 | 776.5 | 253 | 13,165 |

The document column counts initial HTTP response body bytes. The join column counts LiveSocket reply bytes for the initial page. The offset count includes rendered dynamic values and a boundary for each retained row. It excludes literal strings, allocation overhead and the key indexes. All remaining cells show mean WebSocket reply bytes per action, excluding transport framing. They measure updates to the page containing the new action. They exclude a print submission's separate HTTP request and resulting document.

A detail operation changes one sighting. Regrouping switches between one group per species and two groups by star. Reorder alternates the direction of just the larger group. Collapse closes that group and retires its children. Reopen mounts fresh children. The other group's one sighting stays mounted. A 40-row case therefore reopens 39 children.

## How interaction frequency changes the result

The following examples add one document body and join reply to the measured responses for each pair of actions. The open-only row contains no updates. These are sums of independent warm-state measurements. They exclude other assets, HTTP and channel requests, protocol headers, compression and transport framing.

| Actions after opening | Rows | Whole toolbar | Nested buttons | Keyed buttons |
| --- | ---: | ---: | ---: | ---: |
| Open the group index | 3 | 13,408 | 13,606 | 13,279 |
| Open the group index | 40 | 53,090 | 53,288 | 52,961 |
| Reverse and restore | 3 | 15,273 | 14,085 | 13,816 |
| Reverse and restore | 40 | 55,971 | 54,783 | 54,514 |
| Fold and reopen | 3 | 16,018 | 18,154 | 15,775 |
| Fold and reopen | 40 | 66,622 | 68,762 | 66,379 |
| Regroup and switch back | 3 | 17,980 | 19,203 | 18,552 |
| Regroup and switch back | 40 | 71,532 | 72,755 | 72,104 |
| All three pairs | 3 | 22,455 | 24,230 | 21,585 |
| All three pairs | 40 | 87,945 | 89,724 | 87,075 |

The [example](../../examples/pulse/phoenix/outline.blood) uses keyed buttons. At 40 sightings the join saves 126 bytes. Folding costs 12 additional bytes and reopening saves 126. The combined example saves 870 bytes compared with the original whole-toolbar print form. One reorder saves 664 bytes. Changing one sighting sends the same number of bytes in all layouts.

Regrouping is an exception. Switching from species back to two groups sends 701 additional bytes. The measured encoder did not reuse a sibling's template in a newly mounted group with a list. An open, regroup and switch back therefore cost 572 extra bytes. With that encoder, an application dominated by that pattern could prefer one substitution for the whole toolbar. The [later comparison](SHARING.md) addresses this cost by reusing the enclosing form even when its list differs.

The nested renderer sent the fewest bytes for repeated reversals. A page that regularly hides or remounts its controls pays for those layout changes. Choose plain HTML when the extra storage and per-render allocation costs outweigh the expected transfer savings.

See the [native comparison](NEST.md) for the server cost of keeping row identities. On the measured implementation the keyed toolbar with four actions allocated 2,888 more bytes per render than the whole toolbar and 2,232 more than the nested layout. All three had zero buffer copies after the parent-index fix. The measurements exclude the cost of diff encoding and delivery. The application now passes each label and action together to the button helper. The native fixture supplies the same values separately.

## Reproduce

Build each checkout with Blood 0.0.25, revision `#e480e909`. Run from the repository root with the [example's pinned browser dependencies](../../examples/pulse/phoenix/package.json) and Chromium available. The collapse driver arrived with these trials. To measure older executables, invoke them from this checkout so all four use the same collapse checks.

```sh
set -eu
mkdir -p build
blood build phxboard.main --dev --frozen -o build/phxboard
for action in index regroup reorder collapse
do
  node tests/pulse/phoenix-bench.mjs build/phxboard 4 --"$action" > "build/$action.json"
done
```

The [driver](../../tests/pulse/phoenix-bench.mjs) sends ten warmup actions and records four more for each size and operation. It checks the number of patched components, the displayed order and stable sighting IDs. Reopening a group remounts its children with fresh component IDs. The other group retains its child. The same four fixtures use the unmodified Phoenix LiveView 1.2.0 client on Chromium 156.0.8078.79. The [individual frame sizes](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/sheet-wire.json) include raw click-to-update times, executable SHA-256 identifiers and the driver and source revisions. These development builds ran on a shared host. The comparison concerns payload sizes only.

- **Original groups** matches the Field log sources at `687470a85000a5a00d23f90b40520f52e6259237`. The measured executable preceded a final test assertion correction.
- **Print action** matches the Field log sources at `c323c99bac9ed054d880cd7e4eec1f37815f1a09`.
- **Nested and keyed buttons** use the four-file patches against the Print action sources in the [measurement record](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/sheet-wire.json). The keyed run also used the parent-index [merge fix](NEST.md) and the isolated component test helpers. The record lists the exact additional source blobs. In a separate checkout of the Print action revision, apply the relevant `patch_vs_print_action` from `cases.tracked` or `cases.keyed`. For the keyed variant also take the six `additional_sources` from their named revisions.

The recorded local workspaces omit independent changes in the integrated commits. The Field log application sources and the tree and form encoders match the first two listed integrations. The record lists differences in Pulse, including changes to upload handling and the separate Pages adapter. These operations exercise neither upload handling nor Pages.
