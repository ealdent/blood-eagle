# Stateful controller tests

The in-process client runs the standard Blood HTTP parser and router with the application's exchange. Every client owns a separate cookie jar and a clock in Unix seconds. Use the same service layers for the lifetime of the client. For an ordinary `http.App` layer such as the synchronous endpoint adapter, add `http.Exchange.FromApp`.

```blood
provide { Demo, http.Exchange.FromApp } {
    let client = testkit.Client.new()?
    let result = client.post_form("/login", [("email", "sam@example.com")])?
    assert result.status == 303
    let page = client.follow(result)?
    assert testkit.html(page, 200)?.contains("Welcome")
    client.now_secs += 3600
}
```

Start clients with a host, secure flag and initial clock. Defaults are localhost, true and zero. The secure flag controls cookie acceptance and transmission. No TLS or network I/O occurs. The test clock controls cookie expiry only. Provide a clock service to control the application itself. `reset` clears all cookies and `cookie(name, path)` looks up a matching value.

To match an HTTP/1 listener's framing limits, pass its `http.Config` to `testkit.Client.with_config(config)?`. This constructor accepts the same host, secure flag and cookie clock after the configuration. For example, a client configured with `http.Config { max_headers: 8 }` rejects a ninth header with 431. These checks run before the application. Each request starts with a fresh in-memory connection, so a client can carry cookies across calls without sharing a socket or exercising network timeouts.

If your application uses bounded workers, [dispatch through its worker and inline handlers](endpoint/#exercise-worker-routes-in-process). Omitting that test layer keeps the standard harness behavior and runs every buffered request through the inline exchange.

`post_form` preserves duplicate keys. `post_json<T>` and `testkit.json<T>` use the application's JSON types. Use `send` with any `http.TestReq` to add custom headers or select other verbs. `follow` follows one local 301, 302 or 303 as GET. Explicitly choose a method and body for a 307 or 308. Errors distinguish malformed requests, rejected cookies, redirects and mismatched response assertions. For streaming, overload or shutdown use a real listener.

Run `blood test pkg/testkit` for [examples](client_tests.blood).

## Exercise a different origin

The client sends the configured Host value, including any port, to the
application. It gives the [HTTP cookie jar](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/client/cookie_jar.blood#L1306-L1346)
just the hostname or bracketed IP literal. Passing the whole Host header
there used to reject cookies on ordinary development URLs with ports.

Use `change_origin(host, secure)` for another origin served by the **same
in-process application**. Pass the Host header value, such as
`localhost:4000` or `[::1]:8080`, and choose HTTPS cookie handling with
the second argument. A scheme, path or malformed port fails with
`Error.InvalidTarget` and leaves the previous origin intact.
`follow` continues to reject absolute URLs. Choose trusted destinations
from test configuration.

```blood
let client = testkit.Client.new("orders.example.test:443", true, 100)?
client.set_cookie("theme=night; Domain=example.test; Path=/; Secure")?
client.set_cookie("local=orders; Path=/; Secure")?
client.change_origin("help.example.test", true)?
assert client.cookie("theme") == .Some("night")
assert client.cookie("local").is_none()
```

- A change of scheme, hostname or effective port clears **all** recycled
  headers, including Authorization. ASCII case changes and spelling out
  the current default port (80 for HTTP or 443 for HTTPS) keep the same
  origin. The client also uses this rule to check an explicit Host when
  recycling. Other hostname spellings are distinct.
- As in [RFC 6265 §8.5](https://www.rfc-editor.org/rfc/rfc6265#section-8.5),
  cookies can follow a port change. The same jar applies domain, path,
  security and expiry checks on each call. The simulation has no TLS
  handshake, remote peer, or top-level browsing context for cross-site
  policy. See [the origin tests](origins_tests.blood).

## Reuse a browser or API session

A client stores response cookies and applies path, domain, secure and expiry rules. To seed a test from an earlier response, use `client.set_cookie("id=demo; Path=/; Secure; Max-Age=60")?`. Supply a path without a query for path-relative cookies. The client clock is in seconds.

To [delete a request cookie](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L255-L265),
use `client.delete_cookie("id")?` for the current host at `/`, or
`client.delete_cookie("id", "/orders")?` for a cookie scoped to
`/orders`. Supply the exact cookie path. The jar applies a
`Max-Age=0` expiry, preserving cookies on other paths and all recycled
headers. A missing entry already meets the request. Use `set_cookie`
with an explicit Domain attribute to expire a parent-domain cookie.
Removing a client cookie leaves server-side records alone.

Call `client.recycle(previous)?` with a borrowed `http.TestReq` to carry
Accept, Accept-Language and Authorization into subsequent requests at
the same origin. As in [Phoenix.ConnTest.recycle](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex),
an explicit list replaces these default names. For example,
`client.recycle(previous, ["Accept", "X-Locale"])?` copies only those
fields. Supply `[]` to clear them. Use only synthetic credentials in tests.

Names are case-insensitive. All values of a chosen field stay in wire order.
One explicit field on a later request overrides its entire list for that call.
Invalid names, another host, and attempts to select Host, Cookie, framing or
connection headers fail without replacing existing defaults. The cookie jar
continues to follow the response cookies. Use `clear_headers` to stop
recycling while keeping cookies, or `reset` to clear both.

```blood
let first = http.TestReq.get("/orders").header("Accept", "application/json")
client.recycle(first)?
let result = client.send(move first)?
let body = testkit.response(result, 200)?
assert !body.is_empty()
```

### Carry headers from a completed request

Use `send_and_recycle` to send once and keep selected **request** headers
from that call. This covers the [request-to-request handoff in
Phoenix.ConnTest](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L459-L502).
A successful response or redirect (200 through 399) replaces the client's
defaults. To retain headers after a completed error response too, pass
`.Completed` after the list of names.

```blood
let first = http.TestReq.get("/orders").header("Accept-Language", "fr")
let reply = client.send_and_recycle(move first)?
assert reply.status == 200
let detail = client.get("/orders/7")?
assert detail.status == 200
```

The second call sends the selected language. A later
`client.send_and_recycle(request, ["Accept-Language"], .Completed)?`
keeps only that field, including an inherited value if this request did
not override it. Each explicit field replaces all inherited values of the
same name. Pass `[]` to clear the defaults after the current call. Use
ordinary `send` for a one-off override. The [chain tests](chain_tests.blood)
cover repeated names, rejected and malformed calls, and expiry.

The client validates the target and header selection before dispatch.
Neither policy changes the defaults on a failed call. Response cookies
follow the usual jar rules even after an error, so a 401 can expire a
cookie. The opt-in operation serializes the request once for field
selection in addition to normal HTTP handling. It never remembers the
body. Use only synthetic credentials.

When defaults exist, the built-in GET, DELETE, JSON, URL-encoded and
multipart helpers know which fields they supply. They add the inherited
ones directly, replacing the full Content-Type group for JSON and form
requests. This avoids serializing an upload just to inspect its headers.
A custom `client.send(request)` still checks the request first so any
explicit field takes precedence. Both paths use the same HTTP parser
and body limits. See the [request builder tests](builder_tests.blood).

For structured query and form inputs, the [endpoint test
helpers](endpoint/#build-query-and-form-requests) return an ordinary
`http.TestReq` ready for either send method.

Use `put_json`, `patch_json` and `delete` for the remaining resource verbs. `response` checks the transport and status before borrowing the bytes. `text`, `html` and `json` also check the response media type.

## Assert redirects

`redirected_to(reply, 303)?` returns the single Location header for a redirect of exactly that status. It can inspect an external URL without following it. The client never follows an external redirect. Use `redirected_params(router, reply, id, 303)?` to assert that the target matches the expected GET route, ignoring fragments and query parameters. A final method argument selects another verb. `path_params(router, method, target, id)?` checks a local target directly. Both return named, percent-encoded path captures. A static route shadowing the intended parameter route fails the assertion. See [the request and redirect tests](recycle_tests.blood).

[Phoenix.ConnTest.redirected_params](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L576-L607)
can inspect an absolute Location. When the destination belongs to the
client's own origin, `client.redirect_target(reply, 307)?` checks the
status and one Location, then returns the local HTTP target. Choose the
method and body explicitly. For example, a client can resend a POST
after a method-preserving redirect.

```blood
let first = http.TestReq.post("/legacy").bearer("demo").body_text("sku=40")
let moved = client.send_and_recycle(move first)?
let target = client.redirect_target(moved, 307)?
let parts = testkit.path_params(router, .Post, target, 2)?
assert parts.get("id")? == "a%2Bb"
let reply = client.send(http.TestReq.post(target).body_text("sku=40"))?
```

The [executable test](targets_tests.blood) uses an explicit default
HTTPS port in the Location and an implicit one in the client. The
[origin rules](#exercise-a-different-origin) apply to either spelling.
The helper keeps path and query escapes, duplicate names and a bare
`?`, and drops the fragment. It rejects cross-origin destinations,
credentials in a URL, `//host` references and relative paths. It
neither resolves browser-relative links nor follows redirects. The
plain `follow` still accepts only local 301, 302 and 303 redirects.

For a separately configured public origin, proxy directory or mounted tenant, use
[`routes.Matcher.published`](../routes/#check-a-public-redirect) on the
result of `redirected_to`. Supply a configured origin and the expected
route ID. Check typed captures before sending the returned local target
to the client. This keeps host selection explicit and requires no
changes to `follow` or the test client's dependencies. See the
[mounted quote test](../../tests/testkit/postage_tests.blood).

## Test a file form

The [multipart builder](multipart.blood) sends real wire bytes through the same client, including cookies and headers.

```blood
let form = testkit.Multipart.new()?
form.field("tag", "moon")?
form.file("images", "a.png", png_bytes, "image/png")?
form.field("tag", "sea")?
let reply = client.post_multipart("/images", move form)?
```

For a different verb or additional headers, call `client.send(form.request(.Put, "/images/7").header("X-Example", "yes"))?` with a new form. Finishing consumes the form. The builder preserves order, repeated keys, empty files and binary data. The default total wire body limit is 65,536 bytes. Pass another limit and optional boundary to `Multipart.new`. Choose 1 to 70 ASCII letters, digits, hyphens or underscores. The builder rejects invalid header values, embedded delimiter lines and over-limit parts before writing them. Use a raw `http.TestReq` for deliberately malformed requests.

Use `form.encoded_fields(text)?` to append ordered text parts from a
form-encoded string without a leading `?`. This accepts output from
[`endpointtest.Fields`](endpoint/#send-nested-fields-with-a-file) or
`http.format_query<T>`. Names and values decode once. Repeated names and
empty values stay in submission order. The same boundary, header and
size checks apply as for a single field. A failure rolls back the whole
batch without removing earlier files or fields. To bound decoding, the
input cannot exceed three times the remaining form capacity.

To run a route or a middleware prefix without the action, add [endpointtest](endpoint/) as a test dependency.
To seed a cookie or server-side session and inspect a pending flash without consuming it, use [sessiontest](session/).

Try the [document preview](endpoint/README.md#select-parcel-documents-in-the-browser)
for an ordinary multi-file chooser in the browser and on two workers.

### Choice group costs

Run `python3 tests/testkit/allocations.py --selections` on a local
commit. The [selection benchmarks](../../tests/testkit/bench/selections.blood)
create an independent consumer of [controller](../controller/README.md#read-a-marked-selection).
They start with decoded pairs and a nested form name. Each submitted
choice is 49 bytes. The four-value cases check every value's length.
The mixed case inserts an unrelated field between two values.

| Reading a marked list | Allocations per call | Heap bytes per call |
| --- | ---: | ---: |
| Absent | 0 | 0 |
| Explicit clear | 0 | 0 |
| Four values together, borrowed | 0 | 0 |
| Four values mixed with a sibling, borrowed | 0 | 0 |
| Four values mixed with a sibling, copied with `values()` | 5 | 360 |

These are warm Blood 0.0.25 measurements on Linux x86-64 with five
samples per case. The [driver](../../tests/testkit/allocations.py)
allows a little layout variation for the owned copy. Receiving and
decoding a message, rendering controls and saving the record happen
outside these measurements.

### File selector costs

Run the [file benchmarks](../../tests/testkit/bench/files.blood) against
a local commit with `python3 tests/testkit/allocations.py --files`.
The [driver](../../tests/testkit/allocations.py) creates an independent
Git consumer of the controller and test kit. It builds a multipart
message with one text field, one label and four proofs. Each timed
operation selects both controls and totals the file lengths.

| Parsed form | Bytes per proof | Allocations per call | Heap bytes per call |
| --- | ---: | ---: | ---: |
| Indexed, proofs together | 64 | 0 | 0 |
| Indexed, proofs together | 12,288 | 0 | 0 |
| Owned, proofs together | 12,288 | 0 | 0 |
| Indexed, label after two proofs | 12,288 | 1 | 64 |

These five-sample Blood 0.0.25 measurements exclude building and
parsing the message. The first consecutive set of matches uses the
original file positions. Further matches after a gap need an index
vector. The [selectors](../controller/file_list.blood) borrow filenames
and file data in both layouts. Budget for multipart decoding and for
any payload copies the application retains after dispatch.

## Check response types

Use `response_content_type` for the [Phoenix-style assertion](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L303-L344). It borrows the whole field, including the charset and any other parameters.

```blood
let reply = client.get("/catalog")?
let media = testkit.response_content_type(reply, "html")?
assert media.contains("charset=utf-8")
let page = testkit.html(reply, 200)?
```

A full type such as `application/json` compares the exact type and subtype, ignoring case and parameters. A short name such as `json` also matches structured suffixes such as `application/problem+json`. The `txt` and `bin` aliases select `text/plain` and `application/octet-stream`. Use a full type for extensions outside the framework's formats. Parameter interpretation belongs to the test.

The content type and body assertions reject duplicate or missing Content-Type fields and incomplete captures. The JSON reader uses the subtype or suffix rule. The HTML and text readers require `text/html` and `text/plain` respectively. For a response with no media type, use `testkit.response(reply, 204)?` to check the status and inspect raw bytes.

## Check client allocations

Run `python3 tests/testkit/allocations.py` in a Git checkout to check
the [external client fixture](../../tests/testkit/bench/client.blood)
against the committed source. Pass `HEAD --compare REV` to compare it
with another local commit. For the earlier measurements below, use
the parent of `Scope test cookies to hostnames and recycled headers to
origins` as `REV`. Both runs use the same fixture and active Blood
toolchain. Package resolution may use the network.

Each iteration builds a request, passes it through the in-memory HTTP
parser, router and handler, then processes the reply. Client creation,
router compilation and initial cookie and header setup happen before
the loop. The redirect case starts with a prepared 303 reply and
follows its Location to the same GET as the empty jar case. The last
two cases inherit Authorization and Content-Type. The upload case
builds a multipart body with a 16 KiB file and supplies its own media
type. Both revisions used a DNS hostname without a port on Blood
0.0.25, Linux x86-64.

| In-process request | Before the client changes | Current |
| --- | ---: | ---: |
| Empty jar | 15 allocations, 2,968 bytes | 15 allocations, 2,968 bytes |
| Follow a 303 | 16 allocations, 3,072 bytes | 15 allocations, 2,968 bytes |
| Send a matching cookie | 18 allocations, 3,296 bytes | 17 allocations, 3,232 bytes |
| Send and refresh a cookie | 25 allocations, 4,400 bytes | 22 allocations, 4,168 bytes |
| GET with inherited headers | 16 allocations, 3,232 bytes | 15 allocations, 3,096 bytes |
| Multipart POST with inherited headers | 30 allocations, 93,433 bytes | 28 allocations, 73,001 bytes |

The client splits the authority once when setting an origin, borrows
the path during cookie selection and reads Set-Cookie and Location
fields in place. The built-in builders can now add inherited headers
without first serializing a full copy of the body. The
[driver](../../tests/testkit/allocations.py) checks allocation counts
and allows some byte variation for layout changes. These figures
measure the test harness. No network or production worker is involved.
