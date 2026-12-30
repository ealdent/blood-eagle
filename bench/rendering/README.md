# Rendering pages and form controls

## Illustrated pages

The [fixtures](artwork.blood) run against Blood Eagle's public [views](../../pkg/views/) API.
They render complete documents with inline CSS and SVG. The dashboard fixture
takes a longship illustration prepared before the first timed iteration. It
measures the shared frame independently of the application collecting samples
or authorizing a request.

| Operation | Heap allocations | Heap bytes |
| --- | ---: | ---: |
| Welcome | 36 | 96,680 |
| Copy the prepared welcome document into an owned response string | 1 | 32,776 |
| Missing page | 23 | 76,960 |
| Service unavailable | 23 | 76,960 |
| Dashboard frame and supplied content | 19 | 90,032 |

[Blood 0.0.25 report](https://github.com/ealdent/blood-eagle-benchmarks/blob/0fd17fd743dcd3985ff48f95d43888d3f766d209/bench/rendering/blood-25.json). These totals include temporary
allocations and unused string capacity. The wire sends only the bytes in the
finished document. Preparing the welcome page once trades persistent memory
and startup work for fewer allocations per request. Each response still owns
its string. The dashboard page can change on every request.

Run this package separately from the large layer suite to keep the generated
benchmark driver small. The saved report used just this package and its view
dependency in a temporary workspace, on a host running concurrent builds.
Use the allocation counts for comparisons. Latency needs an idle host.

```sh
blood bench bench/rendering --frozen --min-ms 100 --samples 9 --warmup-ms 20 --json > rendering.json
python3 bench/allocations.py --artwork rendering.json
```

## Render an ordered select

[The option fixtures](options.blood) prepare forty choices before the
timed loop, render the same labeled select and consume the response
length. The first two fixtures emit the same HTML. The metadata case
includes one extra escaped data attribute per option. Applications can
reuse the prepared choices, since each render computes selection from
the current form.

| Prepared choices | Heap allocations | Heap bytes |
| --- | ---: | ---: |
| Existing `Field.select` | 9 | 6,472 |
| Ordered `Field.select_items` | 9 | 6,472 |
| Ordered with metadata | 10 | 12,624 |

These counts are per complete field on Blood 0.0.25 over seven samples.
They include building the label and input markup. Preparing and storing
the list has a separate cost. The ordered type carries validated extra
attributes for each option. Use a simple `Choice` when individual options can come
before all the groups. See [the select APIs](../../pkg/views/README.md#mix-individual-choices-groups-and-separators).

```sh
blood bench bench/rendering --frozen --samples 7 --warmup-ms 20 --min-ms 10 --json > controls.json
```

## Decode nested form edits

[The row fixtures](rows.blood) use the same draft as the
[layer benchmark](../layers/views_nested.blood). Forty books each have a
stable order marker, a title, an author and a checkbox fallback. Half the
checkboxes are checked. The editable versions add a single named submitter.
The fixture checks the result count and the first stable key on every
iteration. Each measurement starts with decoded name and value pairs.

Nine samples on Blood 0.0.25 returned the following allocation counts.
These include the resulting rows and intermediate storage. They exclude
HTML rendering, request parsing and persistence.

| Submission | Heap allocations | Heap bytes |
| --- | ---: | ---: |
| Fixed 40 rows | 48 | 17,536 |
| Move the second row to the front | 48 | 17,536 |
| Drop the first row | 48 | 17,536 |
| Add a row at the front | 48 | 17,536 |
| Fixed 3 rows | 11 | 1,776 |
| Append a fourth row | 11 | 1,776 |
| Fixed 32 rows | 40 | 14,016 |
| Append a 33rd row | 40 | 14,016 |
| Fixed 64 rows | 72 | 26,560 |
| Append a 65th row | 72 | 26,648 |

Carrying the optional form owner takes one extra word per path, including
in ordinary forms. Compared with the earlier decoder this added 128 heap
bytes for three rows, 512 bytes for 64 and 520 bytes for 65. Other rows in
the table stayed within their existing buffer capacities. Allocation counts
stayed the same.

A separate test before form owners compared reserving the known row count
with reserving one extra slot. With the known count alone the allocator provided enough spare capacity at 32 and 40 rows on this
x86-64 host. At 64 the next append caused a second allocation for a
larger buffer, raising the operation to 73 allocations and 36,296 bytes.
Reserving one extra slot for a permitted insert saved one allocation and
10,168 bytes at that boundary. The 32-row and 40-row counts stayed the
same. The decoder can reserve the requested count directly without
assuming any particular allocator size class.

Rerun the package with the command above. The [row policy](../../pkg/views/ROW_EDITS.md)
controls which structural edits to allow. Longer names and values can
allocate separately. The fixture uses short text and a single checkbox
fallback. The test host also ran other builds, so these comparisons
use allocation counts only.

## Render detached controls

The [control fixtures](detached.blood) use four editable rows with an order
marker, units field, hidden checkbox fallback, checkbox and remove button
in each row. The builder sets up the form, group path and row values before
timing. Each iteration builds the HTML and consumes its length. The detached
fixture verifies twenty `form="shipment"` attributes before measuring.

| Four rows | Heap allocations | Heap bytes |
| --- | ---: | ---: |
| Inside the form | 118 | 29,904 |
| Explicit owner | 120 | 30,816 |

Each attribute including its leading space adds 16 bytes to this HTML,
or 320 bytes total. The heap totals include temporary attribute storage
and string capacity. Longer form IDs can change both totals. The table
uses nine samples on Blood 0.0.25 on a shared host, so compare allocations
only.

```sh
blood bench bench/rendering --frozen --samples 9 --min-ms 25 --warmup-ms 25 --json > rendering.json
python3 bench/allocations.py --artwork rendering.json
```
