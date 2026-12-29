# Sending a browser form to a write action

HTML forms can submit a POST with a hidden `_method=patch` field. That form
should reach the same update action, guards, middleware and public route ID
as a native PATCH client. An ordinary POST should keep its existing meaning.

[Phoenix's Plug guide](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/plug.md#L160-L164)
describes the POST override. Its [endpoint template](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/endpoint.ex.eex#L43-L54)
places it between parsing and routing. Blood has already selected a route,
execution lane and body limit before giving an application a buffered body.
Make the POST and its allowed destinations explicit in that same table.

## Declare the public entry

```blood
let book = routes.Resource {
    first_id: 100, controller: "books", path: "/books",
    only: .Some([.Show, .Update, .Delete]),
}
let root = routes.Scope { max_body: .Some(8192) }
let table = root.resources(book)?
table.push(routes.Route {
    id: 200, method: .Post, pattern: "/books/{id}", handler: "form", max_body: .Some(8192),
})
let actions = book.actions()?
let forms = routes.FormMethods.new(table, [
    routes.FormPost { id: 200, targets: actions.form_targets() },
])?
```

Register the entire table on the listener, including ID 200. Use a
fail-closed handler for an entry that only accepts overrides. An update
form can use the verified update action's path. The browser submits a POST
to the same path as the native client.

- `form_targets()` includes the enabled update and delete IDs. Supply a
  smaller list such as `[105]` to allow only PATCH. A singleton resource
  can reuse its create POST with `allow_post: true` if that action should
  also accept forms with no override or an explicit `post`.
- `forms.target(200, .Patch)` reports the declared ID, here `.Some(105)`.
  A stale ID, repeated binding, nonlocal forward, different path pattern,
  different capture encoding or different lane fails during startup.
- Build one policy per host or mounted table, from the same complete
  declarations used for ingress. Each policy compiles a matcher once
  and stores the allowed targets by POST ID. Ordinary tables incur no
  additional registration or request work.

## Verify the POST when rendering

A child application can use PATCH internally while its parent accepts
only POST. A normal checked PATCH destination carries PATCH through the
mount. The browser will actually send POST, so checking the PATCH alone
cannot verify where the form goes. See how [Phoenix builds paths through
a forward](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L1104-L1123)
and [adds a mounted prefix to the connection](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router/route.ex#L47-L57).

Build the leaf with the action ID the child will run. Call
`forms.submission` **before** forwarding it. The resulting
`selected.method` tells the renderer which hidden override to send.
Forward `transport` through every parent just like a service target.
For example, the parent below exposes only the two routes for the POST
prefix and its descendants.

```blood
let office = routes.Scope {}.forward(routes.Forward {
    first_id: 300, path: "/{team}/desk", handler: "books", methods: [.Post],
})?
let parent = routes.links(office)?
let books = routes.links(table)?
let update = actions.id(.Update) ?? fail std.NotFound {}
let action = books.destination(update, [("id", "7")])?
let send = forms.submission(200, update, move action)?
let target = parent.forward(300, [("team", "East + West")], move send.transport)?
assert send.selected.method == .Patch
assert target.path() == "/East%20%2B%20West/desk/books/7"
```

The call checks the entry's policy and rechecks the action and POST IDs
against its own router. A missing policy gives `FormError.Unbound`. A
different method or target gives `FormError.NotAllowed`. An ordinary POST
needs `allow_post: true`. A changed table or shadowing sibling can still
return `LinkError` in the child or a parent. Both checks keep an existing
encoded query, including an explicit empty one. Append fragments and
query fields through the usual [destination helpers](README.md#composing-forwarded-links).

The same check accepts a leaf built with `books.typed<T>`. See
[the typed book path in a Git consumer](../../tests/routes/consumer.blood).
An ordinary form posting to a plain POST route can continue using
`books.destination(id)` without installing a method policy.

Only apply this conversion where the POST actually becomes the effective
method. The client cannot choose a route ID. The incoming request still
needs its normal admission limits, authentication, token check and
dispatch through `forms.run`. See [the refusal cases](submissions_tests.blood).
Follow a real POST through the [regional postage desk](../../tests/testkit/desk.blood).
The [browser check](../testkit/endpoint/README.md#submit-the-editors-forms-to-the-actual-write-routes)
also submits DELETE from a button inside the edit form.

## Dispatch before the action pipeline

Call this in the buffered worker after the checks that must see the
original method. The example selects from the body on this worker.
The application supplies `endpoint.Application`.

```blood
if !forms.applies(req) { return endpoint.dispatch_worker(req, received_ns) }
let verb = try { controller.form_method(req, controller.Limits { bytes: 8192 })? } catch {
    err => return http.Response.empty(err.status()),
}
let reply = try {
    forms.run<http.Response>(mut req, verb, { effective, _selected =>
        endpoint.dispatch_worker(effective, received_ns)
    })?
} catch {
    err => return http.Response.empty(err.status()),
}
return move reply
```

Only a form POST on a bound ID triggers parsing. Check authentication
and cross-site request forgery protection for **every** write. A
cookie-authenticated site can parse once with `controller.form_data`,
verify `parts.csrf_field()?` against the original
request, then use `parts.form_method()`. The parser requires a single
Content-Type for both supported form encodings. Never select a verb from
a query, merged parameters, a method override header or a cookie.

For a route that also accepts JSON, select [the body parser and token check](../controller/README.md#accept-json-overrides-on-a-selected-post)
explicitly on that worker. `inputs.body_method(req.method())` reads only
body fields. The route binding and middleware remain the same.

The target's middleware and action run once. Steps on the entry POST
run only if the POST itself is selected. Put common checks before the
switch or on every target. The application observer sees the effective
verb and path pattern. The handler gets the selected ID. The callback
can also log `selected.original_method` and `selected.original_id`. The outer HTTP metadata stays unchanged.
After the callback, `req.method()` and `req.route_id` again describe
the POST, including when the action returned a rejection. Use
`forms.select(req, verb)` to check a target without changing the request.

The [postage editor](../../tests/testkit/quote_forms.blood) uses
`views.form` and verifies a session token before dispatching on a worker.
Its [listener test](../../tests/testkit/compare.py) submits the returned
hidden fields and checks the action, the original method and cookie changes.

## Bounds and errors

- Keep the POST's admission limit tight. The server buffers at most the
  smaller of its own and the POST's limits. The target may impose an
  additional, lower bound after buffering. Exceeding either yields 413.
- `controller.form_method` accepts URL-encoded or multipart form data
  and returns 415 for other POST bodies. An invalid, duplicate, grouped or
  file-valued selector gets 400. Native verbs skip this parsing.
- Missing or disallowed methods and a matching path that would select
  a different target get 400. The listener still owns unmatched paths
  and method errors, including a 405 for a more specific literal with
  no POST. A call to `select` or `run` on an unbound request is an
  application wiring error, reported as 500.
- Selection checks the target against the original path and capture
  spans. It keeps raw bytes, headers, query and body in place. Selecting
  a route uses no heap allocation. Parsing a form and the application's
  callback each have their own costs. A refusal before calling
  `endpoint.dispatch_worker` has no application request ID.

## Measure the method switch

Run `python3 tests/routes/path.py HEAD --bench` from the checkout.
The [external Git consumer](../../tests/routes/allocations.blood) prepares
a buffered POST with a path capture and query. `form_switch` checks the
binding, resolves PATCH to a sparse ID, calls a handler that inspects both
identities and checks that POST was restored. `form_bypass` checks an
unbound POST in the same table. Both fixtures start after listener
matching. Neither includes form decoding, session work or response bytes.
With Blood 0.0.25 on x86-64 Linux, both measured zero heap allocations
and zero bytes per iteration. The [allocation checks](../../tests/routes/path.py)
enforce that limit.

The outbound `form_submission` fixture starts with an already encoded
service target and a query containing escaped or repeated values. It
checks the action through `from_target`, verifies both IDs through
`forms.submission` and reads the resulting local POST path. This also
used zero allocations and zero bytes in five samples. Constructing a
path from fields, adding a mount and rendering a form are separate work.
