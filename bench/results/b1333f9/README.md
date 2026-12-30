# Route lookup, reusable links and forwarded bodies

This receipt covers local operations on Linux x86-64 with Blood 0.0.25.
The four-CPU build host also ran other compiler jobs. Use the allocation
counts for comparisons. Scheduling noise affects medians and especially
tail times. No network or application database is involved.

Routing sources and these fixtures match `b1333f9`. Run from the repository root.

```sh
blood bench bench/layers --frozen -k route_ --samples 19 --min-ms 320 --warmup-ms 70 --json
```

[Raw results](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/results/b1333f9/routing.json) include all matching benchmarks, timing
batches, iteration counts and checksums. Each fixture below had a
nonzero checksum.

| Local operation | Median ns | p95 ns | Allocations | Heap bytes |
| --- | ---: | ---: | ---: | ---: |
| Own positional captures | 929 | 3,534 | 1 | 104 |
| Borrow a named capture | 91 | 175 | 0 | 0 |
| Read a typed integer | 126 | 503 | 0 | 0 |
| Encode and sort five form fields | 3,106 | 5,181 | 15 | 928 |
| Reuse their encoded query | 568 | 1,930 | 1 | 136 |
| Encode four prefix fields per book | 2,343 | 4,818 | 2 | 176 |
| Reuse the bound prefix | 844 | 2,255 | 1 | 104 |
| Forward and retain the parent request | 4,634 | 40,248 | 2 | 90,184 |
| Forward the same request in place | 245 | 2,005 | 0 | 0 |

## What was timed

[Owned resolution](../../layers/routes.blood) and [route information](../../layers/route_info.blood)
alternate between two targets in one 128-route table. The first owns
the captured string vector. The second borrows the declaration and
encoded parameter until the target or matcher goes out of scope.
The typed case also converts the value to an unsigned integer.

[The filter links](../../layers/form_query.blood) start with the same JSON
tree and verify a path on each iteration. Reuse moves encoding and
sorting outside the timed loop. Setup checks the encoded request with
Blood's HTTP parser and the controller's group decoder.

[The book links](../../layers/prefix.blood) vary the book ID under one
locale, organization, branch and shelf. The bound case moves encoding
of the four shared fields outside the loop. Both still resolve each
target against the full router and compare the two variants in setup.

[The forwarding fixtures](../../layers/forward.blood) dispatch a buffered
64 KiB POST through a parent and child router. The child checks the
selected ID, parameter and body length. Only the copying variant keeps
the original request available for parent middleware. The terminal
variant leaves the child's match in the request. The copying case
recorded one buffer copy. Its heap total includes reserved capacity
and routing metadata as well as the 65,536 payload bytes. The in-place
case recorded no buffer copies.
