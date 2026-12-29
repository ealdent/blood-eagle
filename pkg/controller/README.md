# Controller helpers

Use this package from an ordinary Blood `http.App`, an Eagle site or a test. No application globals or router dependencies are required. [An HTTP example](replies_tests.blood) accepts JSON and two form encodings on one action and returns the client's preferred format.

- [negotiate](accept.blood) selects an offered format using the request's Accept weights and wildcard specificity. The first offered format wins ties unless the application [sets another policy](#select-an-accept-policy). `accepts(req, formats)` checks an explicit `_format` query parameter first. An unsupported format yields a typed 406 error. Set `Vary: Accept` on cacheable negotiated responses.
- [query, form and json_body](params.blood) keep query, body and matched path parameters separate. Decode JSON into an application type. Malformed input is 400, a body over the limit is 413 and an unsupported media type is 415. Expose an explicit fallback if your validation layer uses 422.
- `params.require("name")` and `optional` reject ambiguous duplicates. Use `all` for repeated names. `nested("book")` peels one bracketed form namespace. `scrub` treats a blank optional value as absent. `method` allows a matched POST handler to choose a PUT, PATCH or DELETE action from its form. Protect these actions like any write.
- For the target action's own middleware and route ID, use [browser form routing](../routes/FORM_METHODS.md). `controller.form_method(req, limits)` reads a single scalar `_method` from a bounded URL-encoded or multipart POST. It ignores the query and override headers, rejects ambiguous keys and leaves every native verb unchanged. A missing field selects POST. Use `controller.form_data(req, limits)` to get both `index.fields` and `index.files` for either encoding. Reuse those validated fields with `params.form_method()` for plain URL-encoded data or `index.form_method()` to check file fields too. Keep the original POST for forgery checks.
- [multipart](multipart.blood) reads buffered form fields and file bytes. Size both the route limit and parser limits. The parser defaults to 64 KiB overall, 256 fields, eight files and 4 KiB headers per part. A submitted filename or media type is untrusted data. Choose storage keys and content policies in the application.
- [action and problem](replies.blood) separate typed domain failures from their public HTTP responses. Pass a typed fallback to `action`. `problem` provides generic HTML, JSON or text errors. Use Blood's response constructors directly for successful HTML, text, JSON and binary bodies.
- `current_url` uses a configured public origin. `redirect` accepts local paths, `redirect_external` requires allowed origins, and `download` attaches bytes with a safe display filename. `browser_headers` supplies defaults while preserving values set by the application.

Run `blood test pkg/controller` and `blood bench -k controller --json`.

## Select an Accept policy

Keep the default for existing actions. When a shared route serves both
a browser and a client that asks for JSON, [Phoenix 1.8.19](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1450-L1476)
can prefer HTML on a mixed wildcard header. Configure that choice
per action at startup. No request header identifies an authenticated
client or changes the policy itself.

```blood
let offers = controller.Offers.new<str>()
offers.add("json", "application/json", "api")?
offers.add("page", "text/html", "article")?
offers.policy = .PreferHtml
let index = offers.negotiate("application/json, */*;q=0.2")?
assert offers.entries()[index].value == "article"
```

| Policy | Selection |
| --- | --- |
| `.ServerOrder` | The first registered format wins a tie. This remains the default. |
| `.ClientOrder` | On an equal weight, prefer the earlier matching range in the Accept field. Use registration order when the same range selects several formats. |
| `.PreferHtml` | On a mixed list containing a positive `*/*` and another valid range, prefer an acceptable `text/html` offer. Otherwise use client order. |

Every policy first applies an explicit format and otherwise uses the
most specific range for each offer. A more specific match supplies that
offer's quality and position. The first occurrence at the same specificity
wins. Missing Accept or a lone `*/*` uses the first offer.

The HTML preference follows the [Phoenix browser examples](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/controller/controller_test.exs#L501-L522).
It can select HTML even if JSON has a higher weight. Keep it off API
routes where that would surprise callers. Blood Eagle parses the list
and respects exclusions. A quoted `"*/*"` inside a media parameter
cannot activate the preference. A wildcard with `q=0` cannot activate
it either. An effective zero for HTML excludes that page during Accept selection.
Only the offer's media type determines whether it is HTML.

Set `policy` on `Offers` or `Variants` before registering the action.
[Derived layouts](#inherit-a-layout-across-controllers-and-actions)
carry the original choice. An exact template name bypasses negotiation.
For a list of built-in formats, use
`let policy = controller.AcceptPolicy.ClientOrder`, then call
`policy.negotiate(header, formats, requested)?`,
`policy.accepts(req, formats)?`,
`policy.accepts_query(req, formats, query)?` or
`policy.accepts_params(req, formats, inputs)?`.
When selecting manually, add `Vary: Accept` to every negotiated response.
The table renderers already do this. See the [policy cases](accept_policy_tests.blood)
and [three language routes](../../examples/languages/README.md#compare-accept-policies).

With one Accept line, both selectors can borrow request bytes even for
weighted lists with quoted parameters. Repeated lines are combined in
order within the same size limit. See [allocation measurements](../../examples/languages/README.md#mixed-accept-costs)
for built-in formats and a table with an application media type.

## Application media types

When a resource offers its own content types, build a single
`controller.Offers<T>` at startup. Use the application type `T` for a
renderer, view identifier or prepared response. Another resource may use
the same name for a different representation. There is no global registry.

```blood
let maps = controller.Offers.new<MapView>()
maps.add("geo", "application/geo+json", .Geo)?
maps.add("tile", "image/png", .Tile)?
```

In a handler, return the response selected by the request.

```blood
maps.respond(req, { choice =>
    match choice.value {
        .Geo => render_map(data).with_content_type(choice.media),
        .Tile => image(data).with_content_type(choice.media),
    }
})
```

The [executable example](media_tests.blood) serves both formats and HTML.
A decoded `_format=tile` selects the PNG handler. Without that parameter,
`Accept: image/*` does the same. Missing preferences select the first
entry. Exact ranges take precedence over family wildcards and `*/*` for
each representation. A zero weight excludes that match. The highest
remaining weight wins. The default policy breaks ties in declaration order.
`application/json` and `application/geo+json` are distinct media types.

`accepts(req)?` returns an index into `entries()`. Pass an already decoded
query to `accepts_query(req, params)?` or reuse [action inputs](#let-the-action-choose-the-response-format)
with `accepts_params(req, inputs)?`. To select by a registered action or
exact name, use [MediaRendering](#name-a-template-for-a-custom-media-type).
For an already combined
field and decoded name use `negotiate(header, requested)?`. The handler
variant `respond` runs only the selected renderer, renders public selection
errors and adds `Vary: Accept` while preserving other cache selectors.
Applications choose the actual status, response body and content type.

Register at most 32 concrete type/subtype pairs. Each part and format
name is a nonempty HTTP token of up to 127 bytes without wildcards.
Names are case-sensitive. Duplicate names, case-insensitive duplicate
media types and parameters in declarations fail with `InvalidMedia`.
Both negotiation APIs cap incoming lists at 8,192 bytes and 64 ranges.
Only the quality parameter changes selection. Supply parameters such as
the charset when rendering the response.
A single exact media type can be matched directly against the incoming
bytes. [The application example](../../examples/languages/README.md#custom-media-selection)
measures this path with a predecoded query. Repeated fields and weighted
ranges still go through the complete list parser.

## Prepare a shared public response

When a GET always returns the same public information, render once at startup and keep a `controller.Document` with the application. Use a separate document per format and locale. Keep session state, tokens and personalized content out of a shared document.

```blood
let page = views.welcome(views.Welcome { name: "reading_room" })?
let welcome = controller.Document.html(move page)
```

Call `welcome.reply(req)` after authorization. If the request's `Accept` header selected this page, return `controller.vary_accept(welcome.reply(req))` to retain both cache keys. Use `Document.text` for a string or `Document.json` for a value with a JSON encoder.

The constructor keeps original bytes and, for inputs of at least 512 bytes, a smaller gzip copy when available. Pass `gzip: false` to keep only the original. This trades startup work and memory for fewer bytes copied and sent on each compressed request. A GET still copies the selected payload into its response.

The [coding preferences](../contentcoding/README.md) select the bytes first. Each variant has its own strong entity tag and requires revalidation with `Cache-Control: no-cache`. A matching `If-None-Match` returns 304. A failed `If-Match` returns 412, a malformed condition returns 400 and an unacceptable coding returns 406. HEAD returns the selected size without copying the payload. Other methods return 405. Use the [file server](../staticfiles/README.md) for byte ranges and files on disk.

## Negotiate and paginate from the same query

For an action that needs only the format, `controller.accepts(req, [.Json])?`
selects the single `_format` field without building a table of pairs. Use
`controller.query_field(req, "after")?` to read a different scalar. Both
validate the entire query. A duplicate selected name is an error, even
when the spelling differs through percent encoding. An unrelated name
may repeat. Malformed escapes in unrelated fields still fail.

For several fields, decode once. The explicit format overrides Accept.
Handle the negotiation error before using a cursor or opening a store.

```blood
let query = controller.query(req)?
let format = query.accepts(req, [.Html, .Json])?
let after = query.optional("after")?
let tags = query.all("tag")
```

Pass the query from this request to `Params.accepts`. Form values do
not participate in URL negotiation. The [parity tests](query_tests.blood)
compare single-field selection and complete parsing with Blood's HTTP
decoder under byte, name and field limits. Empty slots count toward the
separator bound. Decoding skips those slots.

## Read action parameters with an explicit source

Use [action_params](inputs.blood) for an action that accepts more than
one input source. Pass the compiled HTTP router that selected the
request. An alternative router can supply its own decoded, bounded path
fields to `controller.ActionParams.new(req, move path)?`.

```blood
let params = controller.action_params(req, router)?
let id = params.path.require("id")?
let book = params.require("book")?
if book.source != .Body { fail controller.Error.Missing }
let title = book.value.get_view("title") ?? fail controller.Error.Missing
```

The [Phoenix router](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router/route.ex#L192-L202)
and [Plug parsers](https://github.com/elixir-plug/plug/blob/v1.20.4/lib/plug/parsers.ex#L367-L383)
give path captures priority over body fields, then query fields.
`get("book")` chooses one whole top-level member in that order. It returns
an option containing its source and owned JSON value. `require` reports
`Missing` only for absence. Null, false, empty text and empty containers
remain values. A body with `book[title]` wins over the entire query group,
including a query-only `book[owner]`. An ambiguous scalar in the winning
form or query group fails with `Duplicate`.

POST, PUT, PATCH and DELETE accept a buffered URL-encoded form,
multipart message or JSON body. Non-object JSON is available under
[`_json`](https://github.com/elixir-plug/plug/blob/v1.20.4/lib/plug/parsers/json.ex#L85-L102).
JSON object names must be unique throughout. Retrieve uploads through
`params.files` with the original body. File parts never replace text
values. The [request tests](inputs_tests.blood) cover a file and a text
field with the same name.

Byte and field limits apply separately to path captures, query and body.
The group readers enforce a depth limit of 16 and preserve list order.
For a request that only needs a particular source, use `path_params`,
`query`, `form` or `json_body` directly. In particular, read authorization
inputs, [CSRF tokens](#read-a-submitted-token-before-writing) and route identities from the source you trust.
Use `params.query.accepts(req, formats)?` to negotiate independently of
any submitted form fields.

### Read a hidden checkbox fallback

A standard [Phoenix checkbox](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex#L209-L233)
places a hidden `false` before a visible `true`. A browser sends both
controls when checked. Render the pair with
`field.checkbox("true", .Some("false"))?`. After decoding, call
[`collapse_checkbox`](checkbox.blood) once on that exact field before
asking for a scalar, grouping the form or casting a changeset.

```blood
let submitted = controller.form_data(req)?
let insured = submitted.collapse_checkbox("parcel[insured]")?
let parcel = submitted.fields.nested("parcel")
```

| Submitted values in order | Result | Values retained |
| --- | --- | --- |
| No control | `.None` | None |
| `false` | `.Some(false)` | `false` |
| `false`, `true` | `.Some(true)` | `true` |
| Any other sequence | Error | Original values |

Use `collapse_checkbox(key, "yes", "no")` for custom checked and
unchecked values. They must differ. A plain checkbox with no fallback
submits at most one value. Read it with `optional(key)?` and validate
that value separately. A missing control may be disabled or omitted.
For an edit, decide whether absence should leave the old value alone.

The operation mutates the selected source only. `Params` works for a
query or form. `Multipart` and `MultipartIndex` also reject overlapping
file names. On `ActionParams` only the form body participates. A JSON
body returns `Unsupported`. The regular source precedence still applies
when reading the result with `get` or `require`. Read `.form` directly
for body-only decisions.

The decoder rejects array names, simultaneous scalar and nested values,
and the special form keys `_method`, `_format` and `_csrf_token`. The
original byte and field limits apply before the hidden value is removed.
The [native tests](checkbox_tests.blood) exercise a zero-allocation
scan on decoded fields, preserve unrelated duplicates and cover malformed
pairs. The [delivery example](../../tests/testkit/delivery.blood)
recalculates prices after an insurance checkbox changes. Run
`python3 tests/testkit/compare.py --browser` with the same Chromium
setup as the [browser form tests](../routes/FORM_METHODS.md).

### Read a marked selection

Use [a marked list](../views/README.md#save-several-choices-or-clear-them-all)
when independently editing related records. Pass the field name without
the trailing `[]`. The first submitted value must be empty. This marker
distinguishes an explicit clear from a control the form omitted.

| Submitted values for `prefs[events][]` | Result of `fields.selection("prefs[events]")?` |
| --- | --- |
| No entries | `.None`, leave this collection alone |
| One empty string | `.Some(items)` with `items.is_empty()`, clear the collection |
| Empty string, `packed`, `sent` | `.Some(items)` with the two selected values in wire order |
| A value before the marker, another blank, overlapping scalar or subtree | A typed request error |

[Selection](selection.blood) borrows the decoded pairs. Use `len()`,
`is_empty()` and `for_each` before releasing the form. Call `values()` to
copy just the selected values. Repeated nonempty values remain visible.
Check the complete list against the user's permitted choices and your
duplicate policy before saving. The marker has no authority.

```blood
let data = controller.form_data(req, controller.Limits { fields: 24 })?
if data.selection("prefs[events]")? is .Some(items) {
    let values = items.values()
    // Validate values before replacing the saved preferences.
}
```

The marker counts toward the ordinary field and byte limits. `Params`
can also represent an explicitly selected query. `MultipartIndex` and
`Multipart` reject an overlapping file. `ActionParams.selection` reads
only submitted form fields and refuses JSON. None of these methods
mutates the pairs. Read unmarked lists with `Params.all("prefs[events][]")`.

The [tests](selection_tests.blood) include omitted groups, a complete
clear, interleaved names, mismatched shapes and an overlapping upload.
Reading values in place has a zero-allocation budget.

[Saving delivery preferences](../../tests/testkit/preferences.blood)
shows a complete POST. The handler checks the session and anti-forgery
token, accepts a single marked group, checks distinct values against
the enabled choices and replaces only that group. The next GET reads
the encrypted cookie. The [client tests](../../tests/testkit/preferences_tests.blood)
show that a query field cannot clear the other list and a rejected
submission writes no cookie.

This example keeps choices in a browser session and sends no notifications.
The sample key changes on server restart. Concurrent updates from the
same browser can replace each other's cookies. Use a shared store with
a concurrency check for preferences shared across tabs or devices.

### Let the action choose the response format

When a route or form controls the representation, pass the decoded inputs
from this request to [action negotiation](action_formats.blood).

```blood
let params = controller.action_params(req, router)?
params.respond(req, [.Json, .Csv], { format =>
    if format == .Csv { return render_csv(report) }
    render_json(report)
})
```

Like [Phoenix.Controller.accepts](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1516-L1533),
this uses the top-level `_format` from the action. On a POST to
`/reports?_format=json` a form field `_format=csv` selects CSV. A route
capture named `_format` wins over both. Only an absent selector falls
back to `Accept`. Uploaded files never select a format.

Use `params.accepts(req, formats)?` for the format alone. For custom
media types, `maps.accepts_params(req, params)?` returns an index into
`maps.entries()`. Use `maps.respond_params(req, params, render_choice)`
to render or `variants.respond_params(req, params, select)` for a view
with layouts. Existing request-only helpers still consult the query and
`Accept`. They do not decode the body.

A present selector must be an offered, case-sensitive string. Null,
lists, objects and unsupported names yield 406. A duplicate scalar in
the selected form or query group yields 400. Decoding and group limits
still apply. Handle decoding failures at `action_params`. The
[response helpers](action_formats_tests.blood) add `Vary: Accept` on
success and selection errors. That header cannot distinguish request
bodies. Keep body-dependent responses out of shared caches unless the
cache key also accounts for the body.

## Read numbered records

For fields such as `box[0][service]`, `box[0][units]` and
`box[1][service]`, call
`params.records<Shipment>("box", 4, ["service", "units"])?`.
A `Shipment` derives `http.Query`. The controller checks each explicit
position and the column names, then passes the row to that codec.
The example accepts at most four rows. Empty, repeated and missing
fields follow the codec's rules. Missing positions are rejected.

See [the verified link and form example](../routes/RECORDS.md) for
an independent GET and POST handler using the same record.
No routes import is needed to decode a form.

### Let the user correct a row

Use `Params.review_records` to keep the text that was actually
submitted. The [form data adapter in Phoenix HTML](https://github.com/phoenixframework/phoenix_html/blob/v4.4.0/lib/phoenix_html/form_data.ex#L147-L185)
uses submitted values for nested fields before falling back to the
original data. Its [form fields](https://github.com/phoenixframework/phoenix_html/blob/v4.4.0/lib/phoenix_html/form.ex#L107-L136)
associate those values with validation messages. Blood Eagle keeps
decoding independent of the renderer. An application chooses which
values to show, how to word an error and whether to apply the change.

Given an `http.Query` record named `Shipment` with `service: str` and
`units: u64`, this code retains a malformed quantity for correction.

```blood
let drafts = params.review_records<Shipment>("box", 4, ["service", "units"])?
for i in 0..drafts.len() {
    let row = drafts[i]
    let quantity = row.input.require("units")?
    let field = views.Field {
        path: views.Path.root("box")?.at(i).child("units")?,
        value: quantity, label: "Units in parcel ${i + 1}",
    }
    if row.result is .Err(issue) {
        if issue.column != .Some("units") || issue.kind != .BadInput {
            fail controller.Error.BadInput
        }
        field.errors.push("Enter a whole number.")
    }
    page.html(field.input(.Text)?)
}
```

`page` is an HTML buffer. A text input can show the original characters
even if the browser would clear them in a number input. Here
`box[0][units]=2%2B5` keeps `2+5` in the first control and attaches one
message to that field. Other rows retain their own text. A valid
`002` can be shown as entered even if the record contains the number 2.

- A nonempty list of permitted columns is required. The row count,
  field limits, dense positions and shape checks are the same as for
  `records`. An unknown column or malformed group fails before review.
- `RecordDraft.input` contains decoded pairs in submission order. It
  distinguishes a missing field, a blank and a repeated value. It is
  untrusted and can contain private data. Choose safe controls before
  redisplaying values and avoid recording the draft in logs.
- `RecordDraft.result` is either `.Ok(record)` or `.Err(issue)` with
  the first codec error for this position. `RecordIssue.kind` is
  `BadInput`, `Missing` or `Duplicate`. Its optional column is an exact
  allowed name, including any alias. The issue carries no parser
  detail or input value.
- A valid record has passed type checking. Check domain rules, identity,
  ownership and all other rows before applying changes. An index
  identifies a control in this form. It grants no access to stored data.

These positions are consecutive numbers, as produced by
`views.Path.at`. For an [editor with stable row keys](../views/ROW_EDITS.md)
use `read_for` or `read_edit` with the original keys. The hidden
`[_order][]` and `[_edit]` controls sent by those editors are outside
the numbered record format and cause it to reject the submission.

## Select a required group

Use `scrub_params(req, "book")` for one JSON or URL-encoded body member. It
returns a `std.json.Value` for that member. Query, path and unrelated body
fields stay separate. `Params.scrub_group("book")` does the same for
already decoded pairs, including `multipart_index(req)?.fields`. Keep
multipart files on the original index. The helper never reads file bytes.

For example, `book[title]=Rain&book[tags][]=new&book[tags][]=&book[meta][edition]=++`
and `{"book":{"title":"Rain","tags":["new",""],"meta":{"edition":"  "}}}`
both return `{"title":"Rain","tags":["new",null],"meta":{"edition":null}}`.
Read the resulting fields directly or decode the selected shape using
`std.json.decode<BookInput>(group.encode())` when a typed model is useful.
That conversion adds an encoding and decoding pass. Use `json_body<T>`
directly when the model already fits the incoming JSON.

- Like [Phoenix.Controller.scrub_params](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1310-L1360), only empty and ASCII space-only strings become null. Other whitespace, numbers, object order and list positions survive. A missing, null or false required value returns `Error.Missing`. Nested false and null values are valid. The existing single-field `Params.scrub` uses broader whitespace trimming and returns an option.
- Form keys use explicit brackets. `book[7][title]` gives an object with key `"7"`, and a terminal `[]` appends one value. Supply stable row keys for a list of objects. Empty intermediate keys such as `book[][title]`, competing shapes and repeated scalar fields are errors. Duplicate JSON names in the selected group or duplicate copies of the required key are also errors.
- `Limits.bytes` bounds the body. For forms, `fields` counts decoded pairs and `name_bytes` bounds each full name. For JSON, `fields` counts selected leaves including empty containers and `name_bytes` bounds each selected key. `field_bytes` bounds a selected text value. A group can have at most 16 nested containers. Excesses return `Error.TooLarge`. These checks shape the input. The application must still check permissions, allowed fields, types and domain rules.

The [controller tests](scrub_tests.blood) exercise both media types and
verify that query values cannot fill in missing body values.

A form object with up to eight input pairs scans its existing names for
a match. Wider objects build a hash index. Each group keeps its first pair
inline and allocates a list only when another pair shares the same prefix.
In a 21-sample comparison on Blood 0.0.25, parsing and scrubbing the
[book form](../../bench/layers/controller.blood) with a title, ID, two tags
and a nested edition went from 26 allocations and 3,744 bytes to 12 and
1,944 bytes. Rerun `blood bench bench/layers -k controller_form --json`.

## Choosing a file lifetime

Set `Limits.bytes` at or below the HTTP route's `max_body`. The additional `file_bytes` and `field_bytes` limits apply per multipart file and text field. A zero individual limit admits only empty values. Counts and total bytes remain independent.

- For request-local processing call `controller.multipart_index(req, limits)?`. It validates the complete message. Read each file with `part.bytes(req.body_bytes())?`. Use the same unchanged request throughout. The index checks bounds and total length but cannot identify the source of another same-length body.
- Use `controller.multipart(req, limits)?` to keep owned bytes beyond the dispatch. Both APIs preserve file order and use the same parser.
- For a transport that supplies a body incrementally, use [MultipartDecoder](decoder.blood). It returns borrowed file chunks and complete UTF-8 fields.
- The optional [uploads package](../uploads/) stages files in a private directory and transfers cleanup responsibility explicitly. It does synchronous filesystem work on a worker.

Run `blood bench bench/layers -k multipart --json` to compare file copying and indexing after the route has buffered the input.

### Read one file control

A [browser file picker](../views/README.md#choose-multiple-files) may
submit a single name such as `parcel[label]` or a list name such as
`parcel[proofs][]`. Use the name **without** the final brackets in the
selector. Select explicitly after normal form authorization.

```blood
let parts = controller.multipart_index(req, controller.Limits {
    bytes: 65536, files: 4, file_bytes: 16384,
})?
let label = parts.file("parcel[label]")?
let proofs = parts.file_list("parcel[proofs]")?
if !proofs.present() { fail controller.Error.Missing }
let total = 0u64
proofs.for_each({ proof =>
    let data = proof.bytes(req.body_bytes())?
    total += data.len()
})?
```

[FileList](file_list.blood) borrows the validated files. `len()` counts
named files, preserving submitted order even when other controls occur
between them. `get(0)` borrows the first file if present. A failed
`for_each` callback stops the visit. The caller controls persistence
and cleanup. The filename and declared media type are client metadata.
Choose a storage key independently and validate the bytes for your use.

| Browser entry | Single `file(key)` | Multiple `file_list(key)` |
| --- | --- | --- |
| Absent, such as a disabled field | None | Absent, length 0 |
| One empty filename with no bytes | None | Present, length 0 |
| One named file, even with no bytes | Some | Present, length 1 |
| Several named files | Duplicate | Present, in wire order |

An [empty file chooser](https://html.spec.whatwg.org/multipage/form-control-infrastructure.html#constructing-the-entry-list)
can contribute a part with an empty filename. It still counts against
`Limits.files`. A placeholder mixed with another file, multiple placeholders
or an unnamed part with data fail. No field is removed from the message.

Each selector checks the whole control before returning any selection.
Text at the same path, a competing scalar or list shape, and an ancestor
submitted as a scalar or list fail. Siblings remain independent. The
selector supports a nonempty root followed by named or indexed brackets
up to 16 levels, including a final list. Validate other controls and
unknown names separately.

`MultipartIndex` and `ActionParams` return parts that borrow their bytes
from the unchanged request. `ActionParams` selects only from the form
body, ignores path and query values, and rejects a JSON body. For
`Multipart`, selected files borrow the decoder's owned `Upload` values.
Direct access to `files` keeps [duplicate and empty parts](file_list_tests.blood)
available, including same-named text and file controls.

### Reading multipart incrementally

Create a decoder with the complete Content-Type and an explicit `Limits`. Keep the input chunks small and set `field_bytes` separately. The default field can be as large as the whole form. The window retains at most one caller chunk plus an incomplete header, field or boundary, and reuses that allocation. The caller decides how much downstream storage can wait.

1. Call `decoder.feed(bytes)?` once per decoded body chunk. Drain `decoder.next()?` to `.More` before feeding again.
2. A `.File` carries the field name, client filename and declared media type. For every `.Data` consume `decoder.data()` before the next operation. `.FileEnd` closes even an empty file. Each `.Field` carries a name and a complete text value.
3. Once the transport has validated the end of the body, call `decoder.feed(b"", true)?` and drain through `.Done`. The last nonempty slice may instead carry the flag.
4. Discard any partial results on error or disconnect. A file can finish before a later field fails, and even bytes after the last boundary count toward the aggregate size cap.

[Fragmentation tests](decoder_tests.blood) compare the streams to buffered forms with the same disposition parser and limits. [The filesystem adapter](../uploads/writer.blood) is one consumer of this public API.

## Return a public error

`controller.problem(.Html, 404)` returns a complete
[illustrated page](../views/README.md#the-blood-eagle-artwork) with HTTP
status 404. Codes from 400 through 599 keep their status. Other values
produce a 500. Only the public status reaches the template. Use `.Text`
or `.Json` for the corresponding status message.

For a mounted application, use `views.error_page(404, "/library")`
and pass the resulting markup to `http.Response.html(404, move page)`.
The [endpoint error renderer](../endpoint/errorview/) can also select
the representation per request while preserving the response headers.
Handlers remain responsible for protocol-specific headers such as
`WWW-Authenticate` on a 401.

## Render a typed action fallback

Use `pages.run_action` when a controller must select a representation before
running a domain operation. Both [Rendering](rendering.blood) and
[MediaRendering](media_rendering.blood) accept the same callbacks.

```blood
let result = pages.run_action(req, .Query("Books.show", params),
    { => try books.find(id) },
    { chosen, book => display(chosen, book) },
    { chosen, err => missing_or_denied(chosen, err) },
)
let controller.ActionReply { origin, response } = move result
```

Supply application functions for the lookup and the two renderers.
The lookup returns a `Result`. A typed fallible function can use
`try books.find(id)` as above. It needs no HTTP or template arguments.
The selected template, layout choices and media belong to the same lookup
whether the operation succeeds or fails. Capture any earlier request
state explicitly in the renderer closures.

1. The [action runner](outcomes.blood) resolves the view once. On a
   negotiation or registration error it returns the same public error
   as `respond`. All three callbacks are skipped. For mutations, do
   authorization and forgery checks before calling the runner.
2. The operation runs once. A successful result goes to the second
   callback. A typed error goes to the third. Each callback borrows
   its input and returns a complete response. Keep private error data
   out of the body and headers.
3. Negotiated results include `Vary: Accept`, including selection failures
   and fallback responses. An exact `.Named` target skips negotiation and
   keeps the renderer's headers.

`origin` distinguishes `.Success`, `.Fallback` and
`.SelectionError(RenderingError)`. A success callback may return a 404
and a fallback may redirect. The [edition app](../../examples/languages/edition.blood)
uses this information to set the [endpoint's failure field](../endpoint/README.md#routing-errors-and-final-responses)
before returning the response. There is no endpoint dependency here.

This follows [Phoenix.Controller.action_fallback](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L260-L317).
Only an explicit error result invokes the fallback. The runner cannot
undo a write after rendering fails or restore state captured by a
callback. Keep transactions in the operation. Use `controller.action`
for an existing `Result<http.Response, E>` when the operation already
chose its response.

[Tests](outcomes_tests.blood) check that a refused format prevents the
operation, that each result chooses one renderer and that an exact template
with small values and empty replies needs no heap allocations.

## Select a view and two optional layouts

[The renderer](render.blood) accepts application-defined view and layout identifiers. Use the action's data as the third type parameter. View and wrapper callbacks can report typed failures to the caller. Only sealed `html.Html` crosses a layout boundary.

```blood
let plan = controller.Template<Card, Frame> {
    view: .Highlight, layout: .Some(.Group), root: .Some(.Document),
}
let markup = controller.render<Card, Frame, str>(plan, "A < B", card, frame)?
http.Response.html(200, move markup)
```

Here `card` renders the selected card with the supplied title. The `frame` callback first wraps that result in the group and then wraps the group in the document. Either wrapper can be omitted independently. Return the unwrapped markup for a fragment.

Use `controller.respond` when one action offers several formats. It selects the format before calling the renderer and adds `Vary: Accept` to success and error responses without deleting existing variance. JSON can use its own typed projection and skip layout work entirely. [The runnable example](render_tests.blood) exercises the query override, header negotiation, escaping, two layouts and a JSON representation.

### Choose a template from the action

A route can determine **which** templates are available. The request
can then choose **which format** to use. Build a [Rendering table](rendering.blood)
at startup if several actions share a controller. Keep a single
[Variants table](#set-defaults-per-representation) for one action.

```blood
let show = controller.Variants.new<Card, Frame>()
show.put(.Html, controller.Template { view: .Highlight, layout: .Some(.Group), root: .Some(.Document) })
show.put(.Json, controller.Template { view: .Default })
let pages = controller.Rendering.new<Card, Frame>()
pages.add("Library.Cards.show", move show)?
```

During dispatch, pass the trusted handler name from the selected
declaration. Here `title` is the action data, and `card` and `frame`
are the HTML callbacks from the [rendering example](render_tests.blood).

```blood
pages.respond(req, .Action(route.handler), { selected =>
    if selected.format == .Json { return http.Response.json(200, title) }
    let body = controller.render<Card, Frame, str>(selected.plan, title, card, frame)
        ?? return controller.problem(.Html, 500)
    http.Response.html(200, move body)
})
```

| Application target | How the table chooses a template |
| --- | --- |
| `.Action("Library.Cards.show")` | Check the query's `_format`, then Accept, then the first offered format. |
| `.Query(action, params)` | Reuse the [decoded query](#negotiate-and-paginate-from-the-same-query) with its original limits. |
| `.Merged(action, inputs)` | Use the [action parameters](#let-the-action-choose-the-response-format) before Accept. |
| `.Named("Library.Cards.show.json")` | Use that exact registered template, ignoring both format selectors. |

This follows Phoenix's [current action](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L860-L890)
and [explicit template](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L939-L953)
rendering paths. The [template name](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L342-L349)
is available to the callback as `selected.name`. It includes the format
suffix. `selected.action` excludes that suffix. Both names and the typed
plan borrow from the table. Use `selected.name.to_owned()` if you keep a
copy, or `selected.plan.with_rules(...)` for per-request changes.

Choose targets in application code. Never use a raw request field as an
action or exact name. A format parameter can select only a format
registered for the chosen action. Actions use dot-separated groups of
ASCII letters, digits, underscores and hyphens. Exact names append
`.html`, `.json`, `.txt`, `.xml`, `.csv` or `.bin`, matching case exactly.
These keys require no file reads. For custom media types use [MediaRendering](#name-a-template-for-a-custom-media-type).

`add` rejects invalid names, duplicate actions and empty format tables.
Use `pages.named(name)` or `pages.lookup(action, format)` at startup to check
a required template. Use `pages.resolve(req, target)?` for typed errors and
your own response handling. A missing declaration is a configuration
error (500). Client errors keep their status, such as 406 for an unavailable
format. `respond` calls the renderer only on success, preserves its status,
content type and headers, and supplies public errors otherwise. Negotiated
replies vary on Accept. Exact names leave Vary unchanged.

See the [controller tests](rendering_tests.blood) and the
[language preview](../../examples/languages/README.md#preview-inherited-layouts)
for a fixed JSON feed and three negotiated pages sharing two layouts.

### Name a template for a custom media type

[Phoenix 1.8.19 supports format extensions such as `json-api`](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1482-L1515).
For example, a client can request a versioned shelf record by media
type or by `?_format=shelf-json`. Use [MediaRendering](media_rendering.blood)
when those choices also need named templates. For a single negotiated
resource without template names, [Offers](#application-media-types)
suffices.

```blood
let formats = controller.Offers.new<EditionView>()
formats.add("json", "application/json", .Message)?
formats.add("shelf-json", "application/vnd.eagle.shelf+json", .Export)?
let pages = controller.MediaRendering.new<EditionView>()
pages.add("Shelf.show", move formats)?
```

The action owns these names and types. Another action can use a different
set. Use any application type for the plan. The [edition example](../../examples/languages/edition.blood)
also registers a browser variant carrying a typed view and two layouts.

```blood
let params = controller.query(req, controller.Limits { bytes: 1024, fields: 4 })?
pages.respond(req, .Query("Shelf.show", params), { selected =>
    render_edition(selected, catalog, language, params, false) catch {
        err => http.Response.empty(err.status()),
    }
})
```

Use the same [targets as Rendering](#choose-a-template-from-the-action).
An action can use the request query, a decoded query, or explicitly
merged action inputs. Exact names such as `.Named("Shelf.show.shelf-json")`
skip all format selectors. Choose the action or exact name in application
code. Never splice a client preference into a template name.

- Each action accepts up to 32 entries, in [Offers order](#application-media-types).
  The last dot separates action and extension. A dot in an offer's
  format name fails registration with `InvalidName` and leaves the table
  unchanged. Dots in the media type are fine.
- `lookup("Shelf.show", "shelf-json")` and `named("Shelf.show.shelf-json")`
  return the same borrowed selection. Check required templates at startup.
  `resolve(req, target)?` exposes typed [selection errors](rendering.blood).
- `selected.name` is the full registered name. `action`, `format`,
  `media` and `plan` borrow the action, extension, concrete media type
  and application value. The renderer chooses the response status, body
  and headers. Set `.with_content_type(selected.media.to_owned())` when the encoder's
  default type differs, such as a vendor JSON response.
- `respond` calls the renderer once on success and uses public errors
  otherwise. Only negotiated responses add `Accept` to `Vary`. A plain
  JSON request does not match a vendor type ending in `+json`.

Run the [controller tests](media_rendering_tests.blood) or
[serve the three representations](../../examples/languages/README.md#export-a-versioned-edition)
from a four-worker listener.

### Inherit a layout across controllers and actions

A site can set the HTML document once. A pipeline can add an article
around its content. The print action can then suppress the article while
keeping the document. Use [`ViewRule`](layouts.blood) when these decisions
come from different places.

```blood
let pages = controller.Variants.new<Part, Frame>()
pages.put(.Html, controller.Template { view: .Full })
pages.put(.Json, controller.Template { view: .Data })
let site = pages.with_rules([
    controller.ViewRule { format: .Html, root: .Use(.Document) },
])
```

`Variants.with_rules` builds an independent table for a site or controller.
It preserves the offered formats and their order. Rules for unavailable
formats have no effect. Build this table at startup. Use the existing
`put` to replace a complete entry or `put_new` to install a missing one.

At request time, select the representation first. Pass only the chosen
template to `Template.with_rules`. Here the action takes priority over the
middleware, which takes priority over the site.

```blood
let format = params.accepts(req, site.formats())?
let base = site.lookup(format) ?? fail controller.Error.NotAcceptable
let print = controller.ViewRule<Part, Frame> { format: .Html, layout: .Disable }
let section = controller.ViewRule<Part, Frame> { format: .Html, layout: .Use(.Article) }
let plan = base.with_rules(format, [print, section])
```

For each field, the first explicit decision for the selected format wins.
Omit `view` to inherit it, or provide `.Some(.Count)` to change the page.
Set either `layout` or `root` to `.Use(value)`, `.Disable` or the default
`.Inherit`. An explicit disable blocks lower-priority defaults. A field
left open by every rule comes from the selected template. With the plans
above, HTML keeps its `.Full` view and `.Document` root. JSON keeps its
`.Data` view with no wrappers. Both the table and each rule remain reusable.
[The selection tests](layouts_tests.blood) enforce a zero-allocation budget
for small enum identifiers. Owned identifiers such as strings may allocate
when cloned. Deriving a full table allocates storage for the entries.

The [language preview](../../examples/languages/preview.blood) passes the
middleware choice in [typed assigns](../endpoint/assigns.blood). Run
[`languages preview`](../../examples/languages/README.md#preview-inherited-layouts)
to try all three page shapes. Apply the same rules in a `Variants.respond`
or `respond_params` callback when using those selection helpers.

This models the separate [view defaults](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L546-L580)
and [layout choices](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L638-L795)
in Phoenix 1.8.19. Its [render step](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L973-L1035)
merges the action's assigns and wraps the inner content in a root.
Here, application code supplies the priority order and typed data directly.
No request string names a renderer.

### Replacing a query

Omit the final argument of `current_path` or `current_url` to keep the wire query. Pass `.Some(Params {})` to clear it. Pass `.Some(Params { pairs: [("q", "A & B"), ("tag", "first"), ("tag", "next")] })` to replace it, retaining repeated keys in order. The result encodes decoded values once. The origin still comes from application configuration. The local path check also rejects a slash followed by a percent-encoded tab, following the [Phoenix local URL rule](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/url.ex).

For a matched route behind a proxy directory, [`routes.Links.current`](../routes/README.md#publish-the-current-request) verifies the request in its route table before adding the configured prefix. Use `.Clear` to replace the query with typed fields or nested filters.

## Include a link in a redirect

[Phoenix.Controller.redirect/2](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L473-L514)
includes a link for clients that display the response. `redirect` and
`redirect_external` keep sending an empty body. Choose a
[RedirectPage](redirect_page.blood) to supply text and a language for
the optional HTML response.

```blood
let page = controller.RedirectPage {
    title: "Changes saved", label: "Read the updated book",
}
page.local(req, "/books/42?source=edit&tab=notes", 303)?
```

The Location header uses the validated destination. The link uses the
same destination with HTML attribute escaping, so the query separator
appears as `&amp;` in source. The title, label and language are plain
text. The page needs no script. The defaults are *Redirecting*,
*Continue* and English.

Use `page.external(req, target, ["https://library.example"])?` on a GET
when publishing an external URL. It applies the same HTTP(S) origin
allowlist and URL normalization as `redirect_external`. Choose origins
in application configuration. Only put public values in redirect
targets, since they can appear in browser history and logs.

A link performs a GET. For a GET or HEAD, both page methods accept the
same five redirect statuses as the header helpers and default to 302.
For a write, request [303 See Other](https://www.rfc-editor.org/rfc/rfc9110#section-15.4.4)
to direct the client to a separate representation. Other statuses on
a write return `.InvalidStatus`. Use the ordinary empty response if a
307 or 308 must preserve the request method and body.

See the [multilingual handoff](../../examples/languages/README.md#follow-a-localized-redirect)
for a negotiated HTML or API redirect using a verified local path.

## Redirect HTTP and set Strict Transport Security

Create [an HTTPS policy](https.blood) at startup with a canonical public origin. Use the listener's actual scheme, or a value the gateway supplies over a trusted boundary. An incoming Host or forwarded header cannot choose the destination or bypass the redirect.

```blood
let policy = controller.Https.new("https://store.example", .Some(controller.StrictTransport {
    max_age_seconds: 3600,
}))?
policy.enforce(scheme, req, { => serve(req) })
```

Place the policy before session, form and application handling. Plain GET and HEAD requests get a permanent 301. Other methods get a temporary 307 that preserves the method and body. A request with an invalid local target gets 400. The redirect preserves the path and raw query. A redirect cannot protect information already sent over plaintext.

On TLS, `secure` adds the configured Strict-Transport-Security header to a response unless the application supplied one. Without a policy it adds nothing. Use an age of zero on TLS to clear a previously set policy. Browsers may retain a setting after the process shuts down. Preload requires subdomains and at least one year. Sending the preload directive does not register the host.

[The listener example](../../examples/transports/) applies the policy to matched routes and to application-level 404 and 405 responses. Early transport failures and refusals bypass the controller.

## Set defaults per representation

[Variants](variants.blood) stores a view, layout and root for each application format. Register the preferred format first. `put` changes an existing plan in place. `put_new` installs a default only if the action has no plan for that format. An absent layout in the chosen template explicitly omits that wrapper.

```blood
let variants = controller.Variants.new<Books, Layout>()
variants.put(.Html, controller.Template { view: .Show, layout: .Some(.Site), root: .Some(.Root) })
variants.put(.Json, controller.Template { view: .JsonData })
```

Construct the table once. Pass the request and a callback to `variants.respond` to negotiate, select the matching view and vary the response on Accept. Use `lookup` for an owned copy that one request can change. See the [two-representation example](variants_tests.blood). For a generic error page, `status_message_from_template("404.html")` returns Blood's public reason phrase, with a 500 label for an unknown code.

For independent choices of view, layout and root, use
[view rules](#inherit-a-layout-across-controllers-and-actions).

### Porting a Phoenix 1.8 controller

| Phoenix 1.8.19 behavior | Blood Eagle application choice |
| --- | --- |
| [Format negotiation](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1515-L1617) reads a merged `_format` parameter and may prefer HTML on a mixed wildcard header. | Choose [merged inputs](#let-the-action-choose-the-response-format) or the ordinary query selector. Opt in to [`.PreferHtml`](#select-an-accept-policy) per action. For `Accept: text/html;q=0, */*`, an HTML and JSON table always selects JSON. |
| [Assigns](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1887-L1910) can be merged from a function of previous values. | Store an application type in [the endpoint context](../endpoint/assigns.blood). Later middleware and the action can read and update that value before rendering. |
| [Error rendering](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/endpoint/render_errors.ex#L110-L190) uses its own layouts and can reuse a format already stored on the connection. | Return a typed fallback for an action-specific error page. The optional [endpoint error renderer](../endpoint/errorview/) negotiates empty errors separately, retaining the original status and sending only public fields to the view. |
| [Redirects](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L474-L518) include an escaped HTML link. | `redirect` and `redirect_external` send an empty body and a Location header. Use [RedirectPage](#include-a-link-in-a-redirect) for a clickable destination. Allowlist external origins explicitly. |

## Check browser writes and private script reads

[Phoenix.Controller.protect_from_forgery](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1361-L1373)
delegates to [Plug.CSRFProtection](https://github.com/elixir-plug/plug/blob/v1.20.4/lib/plug/csrf_protection.ex#L5-L19).
That plug checks writes and also limits who can read a private JavaScript
response. Blood Eagle exposes the [two checks](browser.blood) independently.

### Read a submitted token before writing

Pass only a body field to the [session guard](../session/README.md).
Use the original request before any method override.

```blood
let fields = controller.form_data(req, limits)?
state.protect(config, req, fields.csrf_field()?)?
let selected = fields.form_method()?
```

The [quote worker](../../tests/testkit/quote_forms.blood) reuses one
bounded form for both steps. For a decoded `ActionParams`, call
`inputs.csrf_field()?` instead. Both readers select a single text
`_csrf_token` from URL-encoded or multipart fields. The action reader
also accepts a top-level JSON string field. A path capture or query
parameter cannot provide or replace the submitted token.

A missing field yields `.None` so the session guard can use an
`X-CSRF-Token` header. An empty field stays empty. Reject duplicates,
file parts under that name, compound keys such as `_csrf_token[]` and
non-string JSON fields. Treat these errors as bad input. Do not turn
a malformed field into an absent one. Extraction alone does not verify
a token, check account access or authorize a method.

### Accept JSON overrides on a selected POST

The [Phoenix 1.8.19 endpoint template](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/endpoint.ex.eex#L43-L54)
parses URL-encoded, multipart and JSON bodies before
[Plug.MethodOverride](https://github.com/elixir-plug/plug/blob/v1.20.4/lib/plug/method_override.ex#L25-L38)
reads the submitted method. A page with a regular HTML form can send a
JSON update to the same POST address. Enable this on each route where
the action understands both representations. Existing `form_data` and
`form_method` calls continue to reject JSON with 415.

```blood
let _ = controller.single_header(req, "X-CSRF-Token", 128)?
let data = controller.body_params(req, controller.Limits { bytes: 4096 })?
state.protect(config, req, data.csrf_field()?)?
let selected = data.body_method(req.method())?
```

Pass `selected` through the worker's [configured POST policy](../routes/FORM_METHODS.md#dispatch-before-the-action-pipeline).
The example checks one optional token header before asking the session
to verify that token or a submitted field against the original method.
A same-origin script can get the value from a [private page](../views/README.md#let-a-same-origin-script-submit-an-edit).
Keep the target, allowed methods and account access under application control.

- `body_params` fills an [ActionParams](#read-action-parameters-with-an-explicit-source)
  with an empty query and path. GET, HEAD and other reads skip body
  parsing. A nonempty POST, PUT, PATCH or DELETE must have one bounded
  Content-Type. A form uses the same field and file rules as `form_data`.
  JSON and application subtypes with a `+json` suffix use the action
  reader's size, depth and duplicate-key checks. An empty body supplies
  no fields. Check that required data is present in the action.
- `body_method` also works on existing action parameters. It checks only
  the submitted form or the top level of a JSON object. A missing
  `_method` or a JSON value without an object leaves POST unchanged.
  POST, PATCH, PUT and DELETE strings are case-insensitive. Native verbs
  stay unchanged. No query, capture or override header can choose a method.
- Blood Eagle rejects malformed selectors, including compound names,
  repeated values, file parts and non-string JSON properties, with 400.
  Plug ignores an unsupported selector. Keep this difference in mind
  when porting an application that accepts arbitrary JSON.

### Measure the body reader

Run `python3 tests/testkit/allocations.py HEAD --bodies` from the checkout.
The [external Git consumer](../../tests/testkit/bench/bodies.blood)
prepares a buffered POST containing a quantity, a token and a PATCH
selector. The query has a conflicting DELETE selector. The first five
cases include decoding, extracting the token and selecting the verb.
The last two start with the decoded body and select the verb only.

| Reader | Heap allocations | Bytes |
| --- | ---: | ---: |
| Form data | 4 | 432 |
| Body only, URL-encoded | 4 | 432 |
| Body only, JSON | 9 | 1,056 |
| Action parameters, URL-encoded | 5 | 632 |
| Action parameters, JSON | 10 | 1,256 |
| Verb only, URL-encoded | 0 | 0 |
| Verb only, JSON | 0 | 0 |

These are warm counts per call from five samples on x86-64 Linux with
Blood 0.0.25. The merged reader also decodes the query. The body-only
reader checks for a second Content-Type. Neither measurement includes
session verification, request framing, routing or rendering.

The readers now check media types directly in the request bytes.
The same URL-encoded fixture previously used 6 allocations and 560
bytes for form data, 7 allocations and 624 bytes for the body alone and
8 allocations and 824 bytes for the merged action. This saves
three allocations and 192 bytes on the last two paths. The JSON and
verb-only counts were unchanged. Multipart still needs its boundary
parameter, so these measurements do not describe uploads.

### Protect a private JavaScript response

Keep ordinary script assets and [public JSONP](#support-an-existing-script-callback)
outside this policy. A private route that returns JavaScript for a browser
client can install `PrivateScripts` at startup with its configured public
origin. Never derive this value from Host or forwarded request headers.

```blood
let scripts = controller.PrivateScripts.new("https://shop.example")?
```

After the action and response middleware choose the final content type,
apply the policy before committing browser state or serializing the body.

```blood
let guarded = scripts.apply(req, move reply)
```

For GET and HEAD replies with a [JavaScript MIME type](https://mimesniff.spec.whatwg.org/#javascript-mime-type),
including a charset or historical alias, the guard accepts either of
these browser read patterns.

- A same-origin fetch or XMLHttpRequest sends `Sec-Fetch-Site: same-origin`
  and `Sec-Fetch-Dest: empty`. Chromium supplies these fields automatically
  on a secure origin or loopback.
- A legacy client without either Fetch Metadata field supplies
  `X-Requested-With: XMLHttpRequest`.

A supplied Origin must match exactly. An inconsistent marker, partial
metadata, oversized value or repeated selector refuses the read. Refusal
replaces the entire response with an empty 403. Both paths force
`Cache-Control: private, no-store`, `Cross-Origin-Resource-Policy: same-origin`
and `X-Content-Type-Options: nosniff`. Other methods and media types pass
through unchanged. Serve public scripts directly in their own pipeline.
Applications that use only HTML forms can omit this policy.

**Trust boundary.** Non-browser clients can choose their request headers.
These checks describe how a browser is reading a response. Authenticate
the session and authorize the resource separately. Avoid cross-origin
grants on private routes, especially permission to send the legacy marker.
Use the normal token check for writes. See the [native cases](browser_tests.blood)
and [two-worker browser example](../testkit/endpoint/README.md#read-a-private-estimate).

## Let a separate browser origin read an API

[Cross-Origin Resource Sharing (CORS)](cors.blood) checks browser access to a response. Protect requests with authentication, authorization and forgery checks independently. The controller validates the configuration, checks each actual method and delegates origin matching and header generation to [Blood HTTP](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/middleware.blood).

```blood
let cors = controller.Cors.new(http.CorsConfig {
    allow_origins: ["https://reader.example"],
    allow_methods: "GET, HEAD, PATCH",
    allow_headers: "Content-Type, If-Match",
    allow_credentials: true, max_age_secs: .Some(60),
}, "ETag, X-Request-ID")?
cors.run(req, { => serve(req) })
```

Keep a single owner for CORS response headers. Declare an OPTIONS route on the same paths and run the policy before the action. Only OPTIONS with both Origin and Access-Control-Request-Method bypasses the action. The browser checks the advertised methods and request headers. A disallowed origin receives no access grant. An actual request still reaches the action, including on a disallowed origin. `preflight` and `apply` split these behaviors for a middleware pipeline. An empty allowlist denies sharing. Use a single wildcard only for a public API without credentials.

## Support an existing script callback

[Public JSONP](jsonp.blood) is opt-in for legacy GET clients. Use it only for data anyone can read. Script inclusion exposes the result to other sites. Never pass session, private or user-specific data. Call `public_jsonp(req, value)` with typed data on a public read endpoint. A missing or empty `callback` returns ordinary JSON. A single ASCII identifier up to 128 bytes requests a script. Its first character must be a letter or underscore. The third argument changes the query key. Duplicate or malformed input gets 400. Non-read methods get 405. This uses the [Phoenix callback convention](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex) with stricter naming and an explicit typed response boundary.

## Send a download

`download(name, move bytes)` returns a buffered attachment. Its optional media type defaults to `application/octet-stream`. Pass `.Inline` as the fourth argument only for content that is safe to display under the application's origin. `disposition(name, kind)` builds the same header for a custom response.

For a stored file, authorize the request first and select a trusted root and logical filename in application code. Run the lookup on a worker.

```blood
let reply = controller.download_file(req, "/srv/reports", "quarter/042", controller.Download {
    filename: .Some("Q1 totals.csv"), max_bytes: 1048576,
})?
```

The relative name is literal. It cannot contain dot-prefixed components, empty segments or backslashes. A percent sign stays a percent sign. Do not pass the raw request target. The root and its directories must be protected against untrusted replacements during lookup. [Blood's file service](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/static.blood) forbids symlinks by default. There is no index lookup or directory redirect.

The browser receives the display filename, which defaults to the final segment. Set `Download.media` or let the extension of that display name select the type. The response defaults to attachment with `nosniff` and private revalidation. Conditional GET, HEAD and a single satisfiable byte range use Blood's validators. The selection limit defaults to 16 MiB, including for HEAD. An oversized selection returns 413. Account for headers in the worker response ceiling. Invalid presentation options or logical names fail before opening a file. A missing file yields an ordinary HTTP response.

To serve one record inside a larger file, choose its offset and byte count after authorization. This also works for a file larger than the buffer limit.

```blood
let part = controller.FileSection { offset: 2048, length: .Some(512) }
let reply = part.download(req.method(), "/srv/reports", "quarter/042", controller.Download {
    filename: .Some("receipt.txt"), max_bytes: 512,
})?
```

The [section](section.blood) is a separate 200 response. The caller passes only the method, so a client range or whole-file validator cannot select different bytes. The response sets `Cache-Control: private, no-store` and `Accept-Ranges: none` and omits whole-file metadata. HEAD reports the same length without reading bytes. Omit `length` for the remainder. An empty section at or before the end is valid. An offset or interval beyond the file returns 404. A section exceeding the application limit returns 413. A read failure or premature end of file returns 500 without a partial body.

The [streaming example](../../examples/streaming/) exercises these semantics against a real listener.

### Resume a generated download

Use [BinaryDownload](binary_download.blood) for a bounded report or
other immutable bytes that several requests can share. Prepare it once
per revision. Like [Phoenix.Controller.send_download](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1181-L1268)
with a binary, this form requires a display filename and can infer a media
type from its extension. The existing `download` helper keeps its defaults.

```blood
let report = controller.BinaryDownload.new(move bytes, controller.Download {
    filename: .Some("labels-fr.txt"),
    media: .Some("text/plain; charset=utf-8"),
    max_bytes: 65536,
})?
// After choosing and authorizing this revision for the current user
let response = report.reply(req)
```

The constructor validates the name, media and total byte length before
retaining the data. `max_bytes` defaults to 16 MiB. Bound the producer
too, since the caller has already built the bytes. `report.len()` returns
their length. `report.etag()` borrows the quoted strong tag derived from
the bytes, disposition, filename and media. Each distinct representation
needs its own prepared value.

The [label sheets](../../examples/languages/labels.blood) demonstrate
the following behavior on four workers.

- A GET receives 200 with `Accept-Ranges: bytes`. HEAD reports the same
  length and ignores Range. Other methods receive 405.
- The bytes are served as prepared. Clients refusing the identity coding
  receive 406. Responses vary on `Accept-Encoding`. Avoid wrapping this
  response in any layer that changes its bytes.
- [Tag preconditions](#conditional-requests) run before any range check.
  Matching `If-None-Match` gives 304 and failed `If-Match` gives 412.
  No file time is inferred and no date validators are supplied.
- A single satisfiable byte range selects a 206 response. A valid range
  outside the data returns 416 with the total length. As in
  [Blood's range parser](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/server/static.blood#L438-L521),
  malformed and multiple ranges are ignored. Repeated Range field lines
  or a value over 4,096 bytes also fall back to the full representation.
- To resume safely, send the original strong tag as
  [If-Range](https://www.rfc-editor.org/rfc/rfc9110#section-13.1.5).
  A mismatch, date, weak tag or duplicate condition calls for the complete
  file with 200. Discard the partial file in that case. A range can end
  in the middle of a character. Reassemble bytes before decoding.

`private, no-cache, no-transform` allows private caches to keep a copy
and requires revalidation. Select the authorized representation before
calling `reply`, even for HEAD or a conditional request. An entity tag
is public information and grants no access. Use attachment disposition
for untrusted content. The worker must have capacity for a full reply.
Each GET owns its selected bytes. HEAD and 304 avoid copying the payload.

## Read one header or a list

Use `controller.single_header(req, "Idempotency-Key", 130)?` for a field
that must occur at most once. An absent field returns `.None`. An empty
field returns `.Some("")`. Field names compare without regard to ASCII
case, whitespace around a value is removed, and the byte bound applies
before UTF-8 conversion. Multiple lines raise `.Duplicate`, an oversized
value raises `.TooLarge` and an invalid name or malformed text raises
`.BadInput`.

Use `controller.list_header(req, "Accept-Language")?` for fields whose
grammar allows comma-separated lists. It joins repeated fields in arrival
order and strips outer spaces and tabs. Empty items, quotes and commas
inside each field are preserved. The 8192-byte default limit includes the
inserted commas. [RFC 9110 §5.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.2)
defines when such a combination is valid. Callers still parse the list
according to the field's grammar. The format chooser now reads every
`Accept` line unless the application selects an explicit `_format`.

The [media range scanner](accept.blood) keeps the most specific weight for
each of the six built-in formats. It examines up to 64 ranges within the
8192-byte header limit. Commas and semicolons inside quoted parameters
stay inside that value. An unfinished quote or escape is a bad request.
A malformed or repeated quality value assigns weight zero to its range.
At equal specificity the first range for a format wins. The selected
[policy](#select-an-accept-policy) determines which offer wins a tie.
Other media parameters do not select versions or charsets.

On Blood 0.0.25 the [negotiation benchmark](../../bench/layers/controller.blood)
for a supplied header with three ranges used zero heap allocations. The
previous split-and-lowercase implementation used five allocations and
576 bytes. Selecting from a prebuilt `Offers<u64>` containing PNG,
GeoJSON and HTML also allocated zero bytes in five warmed samples.
[Both allocation checks](../../bench/allocations.py) cover selection from
a string. Constructing the offer list, reading HTTP fields and decoding
query parameters have separate costs.

A single field may still contain commas. Check the field's syntax in
your application. For fields that can appear multiple times, such as
`If-Match`, use the corresponding list parser.

## Conditional requests

After authorization and a successful lookup, pass the current quoted
entity tag to `preconditions`. Put the version check in the write as well
so a competing update between lookup and commit cannot overwrite a newer
row. A cache hit can skip rendering and body serialization.

```blood
let updating = req.method() == .Put || req.method() == .Patch || req.method() == .Delete
match controller.preconditions(req, .Some(tag.clone()), updating) {
    .Proceed => (),
    .NotModified => return http.Response.empty(304).with_header("ETag", tag),
    .PreconditionFailed => return controller.problem(.Json, 412),
    .VersionRequired => return controller.problem(.Json, 428),
    .InvalidCondition => return controller.problem(.Json, 400),
    .InvalidValidator => return controller.problem(.Json, 500),
}
```

The helper reads repeated header lines and comma-separated tag lists.
It compares `If-Match` first using strong comparison and then
`If-None-Match` using weak comparison, as described in
[RFC 9110, section 13](https://www.rfc-editor.org/rfc/rfc9110#section-13).
A match on the negative condition yields `NotModified` for GET or HEAD and
`PreconditionFailed` for other methods. Preserve any relevant cache metadata
such as `Vary` on a 304 response.

- `.Some("\"v1\"")` selects a representation with a strong tag.
  `.Some("W/\"v1\"")` selects one with a weak tag. An invalid current tag is
  a server error. Invalid syntax in a request field is a client error.
- `.None` means there is no current representation. For example, a create
  request with `If-None-Match: *` may proceed. The caller still needs an
  atomic insert to enforce absence at commit.
- The third argument defaults to `false`. Passing `true` requires an explicit
  strong version for updates. This application policy rejects a missing
  `If-Match` or a wildcard that checks only existence.

The helper evaluates entity tags. Date-based validators, range selection,
response headers and the database write remain with the caller.
