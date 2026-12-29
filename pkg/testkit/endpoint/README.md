# Stop a test in the endpoint pipeline

Use `endpointtest.Bypass` to run the real route and selected middleware without the action. This is a separate test dependency for applications that use `endpoint.Site`. The [ordinary test client](../) can drive any Blood HTTP app.

```blood
provide { MySite, endpointtest.Probe.Empty, endpointtest.Bypass(.Through("browser")),
          endpoint.Silent, endpoint.Adapter(routes_for_tests()), http.Exchange.FromApp } {
    let client = testkit.Client.new()?
    let reply = client.get("/shelf/7")?
    assert reply.status == 204
}
```

Here `MySite` and `routes_for_tests()` are the application layer and its route declarations. The router parses the request once. The bypass chooses which declared steps to run. It applies the same step guards as the real endpoint. A skipped boundary ends the selected prefix without an enter or leave callback for that position. The probe runs when no entered step has stopped the request. The normal leave callbacks run in reverse order, even on a rejection. The final hook, observer and request ID still run. Misses and method errors take the ordinary routing error path.

* `.Route` calls the probe immediately after a route match.
* `.Through("browser")` includes the named step. Missing or repeated names give status 500 at stage `test.invalid_boundary`.
* `.BeforeAction` enters every declared step.

`Probe.Empty` supplies 204. An application probe can inspect the request and exchange, make assertions and supply its own response. See [the tests](bypass_tests.blood) for an example that returns a captured parameter and checks the unwind order.

An explicit pipeline controls its own steps. Only `.Route` is available in that case. To inspect the steps of a wrapped site, apply the bypass directly to a declarative site before adding wrappers such as [tracing](../../endpoint/tracing/). A bypass can skip application checks. Keep it in test wiring only.

### Test selected middleware in a chosen order

[Phoenix.ConnTest.bypass_through/3](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L556-L574)
can [name a sequence of pipelines](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L393-L410)
to run before a test inspects the connection. Use `endpointtest.BypassOnly`
to name the steps you want, in the order you want to exercise them.
For a route declaring `["require_auth", "format", "locale", "check", "mark"]`,
the following runs just the locale and format steps. Use a test probe
to inspect the resulting exchange.

```blood
provide { Reports, LocaleProbe, endpointtest.BypassOnly(["locale", "format"]),
          endpoint.Silent, endpoint.SharedSite(report_routes()),
          endpoint.Inline, endpoint.Worker, endpointtest.Dispatch } {
    let client = testkit.Client.new()?
    let reply = client.get("/ready/42")?
    assert reply.status == 200
}
```

Here `Reports` is the real site and `LocaleProbe` is the test's
`endpointtest.Probe`. The layer checks the whole list against the matched
route before any step runs. A name can occur up to its declared count.
An empty list, unknown step, extra repetition or explicit pipeline
returns 500 at `test.invalid_boundary`. For a route-only probe, use
`Bypass(.Route)`.

Each selected guard sees the original route and the state left by
the preceding selected step. A rejection stops the chain and skips
the probe. The entered steps unwind in reverse order. See the
[worker and inline examples](selection_tests.blood). An isolated test
can skip dependencies or authorization. Also exercise the complete
production chain with the ordinary client.

## Exercise worker routes in process

[Phoenix.ConnTest.dispatch](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L172-L245)
sends a request to the application endpoint. Testing the same boundary in Blood
requires choosing the right handler. With [Blood 0.0.25's HTTP test server](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/exchange.blood#L2077-L2104)
the worker pool is disabled and worker routes fall back to the inline
exchange. This can hide worker-only application behavior.

Keep the listener's exchange and worker layers. Add `endpointtest.Dispatch`
at the end of the test wiring. Here `Orders` supplies the application
layer and `order_routes()` returns its route declarations.

```blood
provide { Orders, endpoint.Silent, endpoint.SharedSite(order_routes()),
          endpoint.Inline, endpoint.Worker, endpointtest.Dispatch } {
    let client = testkit.Client.with_config(http.Config { max_body: 1024 })?
    let result = client.get("/orders/7")?
    assert result.status == 200
}
```

The client uses the existing HTTP parser and route table. Once a request
passes the body limit and header checks, the route's body plan chooses
either the configured `http.WorkerHandler` or the existing
`http.Exchange.handle`. Both execute synchronously. The exchange still
owns send, pull and close hooks. A worker upgrade returns 501 as on the
listener. The default HTTP worker handler also returns 501, so include
the application's worker in the test. A live connection keeps its normal
dispatch even if this test layer is present.

For a deadline test, include `endpoint.CheckAge(limits)` after the worker
and `endpointtest.ReceivedAt(start_ns)` **after** `Dispatch`.
The latter sets the monotonic receipt time for the in-memory request,
including header checks, worker, send and close hooks. Supply a controlled
`std.sys.Clock` in the same time domain. Without this override the HTTP
harness uses its synthetic timestamp. Pairing that value with a live clock
can make every request look stale. Cookie expiry uses the client's
separate clock in Unix seconds.

[Native cases](dispatch_tests.blood) compare admission a nanosecond before
the deadline and exactly at it, and cover the request gate, body cap,
`100 Continue`, redirects, cookies, tracing metadata and pull replies.
The adapter adds no queue or background tasks. Use a live listener to
measure admission capacity, contention, response limits, disconnects,
streaming backpressure or shutdown.

## Build query and form requests

[Phoenix.ConnTest](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L172-L221)
accepts nested parameters alongside the request method and path. Choose
the source explicitly in Blood. `endpointtest.query` appends fields to
the URL. `endpointtest.form` puts fields in an
`application/x-www-form-urlencoded` body and takes optional query fields
last. Both return an `http.TestReq`, so application headers, cookie
handling and [request recycling](../#carry-headers-from-a-completed-request)
work as usual.

```blood
let body = endpointtest.Fields.nested(std.json.decode<std.json.Value>(
    r#"{"label":{"name":"Café A + B","tags":["z","a","z"]}}"#)?)?
let options = endpointtest.Fields.pairs([("service", "next day")])
let request = endpointtest.form(.Patch, "/labels", body, options)?
let reply = client.send(request.header("X-Quote-Version", "1"))?
assert reply.status == 200
```

The request above sends `service=next+day` in the query. Its form body
contains `label[name]` and three `label[tags][]` fields in submission order.
`endpointtest.query(.Get, "/labels?page=1", options)?` keeps the original
target bytes and appends `&service=next+day`. Empty parameters preserve
a bare `?`. Neither builder accepts a remote target or fragment.

* `Fields.pairs` keeps duplicate names, empty values and order.
* `Fields.typed<T>` uses the application's `http.Query` codec.
* `Fields.nested` uses [the verified form encoder](../../routes/form_query.blood)
  without sorting. It accepts an object of scalars, nested objects and
  lists of scalars. Duplicate keys, brackets inside keys, oversized input
  and unsupported shapes fail before dispatch.
* `Fields.prepared` copies an existing `routes.FormQuery` as encoded,
  including its selected ordering.

Use POST, PUT, PATCH or DELETE for a form. These are the body verbs
decoded by [controller.ActionParams](../../controller/inputs.blood).
For file parts use [the multipart client](../#test-a-file-form).
For deliberately malformed requests use the lower-level HTTP test API.
The [native cases](fields_tests.blood) exercise every form verb and
both request sources through a worker.

### Send nested fields with a file

[Phoenix.ConnTest.dispatch/5](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L174-L221)
lets a test choose structured form data alongside a path. To exercise
the actual multipart decoder, reuse the same `body` and `options` in
a file submission. `options.target` appends the checked service query
to a local path. `encoded_fields` decodes the names and values into
individual text parts, including one part per array entry.

```blood
let target = options.target("/proof")?
let upload = testkit.Multipart.new(512, "m")?
upload.encoded_fields(body.as_str())?
upload.file("proof", "postage.bin", b"\x00proof\r\n\xff")?
let request = upload.request(.Put, target).header("X-Quote-Version", "1")
assert client.send(move request)?.status == 200
```

Build the mixed form only when testing a multipart handler. Ordinary
queries and URL-encoded forms reuse the encoded bytes directly. Appending
a batch of text parts [fails atomically](../#test-a-file-form) when an
entry is invalid or the whole message would exceed the form's byte limit.

## Compare an API with its listener

Run `python3 tests/testkit/compare.py` from the checkout. The
[driver](../../../tests/testkit/compare.py) builds a temporary, independent
package against the local Git HEAD. `testkit` and `endpointtest` appear
only in its `test_deps`. Dependency resolution can use the network.
The server listens on loopback and runs two workers.

To try the same pages yourself, run `python3 tests/testkit/compare.py --interactive`
from a terminal. The driver runs the checks and prints loopback links for
the estimate editor and the [public label preview](#preview-a-public-label).
Open those links in a browser. Press Enter in the terminal to stop the
listener and remove its temporary project. This mode also works with
`--browser` after the automated Chromium checks.

The [postage app](../../../tests/testkit/postage.blood) accepts a JSON
parcel on a worker. The worker adds `Cache-Control: no-store` to its
response. A successful POST sets a path-scoped quantity cookie and
redirects the client to an inline quote. The quantity is untrusted
input for an estimate and is checked again on GET. The test client
uses a loopback Host with a port. On the listener, Python's cookie jar
selects the header independently and verifies that the cookie does not
apply to `/quote-preview`. With a cookie issued on `shop.example.test:80`,
that jar sends it to `shop.example.test` and `shop.example.test:4086`,
but omits it for `other.example.test`. All traffic stays on loopback.
The in-process test also changes the port and checks which
[headers and cookies survive](../#exercise-a-different-origin).

The [in-process test](../../../tests/testkit/postage_tests.blood) reuses the
app's request limits, version check, worker and final response hook.
An ordinary inline test would skip the worker's cache policy. The driver
also checks the same refusals, redirects, cookies, headers and request
IDs over HTTP, then runs 24 orders with up to six clients in parallel.
A body larger than the route limit stops before any application hook.
A missing API version reaches the response hook without taking an
application request ID. A valid version with an invalid quantity reaches
the worker, receives an ID and returns 422. A second flow PATCHes nested
label fields alongside a typed service query and checks that neither
input can silently replace the other.

A third flow asks for a shareable quote using `X-Publish: 1`. The worker
builds an absolute 303 Location from a configured origin, a public
directory and a shop mount. A client configured for that public origin
checks [the full request path](../#assert-redirects), including `/edge`.
The local client refuses to follow the absolute URL directly. The
test [checks the public redirect](../../routes/#check-a-public-redirect),
strips the proxy prefix and sends the local target through both routers.
The child matcher verifies route 13, the quote action. The
[recorded parent request](#identify-the-selected-route) confirms that
route 21, the wildcard forward, handled the call. A different shop also
selects route 21 but receives an intentional 404 from the application.
The listener test supplies a different Host header and verifies that
the configured origin wins.

The client also sends a binary proof beside nested label fields and a
text field also named `proof`. The handler reads the selected service
from the URL, the label from the body and the file from its byte range.
Sending only the text fields yields 422. The driver repeats both
requests using separately constructed multipart wire bytes.

The [pricing layer](../../../tests/testkit/tariffs.blood) handles ground
and air quotes with one middleware step. Its [scope defaults](../../routes/DEFAULTS.md)
set the initial price and the unit cap. Only the initial price enters
mutable request state. A sample quote under `/rates/air` overrides the
cap and the initial price, retaining the air rate. At three units,
`/rates/air/full/3` returns 620 cents and `/rates/air/sample/3` rejects
with 422. The middleware sets `X-Rate-Zone` on the way out in either case.
The in-memory test distinguishes refusal from a routing miss. The driver
mixes 32 successful and refused requests across six clients and checks
that the query, headers and earlier requests cannot alter another price.
A separate [route-only probe](../../../tests/testkit/postage_tests.blood)
borrows the same settings by route ID before running any step. Both
requests return 204 without a zone header, including the sample the
full middleware would reject. Phoenix also [prepares the route during a
bypass](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L393-L410).

### Submit the editor's forms to the actual write routes

The [quote editor](../../../tests/testkit/quote_forms.blood) is an HTML
consumer of the same two-worker listener. A browser can GET `/quote/edit`
and POST its forms to `/quote` without the API version header. Update
uses `views.form` to emit a token and hidden method. Clear uses a
[detached method link](../../views/README.md#place-a-separate-action-inside-an-editor)
with a separate token field and DELETE override. The editor uses a
process-local key and a session cookie scoped to `/quote`. The fixture
[manifest](../../../tests/testkit/compare.py) grants `session → token`
randomness for that cookie. Its unencrypted
HTTP transport is for loopback tests only. Use a persistent key and
secure cookies over HTTPS for a deployed app.

1. The worker opens the existing session and checks its token against the
   original POST using the [body-only field](../../controller/README.md#read-a-submitted-token-before-writing).
   It uses the same bounded form data for the
   [method choice](../../routes/FORM_METHODS.md).
2. `PATCH` or `PUT` updates the estimate. `DELETE` clears it. Each verb
   has its own ID and runs the same middleware for native or form requests.
   The update action reads its own fields again from the buffered body,
   capped at 256 bytes, to keep the action independent of the worker.
3. The [native tests](../../../tests/testkit/quote_forms_tests.blood)
   check the action ID captured by `Record`. `X-Quote-Action` identifies
   the action's method. The worker sees the original verb again when
   setting `X-Received-Method`. Deleting a second time returns a middleware
   404 with the delete ID and no action header.
4. The driver parses the returned HTML, submits its hidden fields and
   follows the cookie changes across twelve sessions with six clients.
   It includes a multipart override and a native PUT with a conflicting
   hidden field. A bad token, repeated selector or body above the tighter
   target limit fails before application dispatch and receives no request
   ID. The outer worker response hook still applies.

Both editors render from a [record and a named layout](../../../tests/testkit/quote_layout.blood).
The compiler matches all ten fields to the literal. The
[catalog](../../../tests/testkit/postage.blood) prepares the layout at
startup. The two workers share that prepared layout and build a fresh record for each request. The renderer receives
the edit and clear forms as sealed HTML, navigation as local URLs and
the heading as text. See [typed templates](../../views/TEMPLATES.md#prepare-a-layout-with-a-record).

The delivery page also shares a [prepared list item](../../../tests/testkit/delivery.blood).
The worker checks the requested services against its prices. The
default list follows the order of the public menu.

Six of these sessions use **Open the regional desk**. The
[desk](../../../tests/testkit/desk.blood) accepts POST on a prefix
containing the office name. The child still handles PATCH, PUT and
DELETE. Before rendering a form the app [checks both routes](../../routes/FORM_METHODS.md#verify-the-post-when-rendering).
A shared cookie covers the office prefix and the ordinary editor.

The worker accepts one configured office, forwards its POST and checks
the session before dispatching the selected action. It reports that
office in `X-Quote-Desk`. The [native checks](../../../tests/testkit/desk_tests.blood)
verify that unknown offices and child paths cannot change a quote.
The quantity guard still runs on the child action. The browser writes
eight units through the desk, follows the redirect to the regular
editor, reopens the desk and clears the same estimate.

The regional page also has a [private token tag](../../views/README.md#let-a-same-origin-script-submit-an-edit).
Three desk clients read it from the returned page and send JSON with an
`X-CSRF-Token` header. First they check a submission without that token
fails before the application runs. The [worker](../../../tests/testkit/quote_forms.blood)
opts this desk into [body method selection](../../controller/README.md#accept-json-overrides-on-a-selected-post)
and keeps the ordinary editor form-only. Both paths still apply the
same quantity guard. This example decodes the buffered body twice. The
worker checks the token and selects the action within 512 bytes. The
router enforces the selected action's 256-byte limit before dispatch.
The endpoint passes only the request to the action, which reads the
body under that limit. A JSON update returns a 200 estimate and a
successful deletion returns 204.
The cookie change is identical for JSON and HTML.

One additional Chromium context uses `fetch` on the local form action.
It reloads the page after saving nine units and again after clearing.
The token stays inside the browser context.

For a real browser check, install the existing test dependencies with
`npm ci --prefix tests/chat --ignore-scripts` and run
`python3 tests/testkit/compare.py --browser`. Set `CHROMIUM_PATH` if
Chromium is installed outside `/usr/bin/chromium`.
The [browser test](../../../tests/testkit/browser.mjs) opens the ordinary
editor in two independent contexts with page JavaScript disabled. It
fills the rendered control,
clicks the submit buttons and checks the browser's POST fields, 303 to GET
redirects, updated totals and cookie scope. It clears the required Units
input before clicking Clear. The button sits inside the now-invalid
editor and submits only its own method and anti-forgery fields. A repeated
delete must reach the target's middleware and stop before the action.

One independent session follows **Delivery preferences**. It submits
a [checkbox list and a multi-select](../../../tests/testkit/preferences.blood)
through separate native forms. A 422 retains all three attempted updates,
marks only that group invalid and leaves the cookie unchanged. Clicking
**Preview updates** after correcting the draft returns the two choices
without saving. A second tab still shows the original values. Both
[submit buttons](../../views/SUBMITTERS.md) use the same URL, checked
token and validation rules. **Save updates** replaces the update
settings. The other group keeps its own values.
The browser then clears both groups and clicks **Restore defaults**.
That standalone POST contains only its anti-forgery field. The two-worker
driver also checks twelve independent preference sessions through the
same handler.

A separate context follows **Split a shipment** to the
[nested parcel editor](../../../tests/testkit/parcels.blood). The browser
adds a parcel while a required field is blank, reorders the populated
rows and removes one by its stable key. A separate multiple select on
each parcel records handling notes through a [marked row field](../../views/ROW_EDITS.md#keep-a-separate-list-on-every-row).
The browser clears one selection, inserts a row at the front and submits
a total after correcting a validation error. It reopens the editor and
checks both parcels independently. Only the activated button is sent
with each POST. See [the row policy](../../views/ROW_EDITS.md)
for the bounds, session assumptions and checks against forged edits.

The editor's **Compare delivery** link offers an ordered
[multi-select](../../views/README.md#mix-individual-choices-groups-and-separators).
After saving seven units the browser selects Ground, Express and Collect
locally. The GET sends three `service[]` pairs. The
[handler](../../../tests/testkit/delivery.blood) looks up the same rate
limits and pricing as the JSON routes. It returns 284, 780 and zero cents.
The Sample option is disabled at that quantity. The
[request tests](../../../tests/testkit/delivery_tests.blood) check that
requesting it directly still returns 422.

Choose **Table by service** or **Table by price** to render the same
validated offers as a [keyed grid](../../views/KEYED_GRIDS.md).
**Compare services** still returns the original list. The
[table](../../../tests/testkit/price_grid.blood) uses one public code
per row. **Table by price** puts collection first and keeps the
`offer-air` row attached to Express. Every row contains an independent
GET form. **Only Express** submits the service and the coverage choice,
and the worker looks up the price again. Both workers share the same
prepared headings and controls.

The listener check uses twelve cookie jars, quantities from one to
twelve and both insurance values across six concurrent clients. Each
jar compares both orders and sends a duplicate order, which returns
400. Chromium checks the row IDs before and after reordering and opens
one covered quote with page JavaScript disabled.

### Share a comparison

Choose **Open public comparison** below the table. The link exposes
each selected service, quantity and coverage choice as
[typed, numbered records](../../routes/RECORDS.md). Omit any fields the
customer cannot publish safely. The table displays a notice explaining
what the URL contains. Its checked destination is prepared at startup.

The [recipient page](../../../tests/testkit/shared_rates.blood)
uses only the query. It ignores cookies and accepts no price, session
ID or hidden form token. It recalculates each row using current tariffs
and shows the choice of cover, quantity and price in the shared order.
For seven units with cover the sorted prices are zero, 334 and 830
cents. This comparison is a fresh estimate each time it opens.

The [native tests](../../../tests/testkit/shared_rates_tests.blood)
also pass a prepared query through `endpointtest.Fields.prepared` and
submit interleaved records. They reject unknown columns, duplicate
services, disabled quantities and gaps. Each of the twelve sessions
reopens its link without a cookie jar. Chromium follows
the same URL in a new context and checks that the server sets no cookies.

When a recipient changes a quantity, **Recalculate** submits a fresh
GET to the same path. A malformed number stays in the text input
beside its validation message. Other rows keep their own values,
including valid entries. The [review handler](../../../tests/testkit/reprice.blood)
returns 422 and omits the prices until every row is valid. Correcting
the fields recalculates every price. The sender's estimate and the
recipient's cookie jar are unchanged.

The handler uses [record drafts](../../controller/README.md#let-the-user-correct-a-row)
to retain submitted text. It still rejects unexpected fields, missing
or duplicated controls and unrecognized service names. Line breaks and
null bytes cannot round-trip in a single-line input and return 400. Disabled
services and per-service quantity limits come from the tariff table.
The Chromium check submits a nonnumeric value and a quantity over the
air service limit together. Both messages point at their own controls.
Changing the quantities to four and three yields covered rates of 298
and 670 cents.

### Preview a public label

Open `/labels/preview` on the [two-worker listener](../../../tests/testkit/postage.blood).
The [label preview](../../../tests/testkit/tag.blood) uses three
[explicit field rules](../../views/formdata/VALIDATIONS.md) for a code,
a handling mark and a number of copies. The form is a read-only GET.
Use public examples because all three fields appear in the address.

Try 📦 as the code, a two-line mark with `A` and `B📦`, and three copies.
The mark fills five UTF-16 units in the browser. It still fits after submission
because the multiline rule counts a paired carriage return and line feed
once. The browser rejects zero, 51 and 1.5 copies before a network request.
It accepts three spaces for the code. The server requires a non-whitespace
character and returns 422 with a field message. The next submission can
correct it.

A client that sends `copies=1e1` directly gets a text input holding
the original value. An initial plus, as in `copies=%2B3`, also stays
visible in a text input. Enter `10` to restore the number input. A null
byte or a line break in a single-line field returns 400. An invalid
submission never produces a sample. [Native tests](../../../tests/testkit/tag_tests.blood)
cover malformed, missing, duplicate and unknown fields. The listener
checks twelve previews and twelve independently invalid requests. The
Chromium run exercises both rejection paths without page JavaScript.

### Select parcel documents in the browser

Follow **Preview documents** in the quote editor. The
[preview handler](../../../tests/testkit/proofs.blood) builds a native
multipart form with an optional label and a
[multiple file chooser](../../views/README.md#choose-multiple-files)
outside the form. Its explicit form ID associates the files with that
submission. The worker checks the existing session and hidden token,
then reads `parcel[label]` and `parcel[proofs][]` through the
[file selectors](../../controller/README.md#read-one-file-control).

The preview shows the individual proof sizes in order and the combined
size including the label. It keeps no files, returns no names, and
renders a fresh empty chooser. Only this POST takes up to 2,048 bytes,
enough for the multipart envelope, four parts of up to 192 bytes each
and the token field. The example deliberately uses tiny limits. An
empty label input still contributes a file part in Chromium.

- The [in-process client](../../../tests/testkit/proofs_tests.blood)
  submits three proofs with the label between them, including two files
  with the same name. It also checks mismatched tokens, competing text
  fields, a file over its limit and a request over the route limit.
- The [HTTP driver](../../../tests/testkit/compare.py) runs 12 independent
  preview sessions on the two workers. The per-file 413 response comes
  from the worker and carries a request ID. Rejection of the whole
  envelope precedes dispatch.
- With `--browser`, Chromium submits an empty chooser and receives 422.
  Three selected proofs of 3, 0 and 2 bytes plus a 5-byte label produce
  a 10-byte packet. A named empty proof by itself succeeds with zero
  bytes. The page runs without JavaScript.

### Read a private estimate

The same editor session can request an optional
[dashboard representation](../../../tests/testkit/estimate_script.blood)
at `/quote/estimate.js`. The handler requires an existing session and a
valid quantity. The response contains only the numeric estimate. The
[site's final hook](../../../tests/testkit/postage.blood) applies the
[private script policy](../../controller/README.md#protect-a-private-javascript-response)
to this route only. The outer worker keeps its existing `no-store` policy.

The listener checks ordinary and legacy browser reads alongside denied
navigations in twelve sessions. A separate Chromium context runs a
same-origin `fetch` with the browser's own request metadata and reads
the response as text. Visiting the same URL directly returns 403. The
native form checks continue to run with JavaScript disabled.

## Assert that a failure produced the reply

For the equivalent of a [Phoenix error assertion](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L677),
wrap the site with `Record`. An ordinary 404 could mean a route miss, an
action fallback, or an intentional response. `error_sent` checks the
specific [failure path](../../endpoint/failure.blood) and returns the
HTTP body for further checks. It requires a 4xx or 5xx status.

```blood
let errors = endpointtest.Errors.new()
defer errors.release()
provide { Orders, endpointtest.Record(errors), endpoint.Silent,
          endpoint.Adapter(order_routes()), http.Exchange.FromApp } {
    let client = testkit.Client.new()?
    let missing = client.get("/orders/7")?
    let body = errors.error_sent(missing, .Fallback(404))?
    assert std.bytes.eq(body, b"order unavailable")
}
```

Here `Orders` resolves a typed error through an application fallback
and `order_routes()` supplies the application's route table. The
[executable cases](errors_tests.blood) also exercise `.Rejected(403)`
from middleware and `.Routing(405)` for a wrong method.

Place the recorder outside other site wrappers so it sees the result
after their final hooks. It keeps only the request ID, method, selected
route ID, failure classification and final status. Check the response
immediately in a serial test, using one recorder per adapter. Each
assertion consumes the latest completion,
even on a mismatch. The response ID must match and the selected status
must survive the final hook and HTTP serialization. A direct response
with the same status fails this assertion. Use `testkit.response` for
that case. A native process trap or a listener refusal before dispatch
cannot produce a recorded application failure.

## Identify the selected route

[Phoenix.Controller](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L319-L334)
lets a test inspect the selected action on its connection. Two handlers
can return the same status and body. To tell them apart in Blood, read
the ID captured by the same `Record` layer after the real dispatch.
Call `completion` in place of `error_sent` for this reply. Either one
consumes the event, including when the check fails.

```blood
let selected = endpointtest.Errors.new()
defer selected.release()
let compiled = routes.matcher(pages())?
provide { Pages, endpointtest.Record(selected), endpoint.Silent,
          endpoint.SharedSite(pages()), endpoint.Inline, endpoint.Worker,
          endpointtest.Dispatch } {
    let client = testkit.Client.new()?
    let reply = client.get("/pages/new")?
    let event = selected.completion(reply)?
    assert event.method == .Get && event.status == 200
    assert event.route_id == .Some(0) && event.failure.is_none()
    let id = event.route_id ?? fail endpointtest.Mismatch.OtherRequest
    let route = compiled.declaration(id) ?? fail endpointtest.Mismatch.OtherRequest
    assert route.handler == "new"
}
```

Here `pages()` declares two routes that render identical pages.
[The test](completion_tests.blood) checks which one the router selected.
Look up IDs in the same declarations you gave the adapter. This uses
the existing index and never matches the target again. No request path,
query, header, body or application error text enters the event.

- The method is the one presented to the endpoint. HEAD can select a GET
  declaration. A worker using form dispatch presents the effective verb.
  A matched route retains its ID even if middleware rejects the request.
  For a forwarded application the ID belongs to the recorded endpoint.
- A routing miss or method error has no selected ID. A deliberate 404
  from a matched action has an ID and can have no failure.
- `status` reflects the final application hook. `failure` records the
  selected fallback, routing error or rejection, even when a hook
  [changes the status](errors_tests.blood). A later change during HTTP
  serialization fails the check.
- An early transport refusal can skip the endpoint entirely. A recorder
  with no pending event reports `Mismatch.NoEvent`. A reply missing the
  single matching request ID fails the check and clears any pending event.
