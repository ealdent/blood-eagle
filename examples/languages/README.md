# One shelf in three languages

The same application renders a page or a JSON document. It reads English,
French and Polish PO files once at startup, checks the required messages
and shares the catalogs across four workers. No JavaScript is needed.

```sh
mkdir -p build
blood build languages.main --dev -o build/languages
BLOOD_PORT=4080 build/languages
```

In another terminal, try a regional preference, an exact URL and an
invalid count.

```sh
curl -i -H 'Accept-Language: fr-CA, en;q=0.5' 'http://127.0.0.1:4080/shelf?count=0'
curl -i -H 'Accept: application/json' 'http://127.0.0.1:4080/pl/shelf?name=Sam&count=22'
curl -i 'http://127.0.0.1:4080/fr/shelf?count=oops&_format=json'
```

The first request displays **0 livre**. The Polish request returns
`{"heading":"Witaj, Sam","detail":"22 książki"}`. The last one returns
HTTP 422 and a French validation message.

## Follow a request

1. [The application](main.blood) registers two shelf routes and a
   [redirect](#follow-a-localized-redirect) on the bounded endpoint.
   They call [the shelf handler](shelf.blood). No request is ever used
   as a file path.
2. On `/shelf`, the handler combines the `Accept-Language` field lines and
   looks up an index in the configured list. A missing header selects
   English. No acceptable match returns 406. On `/{language}/shelf`, an
   exact supported tag wins regardless of the request headers. An
   unknown URL language returns 404.
3. The same index selects the catalog and the `Content-Language` tag.
   `Accept` or an explicit `_format` selects HTML or JSON. `Vary` includes
   `Accept-Language` only where the header can affect the result.
4. The validated name and count feed [message declarations](messages.blood).
   The catalog selects a plural form, substitutes each value once and
   returns plain text. Blood escapes it in the HTML template or encodes
   it as JSON.

## Follow a localized redirect

Use the default listener. A client can enter at `/start` without knowing
its language path. Try inspecting the response and following it.

```sh
start='http://127.0.0.1:4080/start?count=22'
curl -si -H 'Accept-Language: pl' "$start"
curl -fsSL -H 'Accept-Language: pl' -H 'Accept: application/json' "$start"
```

[The handler](shelf.blood) negotiates language and representation,
parses the count and uses the route table to construct the destination.
The first call returns 302 with
`Location: /pl/shelf?count=22&_format=html`. An HTML client displaying
the 302 can follow a [plain link](../../pkg/controller/README.md#include-a-link-in-a-redirect)
labelled *22 książki*. The API call receives an empty redirect to
`/pl/shelf?count=22&_format=json` and follows it to a JSON document.

The destination names the chosen representation even if the client
omits selection headers on the next request. The application publishes
only the count and chosen format in the query. Other inputs, including
a reader's name, stay out of the redirect. An invalid count returns 400
before a Location is added. Both response types vary on Accept and
Accept-Language.

## Preview inherited layouts

Start the optional preview in place of the usual listener.

```sh
BLOOD_PORT=4080 build/languages preview
```

Use a URL language in this mode. Three actions offer HTML and JSON.
A fourth always serves the same JSON projection as the full page.

```sh
curl -i 'http://127.0.0.1:4080/fr/shelf?name=Sam&count=2'
curl -i 'http://127.0.0.1:4080/fr/shelf/card?count=2'
curl -i 'http://127.0.0.1:4080/fr/shelf/print?count=2'
curl -i -H 'Accept: application/json' 'http://127.0.0.1:4080/fr/shelf/card?count=2'
curl -i -H 'Accept: text/html' 'http://127.0.0.1:4080/fr/shelf/feed?_format=html&count=2'
```

The [preview](preview.blood) registers HTML and JSON templates in a
[controller table](../../pkg/controller/README.md#choose-a-template-from-the-action)
at startup. The locale step checks the language and the article step
supplies a default inner wrapper. For an HTML request, the chosen
presentation selects the body and whether to keep the article.
[View rules](../../pkg/controller/README.md#inherit-a-layout-across-controllers-and-actions)
combine these choices with the shared HTML document.

| Action | HTML result |
| --- | --- |
| `show` | A document with the greeting and book count in an article |
| `card` | An article containing just the count, ready to embed |
| `print` | A complete document with the article wrapper removed |

`feed` selects the registered `show.json` template explicitly. An HTML
Accept header or `_format=html` cannot switch it to markup. Its replies
omit `Vary: Accept`. The three negotiated actions still vary on Accept.
The query parser checks the same field limits on every route.

Unknown languages return 404 before rendering. Invalid counts still return
422 in the chosen language and representation. Running the server without
`preview` keeps its original routes and language negotiation.

## Export a versioned edition

Start the same application with a [media template table](edition.blood).
Use a language tag in the URL. This mode adds a client that expects the
language and schema version alongside the greeting and count.

```sh
BLOOD_PORT=4080 build/languages edition
```

In another terminal, fetch the same Polish page in three representations
and request a fixed download.

```sh
base='http://127.0.0.1:4080/pl/shelf'
curl -i "$base?count=22"
curl -i -H 'Accept: application/json' "$base?count=22"
curl -i -H 'Accept: application/vnd.eagle.shelf+json' "$base?count=22"
curl -i -H 'Accept: text/html' "$base/download?count=22&_format=html"
```

The browser gets the complete document with a translated article.
Ordinary JSON still returns two fields, `heading` and `detail`.
The application media type or `?_format=shelf-json` selects
`Shelf.show.shelf-json` and this versioned payload.

```json
{"version":1,"language":"pl","message":{"heading":"Witaj, Sam","detail":"22 książki"}}
```

The [controller](../../pkg/controller/README.md#name-a-template-for-a-custom-media-type)
prepares the action and its three names at startup. The negotiated
route passes the validated query to the table and varies on Accept.
The download route selects that same export by exact name. It ignores
client format preferences and emits a filename based on the configured
language. Both routes enforce query limits. Invalid counts return 422 in
the selected representation, with no attachment header. A mismatched
language returns 404 before a renderer runs.

The [typed action runner](../../pkg/controller/README.md#render-a-typed-action-fallback)
checks the requested format before reading the count. A valid count
takes the success path. An invalid count passes just the display name
to a fallback that translates the validation message, using the same
template. The endpoint records a fallback for the invalid count and
a rejection for an unsupported format. The [test hook](edition_tests.blood)
verifies both without exposing errors in production headers.

```sh
curl -i -H 'Accept: application/vnd.eagle.shelf+json' "$base?count=oops"
curl -i -H 'Accept: image/png' "$base?count=oops"
```

The first request returns a Polish validation error in versioned JSON
with status 422. The second returns 406 before counting.

### Compare Accept policies

The [edition listener](edition.blood) registers the same representations
in three actions. With the server running, try each action with the same
two headers.

```sh
base='http://127.0.0.1:4080/pl/shelf'
for url in "$base" "$base/reader" "$base/browser"; do
  curl -fsS -o /dev/null -w '%{content_type}\n' -H 'Accept: application/json, text/html' "$url"
  curl -fsS -o /dev/null -w '%{content_type}\n' -H 'Accept: application/json, */*;q=0.1' "$url"
done
```

| URL suffix | Equal weights | Mixed wildcard |
| --- | --- | --- |
| `/shelf` | HTML | JSON |
| `/shelf/reader` | JSON | JSON |
| `/shelf/browser` | JSON | HTML |

The ordinary action registers HTML first. The reader action breaks
ties in request order. The browser action also prefers HTML when an
acceptable wildcard accompanies another media range. Explicit
`?_format=json` still selects JSON. See the
[policy choices](../../pkg/controller/README.md#select-an-accept-policy)
and [72 concurrent comparisons](../../tests/languages/listener.py).

## Resume generated label sheets

The optional [labels listener](labels.blood) prepares a UTF-8 sheet per
language at startup. Each file lists translated labels for 0 through
100 books. Each file has a 64 KiB limit. No temporary file or visitor
information enters these downloads.

```sh
BLOOD_PORT=4080 build/languages labels
```

In another terminal, request the first 32 bytes and save their actual
tag for the next request. These commands display just the headers of
each response, so an incomplete character never reaches the terminal.

```sh
url='http://127.0.0.1:4080/pl/labels.txt'
first=$(curl -fsS -D - -o /dev/null -r 0-31 "$url")
printf '%s\n' "$first"
tag=$(printf '%s\n' "$first" | awk 'tolower($1) == "etag:" {print $2}' | tr -d '\r')
curl -fsS -D - -o /dev/null -H "If-Range: $tag" -r 32- "$url"
```

[BinaryDownload](../../pkg/controller/README.md#resume-a-generated-download)
checks the original tag before selecting the byte range. Resume on 206
and replace the file on 200. A prefix of a UTF-8 file may contain only
part of a character. The [listener check](../../tests/languages/listener.py)
exercises 36 concurrent download sequences from eight clients. It splits
Polish text inside a character, reassembles the bytes and checks that
a tag from another language causes a fresh 200 response.

## Update translations

Change the declarations and generate a fresh template for each domain.
These commands write only to the build directory.

```sh
build/languages template default > build/default.pot
build/languages template errors > build/errors.pot
```

With [eagle](../../tools/eagle/#updating-translations) on your path,
check coverage or write a draft for review. Choose a fresh output path.

```sh
old=examples/languages/locales/fr/LC_MESSAGES/default.po
eagle gettext.merge build/default.pot fr --po "$old" --check
eagle gettext.merge build/default.pot fr --po "$old" > build/fr.next.po
diff -u "$old" build/fr.next.po
```

Translate empty entries and review the [PO files](locales/) before
deployment. Each new language needs a matching tag in the application's
allowlist, a directory with both domains and a valid plural expression.
Set `BLOOD_LOCALES` to a different catalog root to test a translation
before replacing files. Its default is `examples/languages/locales`.

[The catalog package](../../pkg/gettext/) normally falls back to the source.
This application calls `require` before it starts listening. A missing
translation, changed plural ID, unreadable file or malformed catalog
terminates startup with exit status 2. Restart the process after edits.

## Verification

```sh
blood test pkg/gettext examples/languages
BLOOD_RT_LOCKDEP=strict python3 tests/languages/listener.py build/languages
blood bench examples/languages --frozen --samples 15 --min-ms 250 --json
```

The [listener check](../../tests/languages/listener.py) issues 300 requests
from twelve concurrent clients and verifies every name, count and response
language. It follows 48 local redirects in three languages without
repeating the selection headers. It mixes 90 HTML previews with 30 fixed JSON feeds and
checks repeated headers, HEAD responses, template output, incomplete files,
format selection, escaped values, layout isolation and shutdown. A further
225 requests mix 150 successful editions and 75 typed fallbacks across
three languages, three formats, query overrides and fixed downloads.
Another 72 compare three Accept policies on the same representation list.

The [benchmarks](bench.blood) measure loading a 1002-entry catalog, choosing
a language, looking up the same greeting with 10 or 1000 unrelated entries,
and rendering a plural. Only the load measurement includes PO parsing.

### Template selection

Both preview fixtures alternate the card and print layouts. Each iteration
looks up the view and checks whether the article and document wrappers
apply. `preview_action` negotiates from a decoded query with no `_format`
and an `Accept: text/html` header. `preview_named` requests the same views
by their exact names, `card.html` and `print.html`. The measurements exclude
table construction, parsing, routing, translation and HTML generation.

```sh
blood bench examples/languages --frozen --samples 15 --warmup-ms 100 --min-ms 100 --json
```

Blood 0.0.25 on a shared Linux host gave these per-iteration results
over 15 samples on one CPU. The timing columns describe batches of
lookups. Scheduling varied on this host, so use them as a local cost
comparison. They do not measure HTTP response latency.

| Lookup including layout choices | Median | 95th percentile | Heap allocations | Buffer copies |
| --- | ---: | ---: | ---: | ---: |
| Action with format negotiation | 118 ns | 285 ns | 0 | 0 |
| Exact name | 33 ns | 73 ns | 0 | 0 |

Use an exact name when the application requires a fixed representation.
Negotiation lets the client choose a format.

### Custom media selection

The three `edition` fixtures select the same export for
`GET /fr/shelf?count=2` and `Accept: application/vnd.eagle.shelf+json`.
Query decoding happens before the measured loop. The first fixture chooses an entry
directly. The second resolves the action's template by media type. The
third requires a particular template and skips negotiation. The loop
checks the selected renderer and excludes translation and response creation.

Blood 0.0.25 reported these per-iteration allocations before and after
matching one concrete media type directly against the request bytes.
The earlier version first copied the field into a string. Other jobs were
running, so only the allocations are shown.

| Lookup | Allocations before | Bytes before | Allocations after | Bytes after |
| --- | ---: | ---: | ---: | ---: |
| `edition_offers` | 2 | 128 | 0 | 0 |
| `edition_action` | 2 | 128 | 0 | 0 |
| `edition_named` | 0 | 0 | 0 | 0 |

```sh
blood bench examples/languages --frozen --samples 11 --warmup-ms 50 --min-ms 50 --json
```

A [controller test](../../pkg/controller/media_rendering_tests.blood)
enforces a zero-allocation budget on the exact vendor match. Multiple
fields, quality weights and wildcards still take the full list parser.
The [mixed-list fixtures](#mixed-accept-costs) measure those combinations separately.

### Action and fallback costs

The [fallback fixtures](bench.blood) alternate two decoded queries. One
reports 22 books and one fails count validation. The direct version matches
the result inside `respond`. The typed version uses `run_action` with the
same operation and two callbacks. Both negotiate the export media type.
The named version uses that same export by its exact template name, as
the download does. All three check a 204 or 422 with an empty body, keeping
translation and body rendering outside this comparison.

```sh
blood bench examples/languages --frozen -k fallback_ --samples 11 --min-ms 35 --warmup-ms 35 --json
```

| Case | Iterations | Heap allocations per call | Buffer copies per call |
| --- | ---: | ---: | ---: |
| Direct result match | 90,112 | 0 | 0 |
| Typed success or fallback | 90,112 | 0 | 0 |
| Exact template with typed callbacks | 360,448 | 0 | 0 |

These numbers come from Blood 0.0.25 on one CPU of a shared host. The
operation uses a short default name and small results. Larger values,
headers or response bodies may allocate. The test compares storage
costs only.

### Mixed Accept costs

The [policy fixtures](bench.blood) use a decoded query and a parsed
request. The field lists JSON, a vendor edition with a quoted comma,
HTML and a low-quality wildcard. The three actions verify the selected
template on each iteration. The built-in case chooses from HTML and
JSON directly. Only the split case uses two Accept field lines.

```sh
blood bench examples/languages --frozen -k policy_ --samples 11 --min-ms 35 --warmup-ms 35 --json
```

| Lookup | Result | Iterations after | Allocations before → after | Heap bytes before → after |
| --- | --- | ---: | ---: | ---: |
| Server order | HTML | 90,112 | 3 → 0 | 264 → 0 |
| Client order | JSON | 90,112 | 3 → 0 | 264 → 0 |
| Browser | HTML | 90,112 | 3 → 0 | 264 → 0 |
| Browser, split field | HTML | 45,056 | 4 → 2 | 400 → 272 |
| Built-in formats, client order | JSON | 90,112 | 3 → 0 | 264 → 0 |

The earlier parser copied the field and trimmed individual media ranges
and parameters into strings. The [current parser](../../pkg/controller/accept.blood)
checks UTF-8 on the wire and borrows slices for a single field. It still
combines repeated lines so a separator inside a quoted parameter stays
inside that value. A [native test](../../pkg/controller/accept_policy_tests.blood)
checks a single mixed field under a zero-allocation budget.

These Blood 0.0.25 measurements use one CPU of a shared host. They
exclude request parsing, table registration, translation and rendering.
The counts describe these inputs. Many field lines, explicit format
parameters and large decoded queries can have different costs.

### Redirect costs

Each [redirect fixture](bench.blood) starts with the same parsed request,
a prepared target and translated text. Both external cases validate and
normalize a URL on `https://shelf.example`. Each iteration checks for
302 and the expected presence or absence of a body.

```sh
blood bench examples/languages --frozen -k redirect_ --samples 11 --min-ms 35 --warmup-ms 35 --json
```

| Response | Iterations | Allocations per call | Heap bytes per call |
| --- | ---: | ---: | ---: |
| Local | 360,448 | 1 | 64 |
| Local with page | 11,264 | 2 | 328 |
| External | 45,056 | 2 | 136 |
| External with page | 11,264 | 5 | 984 |

These Blood 0.0.25 results on a shared host measure building the
response, including the Location header. Choosing the page also builds
a complete HTML document with a title and an escaped link. The numbers
exclude route lookup, message translation and network writes. Longer
URLs and translations can cost more.

### Prepared download costs

The [label sheet fixtures](bench.blood) prepare bytes and parse the
request before the measured loop. Every iteration checks the response
status and length. Both resume cases send a matching `If-Range` and
request bytes 1,024 through 2,047. The validation case sends a matching
`If-None-Match`.

```sh
blood bench examples/languages --frozen -k sheet_ --samples 11 --min-ms 35 --warmup-ms 35 --json
```

| Request | Source size | Status | Iterations | Allocations per call | Heap bytes per call |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full GET | 64 KiB | 200 | 22,528 | 2 | 65,936 |
| Resume 1 KiB | 64 KiB | 206 | 45,056 | 2 | 1,424 |
| Resume 1 KiB | 1 MiB | 206 | 45,056 | 2 | 1,424 |
| HEAD | 64 KiB | 200 | 360,448 | 1 | 392 |
| Validate | 64 KiB | 304 | 45,056 | 1 | 200 |

These Blood 0.0.25 samples used one CPU of a shared host. They measure
the response object and headers, excluding socket writes, startup
hashing and the resident file itself. A full GET returns owned bytes.
Resuming copies the requested slice. The same 1 KiB interval used
1,424 heap bytes for both file sizes. For larger intervals expect that
payload cost to grow with the selected length.

### Translation costs

On Blood 0.0.25 these fixtures reported the following allocations per
iteration compared with the original renderer at `d15e944`. Other compiler
jobs were active, so these measurements focus on heap usage.

| Operation | Allocations before | Bytes before | Allocations after | Bytes after |
| --- | ---: | ---: | ---: | ---: |
| Choose from three languages | 7 | 744 | 0 | 0 |
| Greeting with 10 or 1,000 other entries | 4 | 160 | 0 | 0 |
| Plural with count 22 | 6 | 264 | 0 | 0 |
| Load 1,002 entries | 4,052 | 574,756 | 4,052 | 574,756 |

Selection now stores up to 64 ranges as byte positions in the caller's
header. A catalog lookup passes the selected entry directly to the
renderer. Assigning it to a local first copied the nested translations.
Starting with an empty string and reserving space retains Blood's inline
storage for short results. Larger translations and missing keys can
still allocate.
