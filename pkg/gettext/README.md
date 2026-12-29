# Request-local translations

This pure Blood package compiles UTF-8 PO text into catalogs. It has no file,
network, HTTP or rendering dependency. The application owns the source files
and chooses the language of each request. Use the same values from an HTTP
handler, a background job or a command-line tool.

```blood
let catalog = gettext.Catalog.new("fr")?
catalog.add("default", messages)?
catalog.add("errors", errors)?
let heading = catalog.get("Welcome, %{name}", [("name", "Sam")])?
let detail = catalog.plural("%{count} book", "%{count} books", 2)?
let label = catalog.get("Left", [], gettext.Lookup { context: "direction" })?
let invalid = catalog.get("Enter a non-negative whole number.", [],
    gettext.Lookup { domain: "errors" })?
```

These are ordinary strings. Interpolate them at the appropriate HTML text or
attribute boundary, or pass them to a JSON encoder. The [shelf example](../../examples/languages/)
shares these messages between both renderers. A catalog cannot turn
a binding or a translated message into trusted markup. Names are ASCII
identifiers up to 128 bytes. A value containing `%{name}` stays literal.
Use `%%{name}` in the source or translation to display a literal placeholder.

## Load before accepting traffic

Call `Catalog.add` once per domain and language. An unsuccessful parse leaves
the catalog unchanged. A duplicate domain or duplicate translated key in one
domain is an error. Use an entirely new collection for a reload and publish
it only after every file has succeeded. Read bounded regular files
from application configuration to keep I/O off the request path.

* The key is domain, exact context and singular ID. Domain names use 1 to
  128 ASCII letters, digits, dots, dashes or underscores. Treat them as
  opaque application identifiers. Never interpolate a request into a path.
* A missing domain, unknown key, fuzzy entry or empty translation uses the
  source. For missing plurals, 1 uses the singular and other counts use the
  supplied plural. The choice of fallback language belongs to the caller.
* A plural entry requires the same two IDs at lookup. The parsed rule
  selects the translation and the unsigned count supplies `%{count}`
  automatically. An unavailable variable, duplicate binding or incompatible
  singular/plural lookup returns a typed [error](errors.blood).
* The [PO reader](po.blood) accepts quoted UTF-8 lines, continuations,
  comments, fuzzy flags, context, singular strings and ordered indexed
  plurals. It ignores previous and obsolete comment rows. C byte escapes
  must decode to valid UTF-8 on each physical line. Use LF or CRLF.
  NUL is rejected. Empty context and empty domain names are invalid.
  Use the optional empty-ID metadata header first. A supplied language
  must agree with the catalog. Encodings other than UTF-8, binary MO files
  and compiler-based message extraction are outside this reader.
* The [plural parser](plurals.blood) handles integer literals, `n`,
  parentheses, `!`, unary minus, arithmetic, comparisons, short-circuit
  boolean expressions and `?:`. It uses unsigned 64-bit wrapping arithmetic.
  Division by zero and an out-of-range result fail at lookup. The default
  is two forms with `plural=n != 1;`. A rule is limited to 1024 bytes, 128
  nodes, 32 levels of parser nesting and 16 forms.

[Limits](errors.blood) default to 1 MiB per file, 8192 entries including
the header, 16384 bytes per assembled field, 128 placeholders or escapes
per message, and 65536 bytes of rendered text. Up to 64 bindings are
allowed per lookup. A parse error reports its physical line or the start
of the rejected entry. Line zero means there was no input line to report.
An application that opens multiple languages or domains budgets their
aggregate memory separately.

## Share declarations between rendering and translation tools

```blood
let books = gettext.Message { id: "%{count} book", plural: .Some("%{count} books") }
let source = gettext.template([books.clone()])?
catalog.require([books.clone()])?
let result = books.translate(catalog, [], .Some(2))?
```

Keep one declaration for each message in the application. The
[template exporter](messages.blood) filters that list by domain, preserves
declaration order and writes an empty UTF-8 PO template. The template has
two slots for each plural. A translation editor selects the language,
the actual plural rule and the translated forms. Duplicate keys are
rejected. The entry and byte limits include the metadata header.

`Catalog.require` is an optional startup check. It rejects an absent,
fuzzy, empty or partially translated entry, even when ordinary lookups
would display the source. It checks both plural IDs. A translator can add
messages without breaking another page's smaller inventory. The application
owns that inventory and decides when to check it.

## Update a translation without discarding edits

Use the [merge function](merge.blood) when your application owns the
inventory. The [command-line tool](../../tools/eagle/#updating-translations)
calls the same function with messages from `read_template`.

```blood
let old = gettext.header("pl", "nplurals=3; plural=n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<12 || n%100>14) ? 1 : 2;")?
let draft = gettext.merge(messages, old, "pl", "default")?
let updated = draft.po
let ready = draft.review.complete()
```

For an existing file, pass its text as the second argument. An empty
string starts a file with the supplied language and the default two-form
rule. Supply an initial header to choose a different rule. No language
name implies a plural expression. A present language tag must match.
The entry and file size limits apply to both the input and the result.

* Entries match on domain, context and the exact singular ID. The current
  wording of both source strings must agree for a plural. A changed plural
  or a switch between singular and plural turns the previous translation
  into `#~` lines and leaves a fresh empty entry in its place.
* Unchanged entries keep their spelling, multiline strings, flags and
  comments. The merge appends missing entries in declaration order, using
  the target's plural count. It leaves fuzzy entries unapproved. It
  refuses duplicate active keys, even when one copy is fuzzy. It never
  guesses a translation for a renamed source.
* By default the merge leaves unlisted entries alone. Pass
  `true` for the fifth argument, `retire_unlisted`, only when the inventory
  covers the entire domain. This comments out each unlisted entry,
  preserving the translation for manual recovery. Existing obsolete
  comments stay untouched.
* The review counts translated, fuzzy, incomplete, added and changed
  entries in the selected inventory. Their sum is the number of selected
  messages. `unlisted` counts active entries outside it. `retired`
  includes changed shapes and any unlisted rows explicitly retired.
  `complete()` checks the selected messages. A second merge of an
  unedited draft returns the same bytes. A newly added blank translation
  now counts as incomplete.

A review is a point-in-time check. Keep `Catalog.require` at startup if a
deployment must have every translation. The [tests](merge_tests.blood)
cover repeated merges, header validation and plural changes.

## Choose the language

```blood
let offered = gettext.Languages.new(["en", "fr", "pl"])?
let i = offered.negotiate("fr-CA, en;q=0.7")?
assert offered.names()[i] == "fr"
```

[Languages](language.blood) returns an index into the original list. It
normalizes underscores in configured names to hyphens and compares ASCII
tags case-insensitively. It accepts at most 128 distinct names of up to 63
bytes, with a 1–8 letter primary tag and optional 1–8 character alphanumeric
subtags. This is an application allowlist with simple matching, without
a registry of aliases or likely subtags.

The first offered language is the default for an absent or blank header.
A valid explicit range applies to itself and its children. The longest
explicit match sets the weight, including a zero that rejects that
language. A positive regional preference may select an otherwise unranked
parent. A wildcard is least specific. Weight is compared first across
offers, then position in the header, exact match and server order.
Malformed preferences are ignored. No acceptable match yields
`.NoLanguage`. The header is bounded to 8192 bytes and 64 ranges.

For HTTP, combine repeated `Accept-Language` lines before negotiation.
Emit `Content-Language` on the representation and include `Accept-Language`
in `Vary` when it changes the result. An application can instead choose an
exact language from a URL with `find`.

## References

* [Phoenix 1.8.19 translation templates](https://github.com/phoenixframework/phoenix/tree/v1.8.19/installer/templates/phx_gettext)
* [PO file syntax](https://www.gnu.org/software/gettext/manual/html_node/PO-Files.html) and [plural forms](https://www.gnu.org/software/gettext/manual/html_node/Plural-forms.html)
* [HTTP language preferences](https://www.rfc-editor.org/rfc/rfc9110#section-12.5.4)
