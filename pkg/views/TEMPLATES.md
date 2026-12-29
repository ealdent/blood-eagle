# Named HTML templates

For templates maintained as separate application files, use `views.Template.compile_trusted` at startup. Load and cache each file in the application. The framework has no filesystem capability. You can use the same API for an existing source string, an embedded asset or an application-owned configuration.

**Only application code and trusted deployment assets may supply template source.** The literal parts are HTML, including any scripts or attributes the author put there. Never pass user-authored markup to `compile_trusted`. Pass request values to `render` as bindings. For inline templates, ordinary `html.strict` and typed component functions remain available without parsing names.

## A reusable layout

```html
<main {{attrs:panel}}>
  <h1>{{heading}}</h1>
  <a href="{{url:refresh}}">Refresh</a>
  {{html:controls}}
</main>
```

```blood
fn load_form(source: str) -> views.Template fails { views.TemplateError } {
    let template = views.Template.compile_trusted(source)?
    template.check([
        ("heading", .Text), ("refresh", .Url), ("controls", .Html), ("panel", .Attrs),
    ])?
    template
}

fn render_form(
    template: views.Template, title: str, controls: html.Html,
) -> html.Html fails { views.TemplateError, html.Error } {
    let route = html.Url.parse_local("/notes")?
    let rest = html.Attrs.new().class("panel")
    template.render([
        ("heading", .Text(title.clone())), ("controls", .Html(controls.clone())),
        ("refresh", .Url(route)), ("panel", .Attrs(rest)),
    ])?
}
```

The [observer page](../../examples/pulse/phoenix/observer.html) uses this pattern. The [server](../../examples/pulse/phoenix/main.blood) reads the file once. The [observer](../../examples/pulse/phoenix/observer.blood) checks the declared names and types before the listener opens, then renders a form or a confirmation with the same layout. Its controls are ordinary typed Blood components.

## Prepare a layout with a record

A page may have many call sites and several versions of the same
layout. Declare its complete inputs in the application. The Blood
compiler checks each caller and the kinds of fields on this record.
Load the trusted source and match it to the record **at startup**. This
distinction matters for a layout that changes independently of a build.

```blood
@derive(views.Assigns)
struct Card {
    @views.Assigns(name: "heading") title: str,
    controls: html.Html,
    refresh: html.Url,
    panel: html.Attrs,
}

fn layout(source: str) -> views.TypedTemplate<Card> fails { views.TemplateError } {
    views.Template.compile_trusted(source)?.prepare<Card>()?
}

fn card(template: views.TypedTemplate<Card>, title: str, move controls: html.Html)
    -> html.Html fails { views.TemplateError, html.Error } {
    template.render(Card {
        title: title.clone(), controls,
        refresh: html.Url.parse_local("/notes")?,
        panel: html.Attrs.new().class("panel"),
    })?
}
```

This works with the layout above. Field order can change and several
holes of the same kind can use the same field. The type of that field
selects its slot.

| Blood field | Template hole |
| --- | --- |
| `str` | `{{heading}}` |
| `html.Html` | `{{html:controls}}` |
| `html.Url` | `{{url:refresh}}` |
| `html.Attrs` | `{{attrs:panel}}` |

The [Phoenix component guide](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/components.md#L61-L102)
uses typed attributes and required fields to check template calls.
Here a required field is an ordinary struct field without a default.
Use an explicit empty fragment or an application default when a slot
is optional. Prepare a separate template for each record shape. A
generic record, positional fields, duplicate or invalid names, and a
field such as `u64` with no display policy fail during derivation.
Format each quantity as text in your application before rendering.

`prepare` consumes the template and records one field number per
unique hole. Missing, extra or incorrectly typed names have the same
errors as `Template.check`. Each request borrows the record, resolves
fields by number and applies the same strict HTML rules as the dynamic
renderer. It needs no array of per-request names or binding values.
Retain the dynamic API when fields come from a data source and cannot
be named at build time.

Treat a mismatch as a deployment error before accepting traffic.
For the `Card` record above, a text hole cannot receive its sealed
`controls`. The error includes the expected and actual types.

```blood
test "the compact theme must leave room for sealed controls" {
    let theme = views.Template.compile_trusted(r#"<nav {{attrs:panel}}>{{controls}}<a href="{{url:refresh}}">{{heading}}</a></nav>"#)?
    let result = try theme.prepare<Card>()
    assert result is .Err(.WrongType { name: "controls", expected: .Text, actual: .Html })
}
```

Change that hole to `{{html:controls}}` to accept the component. The
record and its calling code stay the same. The same mistake in a
literal is a compiler error. For a file the check happens when the
application loads the file.

The independent [postage example](../../tests/testkit/quote_layout.blood)
prepares the quote page once, then uses a new record for each regular
or mounted editor. The [listener test](../testkit/endpoint/README.md)
exercises concurrent edits and ordinary browser submissions. The
[delivery page](../../tests/testkit/delivery.blood) uses the same idea
for a list of selected services with `render_many`.

A manual [Assigns](assigns.blood) implementation uses `describe` to
register names and kinds in order. `write_field` gets a zero-based
position and must emit exactly one value of the declared kind for
each occurrence. See the [contract tests](assigns_tests.blood).
The original metadata, including any [Pulse cuts](#reuse-the-same-layout-for-pulse-updates),
is available from the prepared layout through `layout.template()`.

## Check an embedded layout during compilation

For a layout shipped as a literal, put the source on the record.
The compiler then checks the layout and its field names together.
For example, changing `{{url:to}}` to `{{url:target}}` without changing
the record becomes a build error.

```blood
@derive(views.Assigns)
@views.Assigns(template: r#"<a href="{{url:to}}">{{title}}</a>"#)
struct ReceiptLink {
    @views.Assigns(name: "title") label: str,
    to: html.Url,
}

fn receipt_layout() -> views.TypedTemplate<ReceiptLink>
    fails { views.TemplateError, std.NotFound } {
    views.Template.embedded<ReceiptLink>()?
}
```

Derivation uses the same hole parser and field checks as a file loaded
at startup. Build errors report unknown, missing or mismatched names
and malformed holes. HTML context checks run at startup in the strict
interpolator. Blood 0.0.25 can evaluate the parser during derivation,
but its [evaluator](https://github.com/anomalyco/blood/blob/v0.0.25/compiler/eval/interp.blood#L52)
disallows raw memory operations in the interpolator.
Keep the literal application-owned. Individual request
values pass through strict escaping and validation each time the page
renders.

Call `Template.embedded` once before serving requests. It reads the
literal, applies the requested `TemplateLimits` and prepares the field
order. A record without an embedded source returns `std.NotFound`.
A manual implementation can provide its own trusted `Assigns.source`.
Manual sources receive the startup and rendering checks.

A record with a literal can still bind a different layout with
`template.prepare<ReceiptLink>()`. This allows a second translation or
theme with the same inputs. Keep large or frequently changed layouts
in separate application files to avoid compiling their contents.

## Render several rows in order

[Phoenix comprehensions](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/components.md#L181-L188)
repeat a layout for each selected value. Give a prepared layout a
slice of records with `render_many`. Filtering, authorization, pagination
and ordering stay in Blood.

```blood
fn links(layout: views.TypedTemplate<ReceiptLink>, items: [ReceiptLink])
    -> html.Html fails { views.TemplateError, html.Error } {
    let body = layout.render_many(items)?
    html.strict"<nav>$body</nav>"?
}
```

This borrows the records and renders all rows through one strict HTML
interpolator. It emits no separator. An empty slice produces empty HTML.
Any rendering failure discards the complete output. Each row should
describe a complete fragment. For independently finished fragments or
different layouts within one list use `html.each`. The metadata on
`layout.template()` describes a single row.

Bound the number and size of records before rendering. The initial
capacity hint uses saturating arithmetic and Blood's
[limited reservation](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/html/interpolator.blood#L230-L242).
It can grow to hold the entire result.

## Measure rendering a card

Run `python3 tests/testkit/allocations.py HEAD --templates` from the
checkout. This [external consumer](../../tests/testkit/bench/templates.blood)
imports only `views` and Blood's `html` and needs no capability grants.
It compares the same card rendered through four interfaces. Text appears
in both an attribute and the link body. The caller also supplies a URL,
HTML attributes and a sealed button. Registration and record construction
are outside the timed section.

| Input per render | Heap allocations | Bytes |
| --- | ---: | ---: |
| Inline strict interpolation | 2 | 400 |
| Fresh named bindings | 5 | 528 |
| Reused named bindings | 2 | 400 |
| Record with a prepared layout | 2 | 400 |

The next two runs use the same 32 records prepared before each
measurement. Each case verifies the entire list against inline
interpolation before rendering it repeatedly.

| Render 32 cards | Heap allocations | Bytes |
| --- | ---: | ---: |
| Render separately and join with `html.each` | 73 | 34,376 |
| Render with `render_many` | 2 | 12,304 |

Measured over five warm samples on x86-64 Linux with Blood 0.0.25. The
fresh bindings case clones each value from an existing record. The
reused bindings case builds that list once before the loop. Both still
check names at render time. A prepared layout borrows the application
record directly and can reuse its field order with different records.
Preparing the record removed three allocations and 128 bytes compared
with fresh cloned values. Its allocation cost matched a reused list.

The [interpolator](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/html/strict.blood#L9-L16)
reserves space for literal text and estimates the size of each value.
Counting placeholder names as literal text made a prepared render
allocate 784 bytes for this card. Excluding their names reduced that
figure to 400 bytes, matching inline HTML. Larger values can still
make the buffer grow.

The same command compiles the record and literal examples above and
runs the incompatible-theme test in the Git consumer. It checks that
the compiler refuses unsupported field types, invalid or duplicate
binding names, a name placed on the entire record, a generic record
and an enum. It also refuses conflicting, missing, unused and
mistyped fields in literals, invalid holes and a literal on a field.
These expected failures stay outside the application build.

## Syntax and validation

| Hole | Binding | Intended use |
| --- | --- | --- |
| `{{heading}}` or `{{text:heading}}` | `.Text(str)` | Request values, labels, attribute text |
| `{{html:controls}}` | `.Html(html.Html)` | A sealed fragment from a component or another template |
| `{{url:refresh}}` | `.Url(html.Url)` | A URL checked by the application, such as a local route |
| `{{attrs:panel}}` | `.Attrs(html.Attrs)` | A checked collection of attributes on a start tag |

Names begin with an ASCII letter or underscore. Later characters may also include digits and hyphens. Names are case-sensitive and limited to 128 bytes. Whitespace around names and types is ignored. Use `{{{{` to write a literal `{{`. A binding may fill several occurrences of the same name and type. Bindings never expand as new template source.

Compilation records literal fragments, indexes names and exercises hole placement with representative values. Each render still runs Blood's [strict context-aware interpolator](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/html/strict.blood). This preserves HTML escaping, attribute and URL policy and the restrictions on script and style contexts. A URL checked for a legal scheme can still lead off-site. Use `html.Url.parse_local` wherever your application requires a local path. Use [Globals](globals.blood) to restrict forwarded attribute names before binding them.

`Template.check` verifies the complete set of expected bindings without rendering sample application data. Both `check` and `render` reject unknown, duplicate, missing and mistyped bindings. Names can appear in any order. Use `names()` for unique names in source order, `kind(name)` for the declared type, and `holes()` for the number of occurrences. `TemplateError.InvalidHole` reports a zero-based byte offset. `TemplateError.Markup` carries the underlying HTML error.

`TemplateLimits` defaults to 262,144 source bytes and 1,024 occurrences. Both limits apply during parsing. They do not limit binding values or the finished response. Apply application-specific input and output budgets separately.

Keep decisions, repetition and data access in Blood. Use `html.each`, [typed slots](slots.blood) and application functions to build nested fragments. This avoids adding an expression evaluator or an implicit lookup path to the template format.

## Reuse the same layout for Pulse updates

A compiled template stores all literal text in one UTF-8 string. `literals()` borrows that string. `cuts()` borrows the byte offset of each occurrence within it, in source order. Adjacent holes can share an offset and a repeated name contributes a cut each time. Neither view includes any bound values.

An application that also uses [Pulse](../pulse/README.md) can pass these hints with the **finished, sealed HTML** to `pulse.Rendered.split`. The ordinary HTML path still uses `template.render` directly. Neither package imports the other.

```blood
fn named_count(template: views.Template, count: u64) -> pulse.Rendered fails { views.TemplateError } {
    let body = template.render([("total", .Text("$count")), ("label", .Text("Shore & <sea>"))])?
    pulse.Rendered.split(move body, template.literals(), template.cuts())
}
```

For example, `<h2>{{label}}</h2><p>{{total}} sightings</p>` can send a new total without resending the heading. Use `frame.add_rendered` on mount and `pulse.Component.rendered` for an individual update. The [executable case](../../examples/pulse/phoenix/template_fields_tests.blood) verifies escaped fallback HTML, an exact one-field diff and replay through the native client. More than `pulse.MAX_SLOTS` occurrences still render the full HTML as an ordinary region. The literal text alone is incomplete and must never be used as an HTML response.

The field lookup uses a 32-entry stack buffer for small layouts and falls back to a vector when the template declares more unique names. Both paths check every submitted binding against the source.

Run `blood test pkg/views --engine native --all-errors` for [focused examples](template_tests.blood). The [layout benchmark](../../examples/pulse/phoenix/template_bench.blood) compares inline interpolation, a reusable template, preserving field boundaries and parsing on every render.
