# Grouping file inputs on a Pulse page

[This replay](file_form.blood) runs selection, authorization, a channel
join, one 12,288 byte chunk per file, final progress and consumption. A
page with two controls can submit either one or both. The form checks
the shared byte budget, routes each packet to its control and verifies
all selected files before handing any bytes to the application.

| Submission | Allocations | Heap bytes | Buffer copies | Median µs |
| --- | ---: | ---: | ---: | ---: |
| Single independent control | 4 | 12,392 | 0 | 0.78 |
| One of two controls | 4 | 12,392 | 0 | 2.06 |
| Both controls | 8 | 24,784 | 0 | 3.34 |

The group adds no measured allocations per file in this run. Times
include contention from other builds on this Linux host. Use the
[raw samples](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/replay/file-form-25.json) to inspect the spread. This fixture
reuses decoded packets, an example ticket and initialized controls.
It excludes decoding, secure ticket generation, rendering, transport,
storage and the browser. The checksum checks the length and first byte
of each file. Real grants need fresh, single-use tickets.

Run on Blood 0.0.25 from the repository root.

```sh
blood bench bench/replay --frozen -k file_form_ --samples 15 --min-ms 85 --warmup-ms 35 --json
```
