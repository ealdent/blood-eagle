# Answering a Pulse hook without a render

A connected editor can [ask one question](../../pkg/pulse/phoenix/PAGES.md)
without advancing the version that guards its next submit. For a hook
that counts the displayed rows, the read-only path avoided four heap
allocations (736 bytes) per reply at both page sizes.

| Rows | Reply path | Median ns | Allocations | Heap bytes |
| ---: | --- | ---: | ---: | ---: |
| 1 | Empty sync and reply | 1,802 | 4 | 736 |
| 1 | Query | 176 | 0 | 0 |
| 40 | Empty sync and reply | 2,314 | 4 | 736 |
| 40 | Query | 194 | 0 | 0 |

[Source](query.blood) · [Raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/query-25.json)

Both paths decode the same previously built hook packet, check its
target and name, read the frame length and encode a reply. Each iteration
checks the exact JSON and contributes its length to the checksum. The
baseline constructs an empty patch for the current version and passes
it to the usual event reply encoder. The query validates the projection
against that version and encodes the return value directly.

These numbers cover an in-memory projection. Registry lookup, channel
workers, application validation, networking and the browser are outside
the loop. The build host was shared. Scheduling affected the tail and the
medians are illustrative. The allocation counts apply to this small
numeric result. Returning field errors can still allocate.

## Reproduce

Use Blood 0.0.25 on Linux x86-64. The measured framework was
`c6036926`
with this directory's `query.blood` and `package.blood`.

```sh
blood bench bench/replay --frozen -k hook_ --samples 9 --warmup-ms 20 --min-ms 50 --json
```
