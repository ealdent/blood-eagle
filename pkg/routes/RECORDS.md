# Use a list of records in a verified link

A URL such as `/rates/shared?box[0][units]=2&box[1][units]=7`
describes two separate requests for prices. Explicit positions keep
the fields of each record together if a client interleaves the pairs.
They also let the server reject a missing row instead of guessing
whether two values belong to the same item.

[Phoenix verified routes](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L938-L965)
delegate nested fields to Plug. [Plug’s query guide](https://github.com/elixir-plug/plug/blob/v1.20.4/lib/plug/conn/query.ex#L27-L40)
recommends numbered keys because unnumbered groups such as
`box[][units]` and `box[][region]` are ambiguous. Its
[encoding examples](https://github.com/elixir-plug/plug/blob/v1.20.4/lib/plug/conn/query.ex#L73-L80)
show how an explicitly numbered object represents a list of records.

Use [`FormQuery.encode`](README.md#nested-query-parameters) for an
ordinary JSON object or a list of scalar values. It continues to reject
implicit lists of objects. Use `FormQuery.records` when the application
has an ordered slice of `http.Query` records. Use `Params.records` on a
decoded query or the text fields of a form to recover the records.
The routes and controller packages remain independent.

## Define the record once

```blood
@derive(http.Query)
struct Shipment {
    service: str,
    units: u64,
    @http.Query(name: "care[]") handling: Vec<str> = [],
}

fn link(pages: routes.Links, route_id: u32)
    -> str fails { routes.FormQueryError, routes.LinkError } {
    let requests = [
        Shipment { service: "ground", units: 2, handling: ["upright", "fragile"] },
        Shipment { service: "air", units: 7 },
    ]
    let query = routes.FormQuery.records<Shipment>("box", requests)?
    pages.path_query(route_id, [], query)?
}

fn read(params: controller.Params) -> Vec<Shipment> fails { controller.Error } {
    params.records<Shipment>("box", 4, ["service", "units", "care[]"])?
}
```

Each position is a decimal number starting at zero. The first shipment
contributes `box[0][service]=ground` and `box[0][units]=2`, followed by
`box[0][care][]=upright` and `box[0][care][]=fragile`. The next starts
at `box[1][service]`. Values use the
[Blood HTTP query codec](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/derive_query.blood#L271-L315)
for that field. The alias on `handling` gives the list its explicit
`[]` suffix. A vector without that suffix repeats the plain column name.
In both cases repeated values keep their original order.

The encoder emits rows in slice order and fields in codec order.
There is no additional sort. Use `path_query`, `url_query` or a
[forwarded destination](README.md#composing-forwarded-links) to attach
the result to a checked target. The original `path_with` helpers still
work for one flat query.

Use `filters.with_records<Shipment>("box", requests)?` to append rows
to an existing `FormQuery`. For example, a filter on `region` stays at
the front of the URL. The same method can append a second collection
under a different name. It preserves existing bytes and checks the
field and byte limits on the combined query. Supplying a group that
already has any fields returns `DuplicateKey`, even for an empty
replacement. Start with a fresh query to replace a collection.

## Choose one source

```blood
priv layer QuotePage: http.App {
    fn routes(mut router: http.RouterBuilder) fails { http.RouteConflict } {
        router.add(.Get, "/rates/shared", 42)?
        router.add(.Post, "/rates/shared", 43)?
    }

    fn handle(mut req: http.Request) -> http.Response {
        let limits = controller.Limits { bytes: 1024, fields: 16 }
        let rows = try {
            let params = if req.method() == .Post { controller.form(req, limits)? }
                else { controller.query(req, limits)? }
            read(params)?
        } catch { err => return http.Response.empty(err.status()) }
        if rows.is_empty() { return http.Response.empty(400) }
        let first = rows[0]
        let care = if first.handling.is_empty() { "none" } else { first.handling[0].clone() }
        http.Response.text(200, "count=${rows.len()} first=${first.service} units=${first.units} handling=$care")
    }
}

test "typed records survive a verified link and a form body ignores unrelated query values" {
    let pages = routes.links([
        routes.Route { id: 42, method: .Get, pattern: "/rates/shared", handler: "read" },
    ])?
    let path = link(pages, 42)?
    provide { QuotePage } {
        let shown = http.call(.Get, path, "")
        assert shown.status == 200
        assert std.bytes.to_str(shown.body.as_bytes())? == "count=2 first=ground units=2 handling=upright"
        let header = "Content-Type: application/x-www-form-urlencoded\r\n"
        let body = "box%5B0%5D%5Bunits%5D=8&box%5B0%5D%5Bservice%5D=air"
        let priced = http.call(.Post, path, header, body)
        assert priced.status == 200
        assert std.bytes.to_str(priced.body.as_bytes())? == "count=1 first=air units=8 handling=none"
        let gap = "/rates/shared?box[1][service]=air&box[1][units]=1"
        assert http.call(.Get, gap, "").status == 400
    }
}
```

The handler parses a query on GET, or a form body on POST. For
multipart requests use `index.fields` from the
[bounded multipart reader](../controller/README.md#choosing-a-file-lifetime)
and handle files separately. Neither the encoder nor decoder manages
sessions, verifies permissions or checks domain rules. Values placed in
a URL are public. Keep private drafts, grants and credentials out of it.

## Share a comparison across sessions

The [Postage consumer](../../tests/testkit/shared_rates.blood)
takes a sorted table, publishes the selected service, quantity and
insurance as typed rows and reopens it in a fresh browser context. The
destination accepts only those fields. A service is an enum and the
handler looks up its current price on every visit. Try the
[listener and browser checks](../testkit/endpoint/README.md#share-a-comparison)
to see the same choices reach a worker without the original cookies.

To keep malformed inputs for correction, use
[`Params.review_records`](../controller/README.md#let-the-user-correct-a-row)
with the same record. The [quantity editor](../../tests/testkit/reprice.blood)
checks every row, keeps submitted text and shows prices only after all
quantities pass.

## Bounds and failures

- The encoder accepts a nonempty root and simple field names, with an
  optional terminal `[]` on fields. Embedded brackets would create another
  level. An empty input slice produces an empty query. An individual row
  must emit a field, even when every value is optional. A row cannot
  contain both `care` and `care[]`.
- `FormQueryError` covers invalid names, ambiguous shapes, more than 256
  emitted fields or rows, a decoded name longer than 256 bytes or a query
  larger than 65,536 bytes. The encoder also limits each intermediate
  encoded row to 65,536 bytes after calling its codec. Choose bounded
  records when preparing links. A server can enforce a smaller target.
- `Params.records` requires an explicit maximum row count. A missing
  collection is empty. A gap, leading zero, sign, unnamed row or mixed
  scalar and list spelling fails. An index beyond the application cap
  yields `Error.TooLarge`. The decoder checks the index against the actual
  pair count before allocating positions. A row number orders entries.
  It cannot identify or authorize a stored record.
- Supply exact column names as in `read` to reject unknown fields. An
  empty allowlist delegates field selection to the record's codec.
  Blood’s derived codec ignores unknown fields, rejects duplicate
  scalars unless `last_wins` is explicit, and checks required fields
  and scalar types. The controller returns `Duplicate`, `Missing` or
  `BadInput` without embedding request values in those errors.
- Query and body parsers enforce wire limits first. An optional
  `controller.Limits` after the column names bounds the total number of
  decoded fields, selected names and values, and their combined bytes.
  Numeric keys from the separate `Params.group` API remain ordinary
  object keys, so arbitrary stable keys can still be used for
  [editing nested forms](../views/ROW_EDITS.md).

## Measure a typed comparison

Run `python3 tests/testkit/allocations.py HEAD --records` from the checkout.
The [standalone consumer](../../tests/testkit/bench/records.blood) loads
the routes and controller packages from Git. It also compiles and runs
the GET and POST examples above.

| Operation | Allocations before | Bytes before | Allocations now | Bytes now |
| --- | ---: | ---: | ---: | ---: |
| Encode four records | 46 | 4,376 | 14 | 1,984 |
| Link with prepared query | 1 | 392 | 1 | 392 |
| Read four records | 30 | 5,264 | 15 | 2,416 |
| Review four records and keep text | – | – | 15 | 2,544 |
| Review with one malformed number | – | – | 16 | 2,608 |
| Read absent group | 0 | 0 | 0 | 0 |
| Reject out-of-range position | 0 | 0 | 0 | 0 |

The earlier encoder created a separate string for each row and a
field name for each pair. The current encoder reuses both buffers.
The reader shares a name index across rows with explicit list suffixes
and skips it on scalar rows. Review was added in the same change.
It retains submitted fields for correction. The malformed case
replaces the second quantity with `2+5`.

Each collection has four records and fourteen fields, including two
ordered handling options and a service name with URL delimiters. The
reader starts with decoded pairs and enforces an explicit column list.
Link construction reuses the existing query and checked route table.
These are warm heap counts from five samples on x86-64 Linux with
Blood 0.0.25. They exclude request parsing, response rendering and
network transport.
