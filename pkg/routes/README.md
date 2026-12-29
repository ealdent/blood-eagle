# Routes

A `Route` declares its ID, method, pattern and handler. Register a table with
`register` in a Blood HTTP application, or call `compile` once and reuse
`resolve` with your own requests. The router matches literals, then inline
patterns like `/files/{id}.json`, then `{param}`, then a terminal `*rest`.
Captures stay percent-encoded. A GET route also accepts HEAD unless a more
specific HEAD route exists. The request method is checked **after** the path,
so POST to a GET-only literal returns 405 even when a less specific parameter
route accepts POST. Trailing slashes are distinct.

The bounded endpoint calls `register_bounded` to put each handler on a worker.
Set `inline_handler` only when all its steps are short and nonblocking.
`max_body` sets a per-route byte ceiling within the listener's own limit.
`index(table).find(id)` returns the corresponding table slot. Build the index
once and keep the declarations in the same order. Router compilation rejects
duplicate IDs, ambiguous patterns and more than 16 captures.

| Task | Start here |
| --- | --- |
| Add resources, methods or middleware | [Declare the table](#building-a-table) |
| Send a browser POST to the real PATCH, PUT or DELETE action | [Choose form targets](FORM_METHODS.md) |
| Attach application labels to routes and inspect navigation policy | [Route metadata](METADATA.md) |
| Start a request with typed settings for its scope or action | [Route defaults](DEFAULTS.md) |
| Recover the selected handler and path fields | [Match a target](#matching-outside-a-handler), [use a component list](#matching-a-component-list) |
| Assert a link or redirect behind a proxy or mount | [Check a public redirect](#check-a-public-redirect) |
| Build a link with path fields or filters | [Checked paths](#checked-paths-and-parameters), [nested queries](#nested-query-parameters) |
| Serve requests under a locale, tenant or proxy | [Bound prefix](#reusing-a-locale-tenant-or-parent-key), [public directory](#public-directories-and-static-urls) |
| Share a listener or mount a child application | [Forwarding](#forwarding-to-an-application), [virtual hosts](#host-dispatch-and-diagnostics) |
| Review a child application under its mount | [List declarations](#list-a-forwarded-table), [explain a link](#explain-one-link-through-every-mount), [match a request](#follow-a-request-through-child-tables) |
| Import or publish an API | [Typed services](#typed-service-routes), [OpenAPI](#openapi) |

## Matching outside a handler

When the caller needs both a declaration and named parameters, build a
`Matcher` once and pass it encoded, origin-form targets. This serves the
[Phoenix route information use case](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/router/routing_test.exs#L492-L547)
without running middleware or the handler.

```blood
let book = routes.matcher(move table)?
let target = "/api/books/5/chapters/11?id=99"
if book.route_info(.Head, target) is .Matched(hit) {
    assert hit.route.handler == "Library.Chapters.show"
    assert hit.route.method == .Get && hit.method == .Head
    assert hit.route.pipelines == ["session"]
    assert hit.capture<u64>("book_id")? == 5
    assert hit.capture<u64>("id")? == 11
}
```

The native matcher selects a declaration ID, the index locates its table
slot, and `hit.route` borrows the declaration. `hit.field("id")` and
`hit.param(1)` borrow the encoded value from the original path. Use
`hit.len()` for the count. The query never supplies a path field.
Keep the matcher and target alive while using the result. The lookup
and raw-field access have zero-allocation budgets. To retain captures
independently, decode selected values with `hit.capture<T>` or use
`resolve` for an owned vector of positional, percent-encoded captures.

The matcher also exposes `book.declarations()` in registration order,
`book.router()` for the underlying native router and `book.inventory()`
for a checked listing. Inside a handler dispatched from this table, use
`book.declaration(req.route_id)` to read the selected metadata without
routing a second time. These borrowed views keep the index and table
in sync. The native router uses ordinary in-memory dispatch. Use
`register_bounded` with the declarations for a bounded HTTP listener.

For a terminal `*rest`, `hit.segments("rest")?` splits on path separators
and decodes each component once. An empty tail gives an empty vector.
A final slash after a nonempty tail contributes a trailing empty item.
In an HTTP handler reuse the server match via `urls.segments(req, "rest")?`
or `urls.capture<T>(req, name)?`.

`RouteLookup` distinguishes a matched declaration from `WrongMethod`
(405 with `allow`), `Missing` (404), `BadTarget` (400) and `Options`
(204 for `OPTIONS *` with `allow`). `sites.route_info(host, method,
target, sni)?` checks Host and the TLS server name first and reports the
configured pattern in `hit.host_pattern`. The host router retains its
global ID index after checking ID uniqueness. This costs one local slot
per route and avoids a linear scan during repeated inspection.

Use `book.inspect(method, target)`
or `sites.inspect(host, method, target, sni)` for redacted declaration
JSON. An inspection remains a path lookup. Use `route_info` when malformed
targets and `OPTIONS *` must be distinguished.

[The matching benchmarks](../../bench/layers/route_info.blood) use
the same 128 routes and alternating request targets as
[owned resolution](../../bench/layers/routes.blood). When callers need
ownership, `resolve` reserves one slot per capture. For this one-field
fixture the measured heap size fell from 104 bytes to 32 bytes while
using one allocation. The borrowed operations used no heap allocations.

### Check a public redirect

Use `Matcher.published` to test where a published link or redirect will
go, including the public directory removed by a proxy and a specific
shop, locale or tenant. This covers the router lookup in
[Phoenix.ConnTest.redirected_params and path_params](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L575-L637).
The caller supplies the router, method, expected ID and trusted origin.

The [postage application](../../tests/testkit/postage.blood) issues a
303 to `https://postage.example:8443/edge/shops/A%2BB/quotes/7?tag=app&tag=m%20%23#rate%201`.
Here `site.shops` is the parent link table, `site.pages` matches the
child routes, and `site.base` is the configured public origin and
`/edge` directory. The [test](../../tests/testkit/postage_tests.blood)
checks the redirect before sending a second, local request.

```blood
let location = testkit.redirected_to(receipt, 303)?
let shop = site.shops.bind_mount(20, [("shop", "A+B")])?
let root = routes.Script.root()
let script = root.enter(shop)
let hit = site.pages.published(.Get, location, 13, .Url(site.base), script)?
assert hit.info.captures<QuotePath>()?.units == 7
assert hit.query() == .Some("tag=app&tag=m%20%23")
let shown = client.get(hit.request_target())?
```

- `request_target()` borrows the path and query seen by the outer
  application, here `/shops/A%2BB/quotes/7?tag=app&tag=m%20%23`.
  The checked fragment stays in the browser. `local_target()` builds the
  child target `/quotes/7?tag=app&tag=m%20%23` when needed.
- `query()` borrows the original bytes, preserving order, repeated keys
  and escapes. It distinguishes an absent query from an empty `?`.
  Path captures come only from the matched declaration.
- Omit the script for a standalone table. The default `.Local` accepts
  an application path. Choose `.Directory(dir)` or `.Path(base)` for a
  public path, `.Url(base)` for an absolute URL. Prefixes must match
  exactly on a path boundary, including the configured scheme, port
  spelling, escaped tenant values and directory. No URL authority or
  Host header sets the trusted base.
- For a host table, `sites.published(.Get, location, 13, base, sni)?`
  selects the site from the configured base and checks the optional TLS
  server name. Use a [named site's base](#publishing-a-typed-path-on-a-named-site)
  to fix a single origin even under a wildcard.
- Every bound parent and the leaf must select the expected route. A
  literal sibling produces `LinkError.Shadowed`. A bare mount and its
  slash form can both reach the child root through different parent IDs.
  Empty interior segments, raw or escaped dot segments, malformed escapes
  and ambiguous authorities fail the check. A route's encoded-slash
  policy still applies.

Keep the matcher and location alive while using the result. This
operation runs no handlers, custom matchers, middleware or permission
checks. Send the checked target to exercise those separately. For 307
and 308, choose the original method and supply its body again.

The [external application benchmark](../../tests/routes/allocations.blood)
checks two alternating URLs under a configured origin, directory and two
bound mounts. Reading the request target, query and typed numeric report
ID together used **zero heap allocations** per warm lookup on Blood
0.0.25. The measurement excludes building the tables, binding the mounts
and constructing an owned child target. Run
`python3 tests/routes/path.py HEAD --bench` to check this budget.

### Matching a component list

When a transport has already split the path, pass those components to
[`segment_path`](joined_segments.blood). Choose `.Decoded` for literal text
or `.Encoded` to keep existing escapes. A raw target can go straight to
`route_info`.

```blood
let path = routes.segment_path(["api", "books", "5", "chapters", "11"], .Decoded, 4096)?
let result = book.route_info(.Get, path)
```

Keep `path` alive while inspecting `result`. The optional byte limit counts
slashes and percent escapes. Use `segment_path_into` to reuse a buffer
between lookups. For outbound links `urls.from_segments(id, parts, format)?`
checks the route ID before returning a `Destination`. See the
[component examples](../../docs/segmented-routing.md) and
[tests](joined_segments_tests.blood) for host selection, trailing slashes,
encoded separators and wildcard captures.

### Follow a request through child tables

Use [`route_through`](mounted_lookup.blood) for a client that supplies its
own request type. Pass the method, raw request target and an ordered chain
of child matchers. Each `first_id` identifies a `Scope.forward` declaration in
the preceding table. Keep the matchers, chain and target alive while
reading the result.

```blood
let mounts: [routes.CheckMount; 1] = [
    routes.CheckMount { first_id: 200, child: books },
]
let target = "/branches/east/library/api/books/7?id=99"
let .Reached(selected) = branch.route_through(.Get, target, mounts) else {
    return assert false
}
if selected.result is .Matched(hit) {
    assert selected.depth == 1 && hit.route.id == 31
    assert hit.capture<u64>("id")? == 7
    assert hit.field("branch").is_none()
}
```

Dispatch on the **depth and local ID together**. In the [branch example](../../examples/standalone/branches.blood),
the branch at depth 0 chooses its featured book. The index at depth 1
handles ordinary lookups. Both can use the same numeric IDs. Only the
selected table's captures remain. The matcher borrows child paths from
the original path and uses `/` for a bare mount. Queries cannot supply
captures. Decode and validate query values separately. The method stays
intact, including HEAD across a GET fallback.

| Operation | Result for `/branches/east/library/api/books/featured` |
| --- | --- |
| `branch.inventory_through(mounts)?` | The child declares `featured` under this prefix. |
| `branch.explain_link(example, mounts)` | The link misses its intended mount because `branch_pick` wins at depth 0. |
| `branch.route_through(.Get, featured, mounts)` | `result` is the actual `branch_pick` match at depth 0. |

The outer result separates routing outcomes from wiring and host errors.

* `.Reached(selected)` identifies the table that decided the request. Its
  `result` can be a match, miss, method mismatch, bad target or `OPTIONS *`.
  Raw targets reject fragments.
* `.Invalid(mount)` identifies a selected forward with a mismatched
  `first_id` or broken pair. `mount.depth` identifies its parent table.
* `.Rejected(error)` reports host or TLS name rejection with the same
  status as `Hosts.route_info`. Only a host-aware lookup returns this case.

A selected forward follows the next supplied mount. When the chain ends
on a forward, the result is that forward's own declaration. A more
specific sibling needs no child lookup. The caller chooses which child
belongs to a forward and owns all middleware, policy checks and handlers.
`warn_on_verify` only affects link checks.
In an HTTP handler the server already selected the parent. Use the
[HTTP forwarding functions](#forwarding-to-an-application) to pass on
the buffered request and enforce the child's body limit.

For `sites.route_through(host, method, target, mounts, sni)` the root site
is checked first. `selected.host_pattern` retains its configured pattern
through the chain. A child has no host selector of its own. Captures
contain request data. Use [a redacted explanation](#explain-one-link-through-every-mount)
for diagnostics. See the [matching tests](mounted_lookup_tests.blood)
for repeated IDs and field names, nested mounts, rejected targets
and comparison with HTTP dispatch.

## Building a table

The [Phoenix resource conventions](https://hexdocs.pm/phoenix/1.8.19/Phoenix.Router.html#resources/4)
expand to ordinary Blood values. No pipeline names or handlers are looked up
globally. The application still owns its middleware and dispatch functions.

```blood
let api = routes.Scope {
    prefix: "/api", handler_prefix: "Library", presentation: "json",
    through: [routes.Pipeline {
        name: "session", steps: ["load_session", "require_user"],
        services: ["Sessions"],
    }],
    max_body: .Some(65536),
}
let books = routes.Resource {
    first_id: 20, path: "/books", controller: "Books", param: "book_id",
    source: "app/books.blood", focused_test: "book actions",
}
let table = api.resources(books)?
let chapters = api.member(books)?
table.append_move(chapters.resources(routes.Resource {
    first_id: 41, path: "/chapters", controller: "Chapters",
    only: .Some([.Show, .Update]),
})?)
let router = routes.compile(table)?
```

`GET /api/books/5/chapters/11` selects ID 44 with captures `["5", "11"]`.
The session pipeline expands to two ordered steps before
`Library.Chapters.show`. Use `inspect(table, .Get, target)` to see the
pipeline names, steps, dependencies, selected declaration, source hints and
limits. This JSON includes only declared metadata, never the query or captured
values. Include only public information in the declaration.

### Keep parent and child IDs distinct

A parent and a child can each use `id` for their own actions. For example,
[Phoenix names the parent key in the child path](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L1163-L1178).
[Blood requires one name at each shared path position](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/router.blood#L827-L845).
Register that position as `library_id`. Call `with_member_key` on the
compiled links to use `id` locally for direct library actions.

```blood
let root = routes.Scope {}
let libraries = routes.Resource {
    first_id: 100, path: "/libraries", controller: "Libraries",
    only: .Some([.Show]), param: "library_id",
}
let table = root.resources(libraries)?
let branch = root.member(libraries)?
table.append_move(branch.resources(routes.Resource {
    first_id: 120, path: "/books", controller: "Books", only: .Some([.Show]),
})?)
let catalog = root.collection(libraries)?
table.push(catalog.route(routes.Route {
    id: 90, method: .Get, pattern: "/featured", handler: "Libraries.featured",
})?)
let registered = routes.links(table)?
let urls = registered.with_member_key(root, libraries)?
assert urls.path(103, [("id", "204")])? == "/libraries/204"
assert urls.path(123, [("library_id", "204"), ("id", "718")])? == "/libraries/204/books/718"
```

| Request | Registered captures | Names in `urls` |
| --- | --- | --- |
| `GET /libraries/204` | `library_id` | `id` |
| `GET /libraries/204/books/718` | `library_id`, `id` | `library_id`, `id` |
| `GET /libraries/featured` | None | None |

`member` includes the resource's identifier. `collection` keeps the
resource path so a custom action can sit beside the standard ones. Both
inherit the enclosing scope and the resource's public metadata. Give a
custom route its own ID and handler. A static collection action takes
precedence over a dynamic member. A verified member link with
`id = "featured"` reports `Shadowed`.

`with_member_key(scope, resource, "slug")` uses `slug` instead of the
default local name `id`. Apply it once per desired resource, at startup.
It checks each selected show, edit, update and delete ID, method and path
against the registered table. The local name must be a single capture
distinct from all ancestors. A singleton or collection-only resource
has no member key. Leave the links unchanged to use the registered
names everywhere.

Only the returned links use the local name for building destinations,
`check_path`, `capture` and `captures`. When reading a request they still
check its original pattern. The HTTP request, route inspection, standalone
matcher, API descriptions and the child prefix retain the registered names.
Use the registered pattern with a [field annotation](#type-check-a-declared-path)
if just one record needs a different field name.

The [standalone application](../../tests/routes/consumer.blood) reads a
parent ID, redirects to a typed book link and checks both IDs on the next
request. The [three-level tests](resource_tests.blood) also cover middleware,
body limits and a custom `slug` key.

Run `python3 tests/routes/path.py --bench` on a committed checkout.
On Blood 0.0.25, `registered_member` and `local_member` each used zero
heap allocations to read the matched library key as a `u64`. The [two
fixtures](../../tests/routes/allocations.blood) exclude registration,
matching and response generation. The local spelling adds an ID lookup
against the original router before decoding that key.

### Selecting an action by name

Build an action lookup from the same resource used for declaration. Use
its checked IDs for links and recover the declared action and HTTP method
when dispatching a request. This keeps numeric offsets out of handlers.

```blood
let actions = books.actions()?
let urls = routes.links(table)?
let id = actions.id(.Show) ?? fail std.NotFound {}
let path = urls.path(id, [("book_id", "5")])?
assert path == "/api/books/5"
assert actions.lookup(id) == .Some((.Show, .Get))
```

`actions.lookup(req.route_id)` returns `.None` for omitted or unrelated
IDs. It returns `(.Show, .Get)` inside `.Some` for a HEAD request handled
by this GET route. The request keeps its actual method. Lookups use no
heap allocations. The default `actions.id(.Update)` selects PATCH. Pass
`actions.id(.Update, .Some(.Put))` for PUT. `actions.len()` counts both
update declarations. See [the subset tests](resource_tests.blood).

Each resource reserves a stable block of eight IDs. Use `only` or `except`
to choose actions. A singleton omits index and omits the member parameter.
The member parameter names one capture. A dash is allowed. Use a scope
to add path levels. The remaining IDs retain these offsets from `first_id`.

| Offset | Verb | Path | Handler suffix |
| --- | --- | --- | --- |
| 0 | GET | /books | index |
| 1 | GET | /books/new | new |
| 2 | POST | /books | create |
| 3 | GET | /books/{book_id} | show |
| 4 | GET | /books/{book_id}/edit | edit |
| 5 | PATCH | /books/{book_id} | update |
| 6 | PUT | /books/{book_id} | update |
| 7 | DELETE | /books/{book_id} | delete |

`Scope.nest` appends prefixes and middleware. `Scope.route` applies a
scope to one declaration. `Scope.mount` applies it to a table. A scope's
root route `/` resolves to the prefix itself. Named pipelines may appear
only once in the chain. A child may tighten the body limit or override the
presentation. Choose distinct parameter names along nested paths. The same
position in a shared path prefix must use the same name in every declaration.

For private settings or initial assigns, group declarations with
[`routes.with_defaults<T>`](DEFAULTS.md). Borrow the selected value by
route ID before running middleware. Public route metadata remains separate.

For forms that send a hidden `_method` in a POST, [declare exactly which
resource actions may receive it](FORM_METHODS.md). This opt-in dispatch
keeps the original POST visible outside the selected action's pipeline.
[Verify the browser submission](FORM_METHODS.md#verify-the-post-when-rendering)
before generating its URL through a parent that accepts POST.

### Several methods on one handler

For one action exposed through multiple HTTP methods, declare the
primary route and list additional `(method, id)` pairs. Each operation
keeps a stable, explicit ID. All inherit the same handler, pipelines,
source hints, representation and request limits.

```blood
let search = api.methods(routes.Route {
    id: 305, method: .Post, pattern: "/search", handler: "Books.find",
    operation: routes.Operation { summary: "Find books" },
}, [(.Query, 561)])?
```

`POST /api/search` and `QUERY /api/search` now select
`Library.Books.find`. Use distinct declarations if the two methods need
different policies. GET continues to cover HEAD unless HEAD is listed
explicitly. Use `Scope.forward` for forwarded methods. CONNECT has an
authority target and uses the root path. The
[Blood HTTP parser](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/http.blood#L28-L51)
supports ten HTTP methods and returns 501 for others.

Handle `DeclarationError` when composing declarations and
`http.RouteConflict` when compiling the complete table. See
[scope_tests.blood](scope_tests.blood) for empty selections, singletons,
rejected options and nesting.

## Checked paths and parameters

Build the reverse lookup once. Supply decoded values, in any order. Typed
values use the same codecs as the incoming HTTP request. For the nested
chapters table above, the following URL ends with
`/api/books/5/chapters/11?tag=a%2Bb&tag=new%20edition#page%202`.

```blood
let urls = routes.links(table)?
let origin = routes.Origin.parse("https://library.example")?
let url = urls.url(origin, 44, [
    routes.param<u64>("book_id", 5), routes.param<u64>("id", 11),
], [("tag", "a+b"), ("tag", "new edition")], "page 2")?
```

`urls.path(id, params)` returns a local path. A terminal `*rest` accepts
a relative hierarchy such as `images/book cover.jpg` and preserves each slash.
For [a list of decoded wildcard segments](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L193-L199)
use `routes.splat("rest", ["images", "book cover.jpg"])?` in the parameter
list. A slash inside a component, a dot segment or an interior empty
component is rejected. An empty list denotes the root of the wildcard.
A final empty item after a nonempty one preserves the trailing slash.
A normal parameter occupies one segment. The router checks each rendered
path against its original ID **before** appending the query and fragment.
A value like `new` that would select the dedicated form route instead of
a book fails with `LinkError.Shadowed`. Unknown IDs, missing or duplicate
fields, unexpected fields and unmatchable paths are errors. The checks run
at table construction and link generation.

Use `urls.path_with<Filters>(id, params, filters)` or
`urls.url_with<Filters>(origin, id, params, filters)` for an
`@derive(http.Query)` struct. In an HTTP handler,
`urls.capture<u64>(req, "book_id")` decodes a named parameter once, rejects
malformed or overflowing values, and reports the field name without its
value. Keep the origin in application configuration. Parsing verifies the
syntax of an HTTP(S) origin, leaving the choice of trusted hosts to the app.

See [links_tests.blood](links_tests.blood) for Unicode, repeated query
keys, wildcard, literal collision and typed decoding cases.

### Type-check a declared path

For a path used in several places, let one application struct own the
literal and the typed fields. A renamed or missing field then fails
`blood check` at the declaration. This covers the segment and parameter
checks in [Phoenix verified routes](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L804-L860)
for explicit Blood declarations.

```blood
@derive(routes.Path)
@routes.Path(pattern: "/accounts/{account}/books/{book-id}")
pub struct BookPath {
    @routes.Path(name: "book-id") pub id: u64,
    pub account: u64,
}
```

Use the pattern in a normal route. The application still supplies the ID,
method, handler and policy. Existing string declarations can opt in by
calling `check_path` at startup with the expected type and route ID.

```blood
let table = [
    routes.Route { id: 11, method: .Get, pattern: routes.pattern<BookPath>(), handler: "show" },
]
let urls = routes.links(table)?
urls.check_path<BookPath>(11)?
let target = urls.typed<BookPath>(11, BookPath { account: 204, id: 718 })?
let href = target.path([("q", "a+b")], "page 2")
assert href == "/accounts/204/books/718?q=a%2Bb#page%202"
```

`typed` checks the complete pattern at that ID, formats the fields in
capture order and verifies dispatch against the router. The returned
`Destination` works with typed queries, forwarding and a configured
public base. A shadowing literal route still produces `Shadowed`. A
mismatched ID and pattern produce `UnknownRoute` before formatting.
Fields stay in the path. Pass query values and fragments separately.

In the handler, `urls.captures<BookPath>(req)?` checks the routed request
and decodes both fields. For standalone matching, the corresponding call
is `info.captures<BookPath>()?` on a matched `RouteInfo`. A conversion
failure names the declared parameter and route ID without its value.
For `captures` and `typed`, the path type describes all captures of the
final local pattern, including scope parameters. It can be shared by
methods with identical patterns. To reuse the same path inside and outside
a scope, [declare a separate prefix record](#separate-the-prefix-and-leaf-records).
Dispatch on method and ID before applying handler-specific policy.

The [deriver](derive_path.blood) asks Blood's HTTP router to parse the
literal during compilation. It accepts a non-generic struct with zero
to sixteen named fields, one per capture, without defaults or refinements.
Each field uses `http.ParamValue`. For a terminal `*rest` choose a `str`
holding the decoded relative hierarchy or a `Vec<T>` of individually
decoded `http.ParamValue` segments. An empty vector points at the wildcard
root. A single list item cannot contain a slash. Even with `.Encoded`,
[HTTP rejects `%2F` in wildcards](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/internal/api.blood#L493).
Writing `%252F` on the wire yields the literal text `%2F`. Static paths
use an empty struct.
The compiler can check this record and the types at a call site.
The application's complete set of routes, IDs and shadowing rules are
runtime data. Arbitrary string literals still need explicit checks.

See [the tests](path_tests.blood) for wildcard, enum, affix, HEAD and
encoded slash behavior. From a committed checkout run
`python3 tests/routes/path.py --bench` to build a separate Git consumer,
check 21 rejected declarations and measure warm reads and links.

With Blood 0.0.25 on x86-64 Linux, [two numeric keys](../../tests/routes/allocations.blood)
used one allocation (64 bytes) to render the typed path. Formatting the
same numbers and building a fresh list of named pairs used two allocations
(264 bytes). Both ways of matching the path and decoding those keys used
zero heap allocations. The router was built before measurement. Existing
applications that reuse a parameter list avoid the cost of building it
on every call. Including a configured host and public directory in the
typed path took one allocation (104 bytes).

For a wildcard with sixteen short numeric components, decoding straight
into `Vec<u64>` took one allocation (136 bytes). Keeping the decoded
`Vec<str>` and then converting those strings took two (528 bytes).
The decoder counts separators before allocating the vector and decodes
one component at a time. Longer strings and custom codecs can allocate
their own storage.

### Write a path with decoded static text

[Phoenix supports non-ASCII route literals](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L528-L530).
Use `literal` to write decoded path text around the capture names. The
deriver encodes the static text once, at compilation. The router and the
reverse table receive the same encoded pattern.

```blood
@derive(Copy, routes.Path)
@routes.Path(literal: "/ø/résumé {id}.html")
pub struct Report { pub id: u64 }
```

Here `routes.pattern<Report>()` returns `/%C3%B8/r%C3%A9sum%C3%A9%20{id}.html`.
A report ID of `101` produces `/%C3%B8/r%C3%A9sum%C3%A9%20101.html`.
Rendering that link from a prepared table used one allocation (64 bytes)
in the [Blood 0.0.25 consumer](../../tests/routes/allocations.blood).
To prepare an ordinary declaration or scope at startup, use
`routes.encode_pattern("/ø/résumé {id}.html")?`. Both paths preserve slash
boundaries, affixes, capture names and a terminal `*rest`. The static text
uses the same component encoding as a dynamic key. A literal `%` becomes
`%25` and a literal `+` becomes `%2B`.

Use `pattern` for already encoded text. For example, `pattern: "/%C3%B8"`
and `literal: "/ø"` select the same path. `literal: "/%C3%B8"` instead
spells the percent signs on the page and matches `/%25C3%25B8`. Ordinary
`Route.pattern` values retain their previous behavior.

Supply exactly one of `literal` or `pattern`. Keep queries and fragments
separate. The [literal encoder](literal.blood) rejects backslashes, control
bytes, dot segments and malformed captures. Braces and stars remain
reserved for the route grammar. Diagnostics describe public declaration
text, so use this function only for declarations. Supply request data
through typed fields or named pairs. See [the round-trip tests](literal_tests.blood).

### Choose a record key

`routes.param<T>` formats one scalar or newtype that implements
`http.ParamValue`. To publish a key from a larger application record,
opt in to [`routes.Param`](param.blood). As with
[Phoenix.Param](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/param.ex#L1-L51),
the default key is `id`. Pick another field on the struct when the URL
uses a slug or a public identifier.

```blood
@derive(routes.Param)
@routes.Param(key: "slug")
pub struct Article {
    pub id: u64,
    pub title: str,
    pub slug: Option<str> = .None,
}
```

Here `slug` is the field on the record and `article` is the capture in
the path. Changing the database identifier leaves the link intact.

```blood
let pages = routes.links([
    routes.Route { id: 12, method: .Get, pattern: "/posts/{article}", handler: "show" },
])?
let post = Article { id: 82, title: "Spring issue", slug: .Some("Art + science") }
let key = routes.record_param<Article>("article", post)?
assert pages.path(12, [key])? == "/posts/Art%20%2B%20science"
```

The deriver accepts a non-generic, non-linear struct with named fields.
The selected field must implement `http.ParamValue` or be `Option<T>`
where `T` implements it. Other fields need no URL codec. A misspelled
field fails compilation. For an unassigned key, `.None` produces
`routes.MissingKey { field: "slug" }` without exposing the record.
Zero is a valid key. For a custom format, implement `routes.Param`
directly as in [the tests](param_tests.blood).

Use `routes.to_param<Article>(post)?` when a path struct or a query
expects the key as text. Both helpers leave escaping to the renderer.
On an incoming request, parse only the captured key. The application
still chooses how to authorize the request and load the article.

The [record benchmark](../../tests/routes/allocations.blood) formatted a
three-digit ID from a record that also owned a list of notes. On Blood
0.0.25 this step took zero heap allocations. The record was built before
measurement. URL assembly and longer keys can use additional storage.

### Checking literal links in tests

For fixed local targets in templates, redirects or documentation, pass
examples to `book.check_links` in a startup check or a test. The matcher
checks the supplied list and reports every failing example. It does not
scan arbitrary Blood source. This covers the
[Phoenix fallback warning](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L799-L834)
without changing how the application handles the request.

```blood
let book = routes.matcher(move table)?
let issues = book.check_links([
    routes.LinkExample {
        target: "/api/books/5/chapters/11?view=short#summary",
        expected: .Some(44), source: "header.blood:12",
    },
])
assert issues.is_empty()
```

Use an encoded path and an optional query and fragment. A fragment is
checked for valid encoding and excluded from dispatch. The method defaults
to GET. An optional expected ID catches a literal route shadowing the
intended dynamic route. Set `warn_on_verify: true` on a fallback `Route`
or `Forward` to flag links that only reached that declaration. An explicit
ID in `urls.path` still addresses a fallback intentionally.

The optional second argument is an ordered list of forwarded routers.
For a parent forwarding from ID 20, supply
`[routes.CheckMount { first_id: 20, child: child_book }]`. Pass further
mounts in outer-to-inner order. Use a separate set of examples for each
chain. A match stopping at a forward without a supplied child returns
`.MissingChild`. Each mount must own the selected method and ID pair.
The expected ID applies to the final child. For virtual hosts call
`sites.check_links(host, examples, mounts, sni)?`.

`std.json.encode(issues)` returns the failing example index, public
source label, zero-based depth, method and reason. A selected route adds
its ID, handler, pattern, source and focused test. The report omits the
submitted target, captures, query, fragment and Host header. Keep public
labels free of secrets. [Tests](check_links_tests.blood) cover catch-alls,
unrelated mounts, HEAD fallback and mismatched TLS names.

### Verify a custom forwarded application

A custom application can serve only a subset of the paths in a route
such as `/{locale}/docs/*pages`. This is the
[custom verification use case in Phoenix](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L188-L215).
Publish an ordinary child table for inspection, then pass a predicate
when checking links to the child. The same table drives
`child.inventory()`, native matching and capture decoding.

```blood
let child = routes.matcher([
    routes.Route { id: 55, method: .Get, pattern: "/{locale}/docs/*pages", handler: "manual" },
])?
let mount = routes.CheckMount { first_id: 20, child }
let languages: Vec<str> = ["en", "fr"]
let examples = [
    routes.LinkExample { target: "/manual/fr/docs/intro", expected: .Some(55) },
    routes.LinkExample { target: "/manual/es/docs/intro", expected: .Some(55) },
]
let issues = parent.check_links_where(examples, { hit =>
    let locale = hit.capture<str>("locale") ?? return false
    languages.contains(locale)
}, [mount])
assert issues.len() == 1 && issues[0].index == 1 && issues[0].declined()
```

Here `parent` is a matcher that forwards `/manual` at ID 20. With no
mounts, the predicate applies to the original matcher. For virtual hosts
use `sites.check_links_where(host, examples, accepts, mounts, sni)?`.
The selected host's root match carries its configured pattern. A forwarded
child sees its own local path and an empty host pattern.

The predicate receives the final `RouteInfo` once, after method, mount,
warning and expected ID checks pass. It can read the declared captures,
including decoded wildcard segments. A declined example reports `.Missing`
with the selected ID and declaration metadata. An ordinary miss has no
selected ID. `issue.declined()` distinguishes them without changing the
JSON schema. The report omits path values. Keep inputs and any logs from
the predicate out of public metadata.

For standalone matching, `child.route_info(.Get, path).filter(accepts)`
uses the same predicate and turns a declined match into `.Missing`.
Other dispatch results pass through. A rejection never tries a lower
priority sibling. This check has no side effects on HTTP registration,
link construction or access control. Explicitly apply the application's
rules when handling the request. See
[custom link tests](custom_links_tests.blood) for two nested forwards,
literal siblings, wildcard decoding, host selection and diagnostics.

In [the Git consumer](../../tests/routes/allocations.blood) a report is
published when its numeric ID is at most an application-supplied limit.
Reading the typed field and filtering alternating available and unavailable
reports used no heap allocations. A successful check through two forwards
used four allocations (264 bytes) on Blood 0.0.25 before the matcher
borrowed the original target and compared the mount patterns in place.
The same [warm fixture](../../tests/routes/allocations.blood) now uses zero.
Diagnostics and application predicates can allocate their own storage.

### Explain one link through every mount

Use `parent.explain_link(example, [mount])` for a JSON report on one
example, even when it passes. The parent and child are existing matchers.
The call never compiles a table, dispatches a request or runs an application
rule. It applies the same declaration checks as `check_links`. A successful
result says the declarations accept the path.

To include a custom terminal rule, call `explain_link_where` explicitly.

```blood
let declared = parent.explain_link(examples[1], [mount])
let checked = parent.explain_link_where(examples[1], { hit =>
    let locale = hit.capture<str>("locale") ?? return false
    languages.contains(locale)
}, [mount])
```

For the Spanish link in the example above, the first report shows two
selected declarations and `ok: true`. The second shows the same selections
and a decline at depth 1, because the application's list omits `es`.
`sites.explain_link(host, example, mounts, sni)?` and
`sites.explain_link_where(host, example, accepts, mounts, sni)?` check the
site first. A host error returns only `HostError`, before any custom code.

| JSON field | Meaning |
| --- | --- |
| `ok` | All requested checks passed. This says nothing about the caller's access. |
| `method`, `source`, `expected` | Requested method, public example label and optional expected terminal ID. |
| `steps` | Selected declarations in order, using the inspection schema. The array index is the zero-based depth. For HEAD fallback, the requested method is HEAD and the selected declaration's method is GET. |
| `custom_rule` | `NotRequested` for a declaration-only report. An explicit rule is `Skipped` when an earlier check fails, otherwise `Accepted` or `Declined`. |
| `issue` | First failed check in the same format as `check_links`, or `null`. A miss without a selected declaration adds no step. |

A step's status describes selection only. A selected declaration can
still have the wrong ID or fail the custom rule. Inspect the top-level
`ok` and `issue` to decide whether the link passed. The report includes
configured host patterns and public metadata. It omits the raw host,
target, captures, query and fragment. Keep example labels and route
declarations free of request data. See [the tests](explain_tests.blood)
for failed mounts, callback counts and redaction.

### List a forwarded table

Use [`inventory_through`](mounted_inventory.blood) to see a child router's
declarations under its public mount. This follows the idea behind
[Phoenix's formatted child routes](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L1459-L1482).
Pass the same explicit chain of compiled matchers as for `explain_link`.
No target, router compilation or application callback is involved.

```blood
let library = routes.CheckMount { first_id: 200, child: books }
let catalog = branch.inventory_through([library])?
```

In the [branch example](../../examples/standalone/branches.blood),
`catalog` lists `/branches/{branch}/library/api/books/{id}` with `via: [201]`.
The index still declares `/api/books/{id}` as local ID 31.
Pass the child as the root with `books.inventory_through([])?` to see the
same records without any mount. Use `sites.inventory_through(host, mounts, sni)?`
for a named site. Host selection runs first. Only the configured pattern
enters the report, never the incoming authority or TLS name.

| JSON field | Meaning |
| --- | --- |
| `host_pattern` | Configured site or alias selected at the root, empty for a standalone matcher. |
| `mounts` | One record per parent, outermost first. Each includes `first_id` and the inspection records for the prefix and wildcard of each declared method, in [method slot order](#forwarding-to-an-application). |
| `routes[].declaration` | Original local inspection record, including the method, handler, sources, pipelines and verification warnings. Rows follow the child's declaration order. |
| `routes[].pattern` | Combined display pattern, or `null` if a parent lacks the method. A child's `/` uses the bare mount. |
| `routes[].via` | Parent IDs in mount order for the displayed pattern, empty if blocked. IDs are local to each table and can repeat at different depths. |
| `routes[].blocked_at` | Zero-based depth of the first parent without a matching method, otherwise `null`. An explicit child HEAD may use the parent's GET fallback. No implicit HEAD rows are added. |

A malformed pair or unknown mount fails with `InvalidMount { depth, first_id }`.
Keep each parent table's 18 forwarding slots reserved as for reverse links.
A combined pattern is for display only. Separate tables can reuse capture
names and a more specific sibling can win. Check a concrete target with
`explain_link` before relying on its selection. [The tests](mounted_inventory_tests.blood)
compare both views with actual in-memory dispatch.

## Reusing a locale, tenant or parent key

When several links share the same declared prefix, encode its parameters
once. For the nested chapters table above, `chapters` is the member scope
for `/api/books/{book_id}`. At startup, compile its prefix with
`let book_prefix = chapters.link_prefix()?` alongside `routes.links(table)?`.
Then bind the current book for the duration of a page.

```blood
let book = book_prefix.bind([routes.param<u64>("book_id", 5)])?
let row = urls.under(book, 44, [routes.param<u64>("id", 11)])?
let href = row.path([("from", "list")], "notes")
```

The link is `/api/books/5/chapters/11?from=list#notes`. The same approach
works for a scope like `/{lang}/org/{tenant}`. This covers
[Phoenix's path prefix use case](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L261-L279)
with explicit inputs. Select those values in application code. Static files
and links built outside `under` are unaffected.

Binding validates the prefix as strict URL segments. The destination must
declare that exact prefix at a segment boundary. Pass only parameters below
it. The full router checks the rendered path, including the prefix, so a
literal sibling can still shadow a generated URL. These link checks do not
authorize a tenant or a database record.

`under` returns a `Destination`. Use it with `path`, `path_with`,
`path_query` or `forward`. To target a named host, use
`hosted.url_under("main", book, 44, params)`.
[Tests](prefix_tests.blood) exercise shadowing and prefix boundaries.
[The benchmark](../../bench/layers/prefix.blood) compares rebuilding four
shared path fields with reusing their encoded prefix.

### Separate the prefix and leaf records

[Phoenix can prepend paths for the selected locale](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L158-L181).
To keep that choice visible, give a Blood scope its own typed path. Reuse
the `BookPath` record from [the earlier example](#type-check-a-declared-path)
with its original pattern `/accounts/{account}/books/{book-id}`.

```blood
@derive(routes.Path)
@routes.Path(pattern: "/{lang}/org/{tenant}")
pub struct Branch { pub lang: str, pub tenant: str }
```

Apply the scope to the existing table, then prepare both the prefix and
the reverse table at startup.

```blood
let scope = routes.Scope { prefix: routes.pattern<Branch>() }
let prefix = scope.link_prefix()?
let scoped = scope.mount(table)?
let urls = routes.links(scoped)?
```

Decode a routed request with `let (branch, book) = urls.scoped_captures<Branch, BookPath>(req, prefix)?`.
For a standalone match use `info.scoped_captures<Branch, BookPath>(prefix)?`.
Both check the entire pattern, then decode the two sets of fields separately.
Authorize the organization and book in application code. To link to a
specific organization, bind its locale and name once for the page.

```blood
let branch = Branch { lang: "fr", tenant: "A+B" }
let selected = prefix.bind_typed<Branch>(branch)?
let book = BookPath { account: 204, id: 718 }
let next = urls.typed_under<BookPath>(selected, 11, book)?
assert next.path() == "/fr/org/A%2BB/accounts/204/books/718"
```

For a configured site, `hosted.typed_url_under<BookPath>("main", selected, 11, book)?`
places that site's origin and public directory before the local path.
The compiler checks each record independently. The full router checks the
join at a segment boundary, along with the ID and any shadowing route.
A leaf with the pattern `/` links to the scope root. See
[scoped path tests](scoped_paths_tests.blood) for malformed fields, wildcard
leaves and static siblings.

In the [standalone Git fixture](../../tests/routes/allocations.blood)
on Blood 0.0.25, the link above used one allocation (72 bytes) after binding
the prefix. Matching the local path and decoding its four short fields into
`Branch` and `BookPath` used no heap allocations. Larger strings and custom
field codecs can change both counts.

## Nested query parameters

To send a typed list of records, use [`FormQuery.records`](RECORDS.md).
It writes a numeric position for each record and preserves the order
of repeated fields. `Params.records` reads them from an already
decoded query or form in the controller package.

For a filter shared by several links, encode it once. This example uses
the two nested path parameters from the chapters table above.

```blood
let filters = std.json.decode<std.json.Value>(
    r#"{"scope":{"tags":["west","arts & maps"],"open":true},"q":"A+B Smith"}"#,
)?
let query = routes.FormQuery.encode(filters)?
let path = urls.path_query(44, [("book_id", "5"), ("id", "11")], query, "page 2")?
```

The result is
`/api/books/5/chapters/11?q=A%2BB+Smith&scope[open]=true&scope[tags][]=arts+%26+maps&scope[tags][]=west#page%202`.
Like [Phoenix verified dictionary queries](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L439-L464),
the default sorts complete encoded pairs. That **also sorts list values**.
Use `FormQuery.encode(filters, false)` to retain the object's input order and
list order. This is important for ranked choices. A literal `+` becomes
`%2B`. Spaces in names and values become `+`. Spaces in the path and
fragment remain `%20`. For ordinary ordered pairs the existing `urls.path`
keeps its original encoding.

On receipt, `controller.query(req)?` parses the pairs and
`params.group("scope")?` reads the nested object. Numbers and booleans
arrive as text, null becomes blank and empty containers disappear. Use
nonempty object keys without brackets. Lists hold scalars. For multiple
objects use explicit keys like `rows[0][name]` and `rows[1][name]` via
`{"rows":{"0":{"name":"Alice"},"1":{"name":"John"}}}`. Duplicate
object keys and unrepresentable shapes fail with `FormQueryError` before
returning a query.

The encoder limits each decoded bracketed name to 256 bytes, each path
to 16 bracket groups, and the encoded query to 65,536 bytes and 256
values including empty containers. These bounds match the
[controller's form decoder](../controller/params.blood). The server's
request-target limit can be smaller. Errors do not contain input values.

For absolute links use `urls.url_query(origin, id, params, query)` or
`hosted.url_query("main", id, params, query)` with an explicitly configured
host. Forwarded links accept `destination.path_query(query)` or
`hosted.forward_url_query(name, first_id, params, child, query)`. In each
case the route and mounts are checked before adding the query. For another
consumer, `query.as_str()` exposes the bare query without `?`.

[The two link benchmarks](../../bench/layers/form_query.blood) compare
encoding five fields on each link with reusing a validated query. Setup
sends the generated target through the HTTP request parser and checks its
decoded group with the controller. The encoder sorts offsets in a shared
buffer and can return that buffer directly for ordered input. On Blood
0.0.25 for Linux x86-64, this reduced [the earlier
measurement](../../bench/results/b1333f9/README.md) of 15 allocations
and 928 bytes per freshly encoded link to 11 allocations and 704 bytes.
Reusing the query still took one allocation and 136 bytes. Run
`blood bench bench/layers --frozen -k route_form_query --json` to check
the cost on your build.

## Public directories and static URLs

Keep an external directory separate from scopes that the router sees. For
example, a proxy can receive `/library/api/books/5` and pass `/api/books/5`
to the listener. Use `Base` at the point where a local link becomes public.
An application may select different configured bases per tenant or page.
This is the equivalent of the public script path and static URL choices in
[Phoenix.VerifiedRoutes](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L584-L621).

```blood
let app = routes.Base.parse("https://read.example/library/")?
let cdn = routes.Base.parse("https://files.example/v3")?
let book = urls.path(23, [("book_id", "5")])?
let href = app.path(book)?
let share = app.url(book)?
let asset = site.reference("styles/reader + charts.css") ?? fail std.NotFound {}
let stylesheet = cdn.url(asset.path)?
let integrity = asset.integrity
```

The nested table above checks ID 23 against `/api/books/5` before the base
adds anything. The path becomes `/library/api/books/5` and the absolute URL
becomes `https://read.example/library/api/books/5`. For a digested stylesheet,
[`staticfiles.Site`](../staticfiles/README.md) accepts the decoded manifest key.
Its `reference` method supplies an encoded fingerprint path and the matching
integrity attribute. The asset base adds its host and directory, preserving
`reader%20%2B%20charts-` and the version query. Use `site.reference_path` for
an [already encoded logical path](../assets/README.md#checked-asset-links).
A forwarded `Destination.path`, a typed query or a fragment can go through
the same base methods without being encoded again.

`Base.parse` requires an HTTP(S) authority and an optional encoded directory.
It accepts one trailing slash and rejects query strings and fragments.
`Base.path` and `Base.url` take an already encoded, slash-leading local
target. They preserve the query and fragment and reject ambiguous directories,
malformed escapes, control bytes in the path, external URLs and dot segments.
They check path shape only. Use the reverse router to check an application
route. Choose public origins from trusted configuration. A prefix carried in
an incoming request belongs in the route table if the proxy leaves it intact.

### Selecting public page and asset URLs together

Use `PublicUrls` to select trusted bases for a render. This is the role of
[Phoenix's router and static URL settings](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex).
The application owns this value and can choose a different pair per tenant.
It never reads the request host or forwarded headers.

```blood
let settings = routes.PublicUrls { pages: .Some(app), assets: .Some(cdn) }
let page = urls.destination(23, [("book_id", "5")])?
let share = page.path([("q", "A+B")], "part 1", settings.publication())
let icon = site.reference_target("/icons/marks.svg?theme=night#eagle") ?? fail std.NotFound {}
let href = settings.asset_url(icon.path)?
```

The page URL starts with `https://read.example/library/api/books/5` and
the icon with `https://files.example/v3/icons/marks-`. Omitting `assets`
makes files follow `pages`. Omitting `pages` keeps page links local.
`PublicUrls {}` leaves both local. For an encoded page link without a route
declaration use `settings.page_url(target)?`. It applies the same path checks
as `asset_url` even for local links. For a verified destination use
`settings.publication()` to retain its declared capture policy.

See the [script-free report page](../../examples/streaming/public.blood)
for separate application and asset settings, and
[base_tests.blood](base_tests.blood) for mounted and typed paths.

### Publish the current request

In a matched HTTP handler, use [`urls.current(req)`](current.blood) with
the `routes.links(table)` compiled for that handler. It returns an owned
`Destination` after checking the match status, pattern, capture count and
winning route ID for the actual request method. Choose the public origin
and any directory stripped by a trusted proxy from application configuration.
Neither the incoming URL authority nor request headers select them.

For a local request to `/books/?tag=a+b&tag=c%2Bd`, these three links
preserve, clear and replace the query.

```blood
let app = routes.Base.parse("https://read.example/library/")?
let directory = routes.Directory.parse("/library")?
let here = urls.current(req)?.path([], "", .Url(app))
let reset = urls.current(req, .Clear)?.path([], "", .Directory(directory))
let fields = std.json.decode<std.json.Value>(
    r#"{"filter":{"status":["published","in review"]},"page":2}"#,
)?
let filters = routes.FormQuery.encode(fields, false)?
let share = urls.current(req, .Clear)?.path_query(filters, "", .Url(app))
```

- `here` is `https://read.example/library/books/?tag=a+b&tag=c%2Bd`.
- `reset` is `/library/books/`. Use `.Path(app)` for the same directory.
- `share` is `https://read.example/library/books/?filter[status][]=published&filter[status][]=in+review&page=2`.

The default `.Preserve` retains exact query bytes, even a bare `?`.
Additional fields **append** in that mode. Start with `.Clear` before
building a public link from a request that may contain private parameters.
Supply approved pairs to `.path`, a typed record to `.path_with<T>` or
nested filters to `.path_query`. The [consumer's status page](../../tests/routes/consumer.blood)
replaces the private query with a typed language choice. The
[controller helpers](../controller/README.md#replacing-a-query) still work
without a route table for flat queries.

The [consumer benchmark](../../tests/routes/allocations.blood) dispatches
that status request, replaces the private query and returns the public URL
as text. This took one allocation (104 bytes) on Blood 0.0.25, x86-64 Linux.
The fixture reuses the parsed request and compiled table. Longer paths
and fields can change the cost. Run `python3 tests/routes/path.py --bench`
to check it in a fresh Git consumer.

For a forwarded child, pass its destination to the parent's `forward`
before publishing. Read the outer request first if you need the original
spelling of a bare mount versus a mount with a final slash. A child sees
`/` in both cases. For a typed service with remapped IDs, use the public
request before dispatch into the service.

[Phoenix.Controller](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1773-L1885)
joins script and path segments, encodes replacement parameters and gets
[the public origin](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L634-L647)
from configuration. Its [current path tests](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/controller/controller_test.exs#L959-L1008)
normalize `/foo//bar/` to `/foo/bar`. [Blood's router](https://github.com/anomalyco/blood/blob/427981f4d5a53da52eaa1f70b75170bd23c2de46/pkg/http/router_tests.blood#L114-L153)
distinguishes empty segments and trailing slashes. [These two paths](current_tests.blood)
can select different handlers. Collapsing slashes can also change a wildcard
value within a single route. We retain the encoded local path and trim one
trailing slash from the configured public directory at startup.

### Linking to the configured endpoint

Use [`Base.endpoint_url`](endpoint_url.blood) for the configured base itself,
including any public directory. It accepts decoded query pairs and a fragment.
This covers [Phoenix's empty-path URL case](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L310-L325).

```blood
let root = routes.Base.parse("https://read.example/")?
assert root.endpoint_url([("q", "A+B")]) == "https://read.example?q=A%2BB"
assert root.url("/?q=A%2BB")? == "https://read.example/?q=A%2BB"
assert app.endpoint_url([("page", "2")]) == "https://read.example/library?page=2"
assert app.origin() == "https://read.example"
```

`endpoint_url_with<Q>` accepts a typed HTTP query and `endpoint_url_query`
accepts a `FormQuery`. With named hosts, `hosted.endpoint_url("books", pairs)?`
uses only the configured binding. These helpers publish configuration
without matching a route. `Base.url` and `Base.path` still require a
slash-leading path and reject empty or query-only input.

### Publishing a verified destination

A raw path cannot distinguish an ordinary slash from a slash encoded as
data inside a parameter. For example, `app.path("/reference/a%2Fb")`
rejects the encoded slash. When a declaration explicitly accepts encoded
slashes with `encoding: .Encoded`, retain its checked `Destination` until
the final step.

```blood
let book = urls.destination(23, [("book_id", "5")])?
let share = book.path([("q", "A+B")], "page 1", .Url(app))
```

With the base above this returns
`https://read.example/library/api/books/5?q=A%2BB#page%201`.
The final argument to `path`, `path_with<Q>` or `path_query` is a
`Publication`. The default `.Local` keeps the router path. Use `.Path(app)`
for the public directory alone or `.Url(app)` for the full address.
Choose once after all forwards, so a child's directory cannot change
which parent handles a route. A proxy must preserve percent escapes
for routes with encoded slashes.

With a proxy directory and no public authority, use `.Directory`. It
preserves already verified escapes and works with all three query APIs.

```blood
let directory = routes.Directory.parse("/library/")?
let page = urls.from_segments(23, ["api", "books", "5"], .Decoded)?
assert page.path([], "", .Directory(directory)) == "/library/api/books/5"
```

For a plain local target, `directory.path("/styles/app.css")?` applies
the same shape checks as `Base.path`. Empty and root directories leave
the path unchanged.

**Compatibility.** Code that exhaustively matches `Publication` must add a
`.Directory(directory)` arm. The default and the existing `.Local`,
`.Path(base)` and `.Url(base)` choices are unchanged.

[Publication tests](publication_tests.blood) cover the ordinary and
opt-in segment policies, typed and nested queries, scopes, and host aliases.
[Endpoint and directory examples](endpoint_url_tests.blood) cover named
origins, malformed input and publishing a checked link after forwarding.

## Forwarding to an application

Use `Scope.mount` to flatten a known set of child routes at startup. Use
`Scope.forward` when the child owns dispatch. It emits one exact route and
one `*rest` route per method. The prefix and its trailing slash both become
`/` in the child. A literal sibling can override a catch-all. Permit only
the methods the child should receive. GET includes HEAD by default. Reserve
18 IDs starting at `first_id`, two each in GET, POST, PUT, PATCH, DELETE,
OPTIONS, HEAD, QUERY, TRACE order. CONNECT uses an authority target and
is excluded.

In the forwarding handler, supply the child `http.App` and its compiled
router. `route.forward_to(req, child)` copies the request so the parent
retains its captures during middleware unwinding. The child sees a fresh
match on the path below the mount, with the original headers, query, body
and trailers. When you own the buffer, `route.forwarded(move req)` rewrites
its target in place and returns an undispatched child request. Forwarding
rejects a child path starting with two slashes. Set an outer body limit for
the bytes you can buffer. In-memory dispatch enforces a tighter child limit
after buffering. See [forward_tests.blood](forward_tests.blood).

For a terminal mount that can give the child the current request, use
`route.forward_in_place(mut req, child)` inside the same child
`provide` block. This avoids copying a buffered body. Read any parent
fields needed to finish the response before calling it.

```blood
let tenant = req.param(0) ?? "unknown"
let reply = provide { Child } { route.forward_in_place(mut req, child) }
reply.with_header("X-Tenant", tenant)
```

An invalid mount returns 400 before changing the request. After a successful
rewrite, the parent captures, pattern and route ID have been cleared.
A tighter child limit may now return 413 before calling a handler. On
dispatch, the request carries the child's match, including a possible 404
or 405. Use `forward_to` when middleware still needs the original request.
[Tests](terminal_tests.blood) check state after each outcome.
[The two benchmarks](../../bench/layers/forward.blood) each dispatch
one parent and one child with a 64 KiB buffered POST.

### Linking back through the current mount

Use `parent_links.mount(first_id, req)` before a terminal forward if the
child renders navigation. This is an explicit equivalent to the
[forwarded script path](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/router/forward_test.exs#L62-L82).
The result borrows the parent's links, with no remaining borrow of the
request. Pass it to the child as an ordinary argument or layer dependency.

```blood
let script = parent_links.mount(20, req) ?? return http.Response.status(400)
provide { Child(script) } { route.forward_in_place(mut req, child) }
```

In the child, build a destination with its own checked table and ask
the parent to verify the finished link.

```blood
let item = child_links.destination(90, [("id", "5")])?
let address = script.forward(move item)?.path([("tab", "map")])
```

An incoming POST to `/org/A+B/admin/logs/42?debug=1` can produce a GET
link to `/org/A%2BB/admin/books/5?tab=map` when both methods were exposed.
The script keeps the declared scope parameters. Each is decoded once and
re-encoded as a path field. Neither the wildcard tail, query nor Host
header is copied. `script.prefix()` exposes the canonical mount path for
display. Use `script.forward` for links so that disallowed methods and
shadowing siblings are reported. The mount does not grant access to a
tenant. See [mount_tests.blood](mount_tests.blood).

The mount writes its fields directly into the script path in declaration
order. In [the buffered HTTP fixture](../../tests/routes/allocations.blood),
dispatching `/org/A+B/v%32/admin/logs/77?tab=new` and checking the resulting
`/org/A%2BB/v2/admin` used one allocation (64 bytes) on Blood 0.0.25.
Collecting the leading fields in a temporary list first took two allocations
(168 bytes). Both runs reused the parsed request and compiled router. They
exclude network I/O and serving the child.

### Running one child at different depths

When a reusable app runs both directly and under several routers, give
it a `routes.Script` for this dispatch. The outermost application starts
with `let root = routes.Script.root()`. Each forwarding handler receives
the current context as `script`, borrows its own verified mount, and passes
the extended context to its child.

```blood
let mount = urls.mount(30, req) ?? return http.Response.status(400)
let nested = script.enter(mount)
provide { LibraryPage(site.pages, nested, site.public) } {
    route.forward_in_place(mut req, site.router)
}
```

The leaf knows its own router and a configured public `Base`. Its link code
works with the root context too.

```blood
let local = urls.current(req, .Clear)?
let canonical = script.forward(move local)?.path([], "", .Url(base))
let item = urls.typed<Book>(11, Book { id: 718, account: Account { value: 204 } })?
let next = script.forward(move item)?.path([("q", "a+b")], "notes", .Path(base))
```

In the [standalone HTTP consumer](../../tests/routes/consumer.blood), a
trusted proxy strips `/reader`. One router handles `/{lang}`, a second
handles `/org/{name}`, and the library handles `/status/{code}` and book
details. For `/fr/org/A+B/status/new?token=secret` the two links are

- `https://books.example.org/reader/fr/org/A%2BB/status/new`
- `/reader/fr/org/A%2BB/accounts/204/books/718?q=a%2Bb#notes`

Passing the root context directly removes just `/fr/org/A%2BB`. The public
base is applied once after all router checks. `.Clear` discards the incoming
query before publication. Use `urls.current(req)` or
`urls.from_target(id, move target)` when the existing query should travel
with the link unchanged. A child root generates the bare mount, even if
the original request included a final slash. Capture `current` in the
outer router before rewriting if that spelling matters.

A script borrows its parent and its mount, so each must outlive the call
into the child. `script.parent()` selects the previous context for a link
generated against the parent's own router. The app supplies each child
and its matching table. The stack carries no authorization and selects
no host. Each router rechecks the destination's actual method and local
suffix from the inside out. A transparent `/` mount adds no segments but
still enforces these checks. `script.prefix()` is for display only. See
[the tests](script_tests.blood) for overlapping IDs, refused links and
sibling navigation.

An `endpoint.Site` handler borrows its request. Use `route.forward_to` so
the outer middleware and observer retain the original match, and keep the
script local to this worker call. The [worker example](../endpoint/script_tests.blood)
registers a child `http.App`, renders a canonical link, and checks both
a parent denial and a child miss. The outer worker still owns the request
ID and response hooks. Forwarding runs in that worker and copies the
buffered request. It does not submit a second job.

The [allocation fixture](../../tests/routes/allocations.blood) builds
`/fr/org/A%2BB/status/…` from a service target with an encoded query.
With both mounts already captured, checking the leaf and both parents
took one allocation (64 bytes) through a script, compared with two
allocations (128 bytes) for two successive `Mount.forward` calls on
Blood 0.0.25. The script writes the complete target once and checks each
router against its own suffix. These counts exclude dispatch, capturing
the mounts and adding a public origin. Reproduce them from a committed
tree with `python3 tests/routes/path.py HEAD --bench`.

Phoenix 1.8.19 [passes the accumulated script to the child and restores the
parent on return](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router/route.ex#L47-L56).
Its [verified routes use the selected router's script](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L1104-L1126).
Blood Eagle makes this handoff explicit and also permits captured tenant
and locale fields, which [Phoenix forwards reject](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/router/forward_test.exs#L82-L94).

### Linking to a sibling before a request exists

The current request cannot supply the target captures when an index links
to a mounted child or a reader switches languages. Prepare the other
`Mount` from its declared prefix. These routes mount one child twice.

```blood
@derive(routes.Path)
@routes.Path(pattern: "/guide/{lang}/org/{branch}")
priv struct Guide { lang: str, branch: str }

let table = routes.Scope {}.forward(routes.Forward {
    first_id: 20, path: routes.pattern<Guide>(), handler: "current", methods: [.Get],
})?
table.append_move(routes.Scope {}.forward(routes.Forward {
    first_id: 40, path: "/archive/{lang}/org/{branch}", handler: "archive", methods: [.Get],
})?)
let urls = routes.links(table)?
let branch = Guide { lang: "fr", branch: "Canal + Lake" }
let french = urls.typed_mount<Guide>(20, branch)?
let archived = urls.bind_mount(40, [("branch", "Canal + Lake"), ("lang", "fr")])?
```

Use `french.forward(pages.destination(1)?)?.path()` for the child's home
route `/`. The result is `/guide/fr/org/Canal%20%2B%20Lake`. Both mounts
work with `Script.enter`. To switch a mounted child to its sibling below
the same outer routers, get its parent script first, then enter the new
mount on that parent. Starting from `Script.root()` also works in a
background renderer.

The record must match the prefix including enclosing scopes. Omit the
dispatch wildcard. Supply decoded values even for literal percent signs.
Binding checks the forward pair and verifies that the bare prefix
reaches it for GET by default. A POST-only mount needs
`urls.bind_mount(40, pairs, .Post)`. The optional final method selects
the prefix, and every final link still checks its own method and full
path. If another handler intentionally serves the bare prefix but leaves
some child paths reachable, use `urls.forward` to check those destinations
one at a time. [The tests](bind_mount_tests.blood) cover both literal
precedence and HEAD fallback.

For a [named site](#named-hosts-behind-a-proxy), `let site = hosted.bind("archive")?`
borrows its `links` and its configured `base` as one pair. Use
`site.links.bind_mount` to select the declaration and
`.Url(site.base)` or `.Path(site.base)` to publish the result. Select the
configured name in application code. No wildcard match or incoming
authority adds an outbound origin.

Selecting a named site and preparing the typed prefix `/fr/org/A%2BB`
took one allocation (64 bytes) on Blood 0.0.25. The
[Git consumer](../../tests/routes/allocations.blood) reuses the compiled
tables and a record with two short fields. It measures preparation once,
before rendering any child links. The name lookup itself has a zero
allocation budget. Run `python3 tests/routes/path.py HEAD --bench` to
repeat the check.

The [field guides example](../../examples/streaming/guides.blood) builds
its index before opening the listener. It reuses the same chapter handler
and stylesheet across languages and editions. Phoenix 1.8.19 likewise
[resolves forward paths from the main router](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/router/forward_test.exs#L102-L117)
by [looking up the child router](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L1114-L1125).
Here an explicit first ID distinguishes different mounts of the same app.

## Host dispatch and diagnostics

`routes.hosts` compiles a vector of `Host { pattern, table }` declarations.
Exact names and IP addresses win over a single-label wildcard such as
`*.example.org`. An optional empty pattern handles remaining valid hosts.
IDs must be unique across all hosts. Use a shared outer route and call
`sites.dispatch(mut req)` under a child `http.App`. Other transports can
use `sites.select(host)` and `sites.resolve(host, method, target)` directly.
Pass the TLS server name when available to enforce agreement with Host.
Selection reports 400 for invalid names, 404 for unrecognized names and
421 for mismatched names. A miss on one host never tries a second host.

`inventory(table)` and `sites.inventory()` produce JSON lists in declaration
order. `sites.inspect(host, method, target)` reports the selected declaration
and host **pattern**. A tenant subdomain, capture, or query never appears
in these diagnostics. See [hosts_tests.blood](hosts_tests.blood).

### Serving a site under multiple names

List names that serve the exact same declarations as aliases. This covers
[Phoenix scopes with several hosts](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/router/scope_test.exs#L105-L108)
using Blood's checked exact and single-label wildcard patterns.

```blood
let sites = routes.hosts([routes.Host {
    pattern: "library.example.org",
    aliases: ["www.example.org", "*.branch.example.org"],
    table,
}])?
let selected = sites.matched_host("east.branch.example.org")?
assert selected.site == 0 && selected.pattern == "*.branch.example.org"
```

All three names route to the same compiled leaves. `sites.select` returns
the same declaration slot for every alias. The native host matcher still
checks exact precedence, duplicate names and TLS name agreement, including
when two names resolve to the same site. The empty fallback pattern can
only be a primary. Inventory lists each route once with its optional
`host_aliases`. Inspection reports the specific matching pattern.

Outbound links still require explicit `SiteOrigin` entries. For
`https://east.branch.example.org` the expected pattern is
`*.branch.example.org`. Supplying the primary `library.example.org` there
would fail the origin check. All aliases of a site share its compiled
reverse table. See [aliases_tests.blood](aliases_tests.blood).

## Links across hosts and child routers

Choose outbound origins at startup. Each name identifies one allowed
scheme, authority and port. The expected host pattern must match the
site the HTTP router actually selects for that origin.

```blood
let scope = routes.Scope { prefix: "/org/{team}" }
let outer = scope.forward(routes.Forward {
    first_id: 20, path: "/library", handler: "Library", methods: [.Get],
})?
let sites = routes.hosts([routes.Host { pattern: "*.example.org", table: outer }])?
let urls = sites.links([routes.SiteOrigin {
    name: "books", origin: routes.Origin.parse("https://books.example.org")?,
    host_pattern: "*.example.org",
}])?
let books = routes.links([routes.Route {
    id: 7, method: .Get, pattern: "/books/{id}", handler: "show",
}])?
let page = books.destination(7, [routes.param<u64>("id", 42)])?
let url = urls.forward_url("books", 20, [("team", "East Hall")], move page,
    [("lang", "en")], "page 2")?
```

This produces
`https://books.example.org/org/East%20Hall/library/books/42?lang=en#page%202`.
Use `urls.url("books", id, params)` or `urls.path("books", id, params)`
for ordinary routes in the selected site's outer table. Use
`urls.url_with<Filters>` with an `http.Query` struct. Tables compile once per
referenced site and aliases share the same table. A wildcard does not
add any origins to the allowlist. Authorize a fallback host by explicitly
setting `host_pattern: ""`. Choose the alias in application code and keep
unverified request headers out of this configuration.

### Named hosts behind a proxy

Bind each configured public URL at startup. This lets one declaration
table serve several public directories without adding routes or aliases
to the host matcher.

```blood
let public = routes.Base.parse("https://books.example.org/read/")?
let preview = routes.Base.parse("https://books.example.org/preview/")?
let urls = sites.links([
    public.site("books", "*.example.org"),
    preview.site("preview", "*.example.org"),
])?
```

For an incoming route `/books/5`, selecting `"books"` produces
`/read/books/5` from `urls.path` and `https://books.example.org/read/books/5`
from `urls.url`. Scoped, forwarded and typed links use the selected
directory too. `Base.site` separates the host and directory before the
host check. When configuration already separates them, supply
`directory: routes.Directory.parse("/read")?` on `SiteOrigin`.
The default is the root. Directory parsing uses the same checks as
`Base.parse` and cannot introduce an authority.

### Publishing a typed path on a named site

For [the BookPath record](#type-check-a-declared-path), put its ordinary
route in the site's table. The public base and the router for a given
name are selected together. The application can check this binding at
startup and reuse it for relative paths and complete URLs.

```blood
let catalog = routes.hosts([routes.Host {
    pattern: "*.example.org",
    table: [routes.Route {
        id: 11, method: .Get, pattern: routes.pattern<BookPath>(), handler: "show",
    }],
}])?
let links = catalog.links([public.site("books", "*.example.org")])?
links.check_path<BookPath>("books", 11)?
let book = BookPath { account: 204, id: 718 }
let href = links.typed_path<BookPath>("books", 11, book)?
assert href == "/read/accounts/204/books/718"
let url = links.typed_url<BookPath>("books", 11, book, [("q", "a+b")])?
assert url == "https://books.example.org/read/accounts/204/books/718?q=a%2Bb"
```

For an `http.Query` record, use `links.typed_url_with<BookPath, Filters>`.
Only names passed to `catalog.links` are available. An inbound wildcard
match cannot authorize an outbound URL. The renderer verifies the local
path against the configured site, including literal route precedence,
before appending the query and fragment. See [the tests](path_tests.blood)
for alias, shadow and cross-site failures.

### Composing forwarded links

For a typed query on a forwarded URL, use `urls.forward_url_with<Filters>`.
For another level of forwarding, apply
`middle.forward(first_id, prefix_values, move page)` before the outer
call. For a path on the current host, call `destination.path()` on the
result. The application supplies the child router it actually serves.
Each router checks its own method, path and route ID. A parent literal
that shadows the intended child rejects the link. A forwarded root uses
the bare mount and child segments stay encoded through every parent.

See [host tests](host_links_tests.blood), [forward round trips](mounted_links_tests.blood)
and [benchmarks](../../bench/layers/host_links.blood).

## Typed service routes

`Scope.api<R>(contract, first_id, source)` imports a Blood
[`@derive(http.Api)` service](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/api.blood).
For a service named `Library`, the table type is `Library.Http.Routes` and
the contract comes from `Library.Http.contract()`. Add the returned
`api.declarations` to the outer table. Each operation gets an ID in contract
order starting at `first_id`. Changing that order can shift IDs. Use
[explicit IDs](#choosing-service-ids) when other code depends on them.

```blood
let scope = routes.Scope { prefix: "/orgs/{org}" }
let api = scope.api<Library.Http.Routes>(Library.Http.contract(), 50, "library.blood")?
let urls = routes.links(api.declarations)?
let library = Library.Http.Url { prefix: "/orgs/4" }
let path = urls.verify(50, library.of(.Show { id: 7, language: .Some("fr") }))?
```

The generated enum checks the action, field names and types at compile
time. The additional `verify` step checks that the resulting local target
selects the intended ID in the actual router, including any literal siblings.
A service can explicitly opt a whole-segment parameter into `.Encoded`
to accept encoded slashes. Ordinary parameters stay strict.

### Choosing service IDs

Use `Scope.api` for a table whose callers can follow the contract's current
order. Use [`Scope.api_ids`](api_ids.blood) when a link, a response schema,
an OpenAPI client or a deployment depends on an operation keeping its ID.
Both have the same dispatch and registration API.

To review an existing contract, call
`routes.automatic_api_ids(Library.Http.contract(), 50)?` with its current
first ID. Each result shows the operation name, ID, method and contract
path. The helper reads descriptors only. Print a row with `"$row"` in a
review tool or compare the typed values in a test. Inspect the mounted table
with `routes.inventory(api.declarations)?` to see public patterns, qualified
handler names, IDs and source locations. For a single ID, `api.declaration(51)`
borrows the selected row without compiling or allocating. It returns `.None`
for an ID outside this service.

Record the chosen bindings in the application **before** changing the
contract. Recomputing automatic IDs at every startup would keep them
sensitive to order. These three bindings preserve the existing library IDs.

```blood
let ids = [
    routes.EndpointId { operation: "show", id: 50 },
    routes.EndpointId { operation: "read", id: 51, path: "/books/editions/{code}" },
    routes.EndpointId { operation: "create", id: 52, method: .Some(.Post) },
]
let api = scope.api_ids<Library.Http.Routes>(Library.Http.contract(), ids, "library.blood")?
```

Use the short, nonempty operation name from the contract. Optional `path` and
`method` narrow the selection and catch changes to those fields. Specify
the declared verb, even when a GET route can also answer HEAD. A path
includes service and child mount prefixes, before the outer scope adds
`/orgs/{org}`. If the editions service is also mounted at `/books/reprints`,
give the new `read` operation its own ID and path `/books/reprints/{code}`.
An ambiguous name still fails if another binding already chose one of
the candidates.

Every operation must have exactly one ID below `u32.MAX`. Missing, stale,
ambiguous and duplicate assignments fail at startup. An unknown operation
means the name is absent. A path or method mismatch means the name exists
but the binding no longer fits. An ambiguous binding lists two matching
verbs and paths. The combined outer table still checks for ID collisions
with other routes.
Inspection keeps contract order. Dispatch uses an offset for consecutive
IDs and a prebuilt [index](index.blood) otherwise.
The [service ID tests](api_ids_tests.blood) reorder the library, mount
editions twice, and check links, OpenAPI responses and actual dispatch.

### Publishing a generated service target

Use `urls.from_target(id, move target)` when a service has already generated
an encoded path and query. Supply the intended operation's ID. The router
uses the method declared at that ID, which matters when several verbs
share a path. A different handler at a more specific literal
path produces `.Shadowed`. An external URL, malformed escape, raw fragment or
unroutable path fails. The returned `Destination` carries the original query
through [forwarding](#forwarding-to-an-application) and
[public directories](#publishing-a-verified-destination).

```blood
let app = routes.Base.parse("https://reader.example.org/library")?
let local = library.of(.Show { id: 7, language: .Some("fr") })
let checked = urls.from_target(50, move local)?
let page = checked.path([("tag", "a/b"), ("tag", "b&c")], "part #1", .Url(app))
```

Here `page` becomes
`https://reader.example.org/library/orgs/4/books/7?lang=fr&tag=a%2Fb&tag=b%26c#part%20%231`.
The service owns the spelling and order of its query. A repeated key adds
a value at the end. It does not replace an existing value. `path_with` and
`path_query` accept additional typed and nested fields the same way. A bare
`?` survives unchanged if no fields follow. Append a fragment separately.

To select the origin by trusted name, pair each base with its expected
inbound host pattern. A [named site](#host-dispatch-and-diagnostics) can
produce a public path or an absolute URL directly from a service target.

```blood
let sites = routes.hosts([
    routes.Host { pattern: "*.example.org", table: api.declarations.clone() },
])?
let exposed = sites.links([app.site("reader", "*.example.org")])?
let local = library.of(.Show { id: 7, language: .Some("fr") })
let path = exposed.verify_path("reader", 50, local.clone())?
let link = exposed.verify_url("reader", 50, move local, "part 1")?
```

Both methods verify the target against that named site's router. They can
preserve slash data such as `shelf%2F25` on a declaration that explicitly
uses `.Encoded`. The same path cannot travel through a parent `*rest` mount
because [Blood disallows encoded slashes in wildcard captures](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/router.blood#L117-L125).
Each parent checks its actual routing policy. Slashes in queries are independent
of that check. The service codec validates query values against the operation's
data model. Apply any [extra application rules](#verify-a-custom-forwarded-application)
explicitly. `from_target` does not execute a custom predicate or handler.

See the [service target tests](target_tests.blood) for application dispatch,
nested mounts, query bytes, shadowing and rejected cross-site links.

On Blood 0.0.25 the [warm Git consumer](../../tests/routes/allocations.blood)
alternated two pre-encoded targets. Checking and returning the local target
took no heap allocations. Publishing it through a named origin used one
allocation averaging 84 bytes. Checking and prepending a parent mount used
one allocation of 64 bytes. These counts exclude building the service target
and compiling the routers.

### Dispatching a service request

Inside the matching application handler, pass an owned HTTP request to
`api.at`, then use `Library.Http.handle(mut at)` under your service layer.
The adapter resolves the private ID in the generated router because
[Blood registers local leaves before mounted children](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/derive_api.blood)
while the public contract follows source order. It preserves parent scope
captures and enforces the tighter body limit. The generated service treats
an out-of-domain path such as a nonnumeric integer as 404, and malformed
percent-encoded text as 400. The adapter rejects streaming bodies, spooling
and protocol upgrades when building a buffered table.

[api_tests.blood](api_tests.blood) exercises mixed service actions,
dynamic parent scopes, nested mounts and typed URLs end to end.

## OpenAPI

`routes.openapi(table, "Library", "2.0")` returns an OpenAPI 3.1 JSON
description for one host. Pass only routes you intend to publish. Operation
IDs follow the route ID, such as `route_50`. The exporter omits local source,
handler, service and pipeline names. It includes path parameters, catch-all
hints, per-route limits and the public details in `Route.operation`. Typed
services supply these details automatically. Hand-written routes without a
declared success status use a default response.

The exporter describes scalar types, optional fields and lists. Opaque
payloads and query structs retain their Blood type names in `x-blood-type`.
A service contract does not expose the individual fields of arbitrary
structs. Methods outside the OpenAPI 3.1 operation set use extensions
`x-blood-query` and `x-blood-connect`. A terminal wildcard uses
`x-blood-catch-all` on its parameter. A pair such as `/files/{id}` and
`/files/*path` cannot be expressed as two distinct OpenAPI paths, so the
exporter reports `DeclarationError` for that table.

[openapi_tests.blood](openapi_tests.blood) combines typed services, resource
actions and a wildcard. The resulting eight-path description passed the
[OpenAPI 3.1.0 document schema](https://github.com/OAI/OpenAPI-Specification/blob/3.1.0-schemas/schemas/v3.1/schema.json).

### Describing multipart forms

Set `operation.multipart` to document the field names a handler accepts
on the wire. Here the form has a text field and one or more uploads
with the same name.

```blood
let route = routes.Route {
    id: 23, method: .Post, pattern: "/documents", handler: "documents.create",
    max_body: .Some(65536),
    operation: routes.Operation {
        status: .Some(201),
        multipart: [
            routes.FormPart { name: "doc[title]", required: true, max_bytes: .Some(256) },
            routes.FormPart {
                name: "doc[files][]", file: true, repeated: true,
                required: true, min_bytes: 1, max_bytes: .Some(8192),
            },
        ],
    },
}
let document = routes.openapi([route], "Library", "2.0")?
```

The exporter emits a `multipart/form-data` request body with an object
schema. A file uses `format: binary`. A repeated field becomes an array,
and a required array must contain at least one item. `x-min-bytes`
and `x-max-bytes` apply to each part's payload. The route's
`x-max-body-bytes` also covers headers and boundaries. The handler
must enforce the declared fields and limits, for example with
`controller.multipart_index`. Inspection lists declarations without
looking at request data.

Keep a `.Form` parameter when the endpoint also accepts
`application/x-www-form-urlencoded`. That parameter determines whether
the request body as a whole is required. With only multipart data the
body is required when any part or a `.RawBody` parameter is required.
A raw copy adds no second media type in that case. The exporter rejects
mixed JSON body parameters, duplicate or invalid names and inconsistent
byte bounds. Routes without multipart fields keep their original
inventory and schema output.

### Declaring JSON object schemas

Use `routes.openapi_with` to supply the JSON fields of types you own.
Components exist only while exporting a document. Ordinary routes and
their dispatch indexes carry no extra fields.

```blood
let models = [
    routes.ObjectSchema {
        name: "BookInput",
        properties: [
            routes.Property { name: "title", min_length: .Some(1), max_length: .Some(255) },
            routes.Property { name: "published", value: .Date, required: false },
            routes.Property { name: "stage", value: .Enum(["draft", "printed"]) },
        ],
    },
]
let document = routes.openapi_with(table, "Library", "2.0", models)?
```

For flexible metadata, use `.AnyObject` to permit arbitrary JSON object
members. Use `.Object("BookInput")` to refer to another declared component.
`.Base64` documents a string with `contentEncoding: base64`. For an array,
`min_items` and `max_items` bound the list, while `min_length` and
`max_length` describe each text or Base64 element. Use `minimum` and
`maximum` for inclusive bounds on each number or integer.

An exact match with a JSON body type or the response type emits a
`$ref` under `application/json`. For a top-level `Vec<BookInput>` or
`std.Vec<BookInput>`, the schema is an array and its items refer to
`BookInput`. Unregistered types retain their usual metadata. Each property defaults to a required, non-null string.
`required: false` permits omission. `nullable: true` permits explicit JSON
null, and `array: true` applies the type and any bounds to each element.
Use `.Object("BookInput")` for nested values or page entries. Forward
and recursive references work. Missing targets, invalid component names,
inconsistent bounds, and duplicate components, fields or enum members
return `DeclarationError`.

These declarations document the JSON representation. Validation still
belongs in the application. [schemas_tests.blood](schemas_tests.blood)
exercises a derived service, a nested page and an optional cursor.

### Response headers and alternative outcomes

An optional fifth argument to `openapi_with` describes other outcomes.
Use a route ID from the table, including when the route came from a typed
service. Repeating the primary status lets you add headers and a description
while keeping the service response type.

```blood
let tag = routes.ReplyHeader { name: "ETag", required: true }
let replies = [
    routes.Reply { route_id: 50, status: 200, headers: [tag.clone()] },
    routes.Reply { route_id: 50, status: 304, headers: [tag] },
    routes.Reply { route_id: 50, status: 404, description: "No such book" },
]
let document = routes.openapi_with(table, "Library", "2.0", models, replies)?
```

The exporter rejects duplicate route and status pairs, unknown route IDs,
conflicting primary types, JSON components on bodyless statuses, duplicate
headers under case folding and `Content-Type` in a headers list. Use
`response_type` on the reply to declare JSON content. Headers use the
same scalar schema rules as request parameters. A route without a primary
status keeps a default response alongside any numbered cases. This list
affects documentation only. Handlers still enforce request conditions and
set the actual statuses, headers and bodies.

## Verification

[Native measurements](../../bench/results/b1333f9/README.md) cover a
128-route table and parent-to-child dispatch of a 64 KiB body, along with
link construction. The terminal forward avoided one full buffer copy.
[The follow-up run](../../bench/results/ca91135/README.md) records the
smaller capture and query allocations. To check the 17 routing budgets
without running unrelated fixtures, save the JSON output from the
`route_` filter and run `python3 bench/allocations.py --routes REPORT`.

Run `blood test pkg/routes` for the matching, composition, dispatch and
export contracts. `blood bench bench/layers -k route_ --json` isolates dense and sparse
ID lookup, owned resolution and borrowed route information, checked paths
with query encoding and wildcard host selection. The tables are built before
timing. A complete request still includes the application and the transport.
