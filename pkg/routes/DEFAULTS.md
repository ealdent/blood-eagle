# Typed defaults for matched routes

Use `routes.with_defaults<T>` when several routes start with the same
application state or policy. The result pairs an ordinary declaration
table with a separate `Defaults<T>` lookup. The endpoint, test adapter
or a bare HTTP app can borrow a value using the selected route ID.
A client cannot replace the value with a header, query field or body.

Use [metadata](METADATA.md) for labels that belong in the public route
inventory. Defaults never enter a `Route`, link descriptor or inspection
report. This separation cannot prevent application code from logging or
sending a value. Keep per-user data in the request or session.

## Start with a record

Phoenix merges [scope assigns and private fields](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router/scope.ex#L160-L175)
with [route overrides](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router/scope.ex#L251-L261)
and [prepares the connection](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router/route.ex#L188-L196)
[before the pipeline](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L412-L419).
Here the application decides which fields to inherit and which to
expose to middleware. Use an owned value of a type that implements
`std.Storable`. Choose immutable, shareable settings for a [worker
site](../endpoint/). An override replaces the whole record. Copy or
clone the inherited value and edit just the fields that change.

```blood
priv struct PageRules {
    heading: str,
    limit: u64,
    index: str = "internal-catalog-index",
}

// During startup
let root = routes.Scope { prefix: "/shop" }
let books = routes.Resource { first_id: 20, path: "/books", param: "book",
    controller: "Books", only: .Some([.Index, .Show, .Update]) }
let chapters = routes.Resource { first_id: 100, path: "/chapters",
    controller: "Chapters", only: .Some([.Index, .Show]) }

let base = PageRules { heading: "Catalogue", limit: 40 }
let item = base.clone()
item.heading = "Book"
let nested = base.clone()
nested.heading = "Chapters"
nested.limit = 10
let show = books.actions()?.id(.Show) ?? fail std.NotFound {}
let (table, rules) = routes.with_defaults<PageRules>([
    routes.Group { table: root.resources(books)?, defaults: base,
        overrides: [(show, move item)] },
    routes.Group { table: root.member(books)?.resources(chapters)?, defaults: nested },
])?
```

Register `table` normally. In a matched handler,
`rules.get(req.route_id)` selects the record.

| Request | Heading | Limit |
| --- | --- | --- |
| `GET /shop/books` | Catalogue | 40 |
| `GET /shop/books/7?limit=999` | Book | 40 |
| `GET /shop/books/7/chapters` | Chapters | 10 |

For a mutable starting value, keep the initial assigns in one field of
the record. Copy that field into an [endpoint pipeline](../endpoint/assigns.blood)
at dispatch. The remaining policy fields can stay borrowed for the duration
of the call. Use the actual ID, including the selected GET declaration for
implicit HEAD. PATCH and PUT have separate update IDs. Resolve them with
`actions.id(.Update)` and `actions.id(.Update, .Some(.Put))`.

## Table ownership and cost

* `with_defaults` consumes the groups in order. It checks reserved and
  duplicate route IDs and rejects unknown, repeated and cross-group
  overrides with `routes.DeclarationError`. An empty group with no overrides
  contributes no entries. Register or compile the table as usual to catch
  invalid patterns and HTTP conflicts.
* Pair the lookup with its original table. A missing ID returns `.None`.
  The same numeric ID in a separately mounted child can have another
  meaning. Resolve child defaults after the child matches. A bare ID
  carries no table identity.
* Each nonempty group stores one default plus one value per override.
  A direct index handles compact IDs. Sparse IDs use a map bounded by
  the number of declarations. The table and index are built at startup.
  `get` returns a borrowed view, with no clone or heap allocation. Ordinary
  tables without defaults carry no extra field.

See the [route tests](defaults_tests.blood) for the complete handler and
the effects of HEAD, missing selections, nested resources and query fields.

## Middleware and tests

The [postage app](../../tests/testkit/tariffs.blood) wraps an existing
site with `Defaults<Option<Tariff>>`. A missing ID indicates a wiring
error. An existing ID with `.None` delegates to the original site.
A configured ID supplies the initial price and quantity cap before the
first step. Only the price becomes mutable. A sample shipment overrides
the cap and the starting price while retaining the air service rate.

Use the [comparison driver](../testkit/endpoint/#compare-an-api-with-its-listener)
to check the same declarations with a route-only probe, a full test
dispatch and a two-worker HTTP listener.

## Measure the lookup

Run `python3 tests/routes/path.py HEAD --bench` from a checkout.
The [external consumer](../../tests/routes/allocations.blood) builds
its table and settings first. The dense case alternates IDs 0 and 1.
The sparse case alternates 0 and 4,000,000,000. Each iteration borrows
a default or replacement and reads both numbers and a string length.
On Linux with Blood 0.0.25, both cases measured zero heap allocations
and zero bytes per iteration. The [allocation checks](../../tests/routes/path.py)
enforce these limits. They exclude startup, route matching, rendering
and any cloning chosen by the caller.
