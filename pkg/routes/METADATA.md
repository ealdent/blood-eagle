# Public route metadata

Use labels to record which team owns an action, or to check whether a
public page links to a staff page. A label belongs to the declaration.
A request can select a route but cannot override its labels.

[Phoenix.Router](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L856-L863)
exposes application metadata when a route matches. Blood Eagle keeps the
labels on the selected `Route` and in a separate `metadata` object in its
inspection JSON. They are public. Keep credentials, session data and
request-specific values out of declarations. Use typed per-request
[assigns](../endpoint/assigns.blood) for application state. Initialize them
from [typed defaults](DEFAULTS.md) to share policy across a scope without
publishing it.

## Declare labels once

```blood
let api = routes.Scope {
    prefix: "/api",
    metadata: routes.Metadata.new([("team", "platform"), ("audience", "public")])?,
}
let books = routes.Resource {
    first_id: 20, path: "/books", controller: "Books", param: "book_id",
    only: .Some([.Show, .Edit]),
    metadata: routes.Metadata.new([("team", "library")])?,
}
let table = api.resources(books)?
let edit = books.actions()?.id(.Edit) ?? fail std.NotFound {}
let staff = routes.Metadata.new([("audience", "staff")])?
for i in 0..table.len() {
    if table[i].id == edit {
        let changed = table[i].metadata.overlay(staff)
        table[i].metadata = move changed
    }
}
let compiled = routes.matcher(move table)?
```

`compiled.inspect(.Get, "/api/books/7/edit?audience=public")` selects
`Books.edit`. The metadata field in the resulting JSON contains
`{"team":"library","audience":"staff"}`. The show action keeps
`"audience":"public"`. A label named `handler` or `status` stays inside
`metadata`. The framework's handler and status remain separate.

[Metadata.new](metadata.blood) takes a vector of string pairs. It rejects
a blank key with `MetadataError.BlankKey` and a repeated key in the same
vector with `DuplicateKey`. Keys are case-sensitive. An empty value is a
present value. `entries()` borrows the pairs in declaration order.
`overlay` returns an independent set of labels. It replaces inherited
values at the original position and appends new keys in local order.

| Where labels are declared | Who inherits them |
| --- | --- |
| `Scope` | Nested scopes, mounted tables, resources, method groups, forwards and imported service routes |
| `Resource` | Every selected action and the scope returned by `member` |
| `Route` | That declaration and its copies made by `methods` |
| `Forward` | Both the exact and wildcard parent routes for every selected method |

The closest declaration wins. A separately compiled child has its own
labels. `inventory_through` lists parent and child declarations separately.
`explain_link` includes the labels on each selected step, including when
a different declaration shadows the expected route. An empty set of
labels omits `metadata`. A miss or a wrong method has no selected route.

## Read a label without routing twice

In a handler for the same table, use the route ID already selected by
HTTP. `get` borrows a string or returns `.None`. Outside a handler,
`compiled.route_info` exposes the same labels on `hit.route`.

```blood
let selected = compiled.declaration(req.route_id) ?? return http.Response.status(404)
let team = selected.metadata.get("team") ?? return http.Response.status(500)
http.Response.ok(team.to_owned())
```

Labels are intended for small, static sets. Lookup scans the pairs
without allocating. Scope expansion merges labels at declaration time.
Inspection builds a JSON map only for diagnostics. Applications choose
which labels to use in their own logs or measurements.

## Check a navigation rule

The public navigation test can flag links to the edit action. The
ordinary router still resolves the URL. Authorization belongs in the
request pipeline.

```blood
let examples: Vec<routes.LinkExample> = [
    routes.LinkExample { target: "/api/books/7", source: "navigation" },
    routes.LinkExample { target: "/api/books/7/edit", source: "navigation" },
]
let issues = compiled.check_links_where(examples, { hit =>
    hit.route.metadata.get("audience") is .Some(label) && label == "public"
})
assert issues.len() == 1 && issues[0].declined()
assert issues[0].metadata.get_cloned("team") == .Some("library")
```

A [link issue](check_links.blood) includes labels when a route was
selected. The issue omits the request target and capture values. Use
only public labels in the example's `source` field too.

Run `blood test pkg/routes` for the [declaration, HTTP, verified link
and inspection tests](metadata_tests.blood).
