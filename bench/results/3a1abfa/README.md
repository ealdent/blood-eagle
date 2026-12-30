# Updating one nested detail in the Field Log

The [index](../../../examples/pulse/phoenix/README.md#group-sightings-in-the-index) groups sightings into a three-level Pulse tree. A user toggles one detail button. Both versions update one leaf, keep every other sighting intact and render the same number of initial document bytes. The later build also tells the Phoenix client which parts inside that leaf changed.

## Bytes sent

The [first build](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3a1abfa/plain.json) renders the detail as one field. The [second](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/3a1abfa/fields.json) preserves the substitutions inside it with [`Rendered.nest`](../../../pkg/pulse/nested.blood). The table counts UTF-8 bytes in the initial HTTP document and in each WebSocket message payload. Script downloads and transport framing are separate.

| Sightings | Initial document | First join | Join with nested fields | Mean first reply per toggle | Mean reply with nested fields |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 5,721 | 5,631 | 5,878 | 885.5 | 250.5 |
| 40 | 34,597 | 38,420 | 16,355 | 888 | 252 |

The three-row join costs 247 extra bytes. Its first toggle saves an average of 635 bytes. At forty rows, shared static content saves 22,065 bytes on the join and the mean detail reply shrinks by 72%. The browser keeps the existing species label and hidden form fields when those values stay unchanged.

## State kept by the server

The projection keeps the sealed markup and [two 32-bit offsets](../../../pkg/pulse/rendered.blood) for each field. The driver reconstructs the lengths from the initial join, following shared templates. The figures cover additional projected content only. They exclude allocator overhead, unused capacity, the component tree and other session state. They do not measure resident memory.

| Sightings | Projected markup | Offset pairs | Markup plus offsets |
| ---: | ---: | ---: | ---: |
| 3 | 4,302 bytes | 83 | 4,966 bytes |
| 40 | 30,045 bytes | 601 | 34,853 bytes |

For a page that rarely changes, consider keeping the complete sealed fragment as one field. For repeating cards or frequent updates, the nested representation can reduce transfer. If a substitution does not contain the complete inner HTML or expansion would exceed 64 slots, the existing boundaries remain authoritative.

## Reproduce

Build `aff979e` and `3a1abfa` in separate checkouts. The reports retain the exact development branch IDs `9340091` and `e65b96f`. The corresponding integrated commits include unrelated naming changes such as the class for a star button on the main page.

```sh
npm ci --prefix examples/client --ignore-scripts
npm ci --prefix examples/pulse/phoenix --ignore-scripts
blood build phxboard.main --dev -o build/phxboard
CHROMIUM_PATH="$(command -v chromium)" node tests/pulse/phoenix-bench.mjs build/phxboard 20 --index
```

The [driver](../../../tests/pulse/phoenix-bench.mjs) ran on Blood 0.0.25 with Chromium 156, Phoenix 1.8.19 and LiveView 1.2.0. It discarded ten warmups per page and checked that each of the next twenty clicks targeted a single component and produced the expected state. Click-to-DOM timings in the reports include browser scheduling on a shared host. Median latency rose from 24.5 to 33.6 ms with three sightings and fell from 56.8 to 29.1 ms with forty. Use the byte counts for this comparison. A dedicated timing run would be needed to attribute either latency change to the renderer.
