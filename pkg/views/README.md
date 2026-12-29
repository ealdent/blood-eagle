# Views

Blood function components for layouts, navigation, notices, tables and forms. This package works without HTTP, client JavaScript or a database. Add `views` and the `.Blood` `html` package with `caps: []` to the consuming application.

Write templates as typed [Blood HTML interpolators](https://github.com/anomalyco/blood/tree/v0.0.25/pkg/html). A function parameter acts as a required assign. A struct field with a default is optional. Use `html.strict` so a malformed template, disallowed dynamic value or rejected URL reaches the caller as `html.Error`. Slots accept sealed `html.Html`. Use `html.each` and `html.when` for repetition and conditionals. Keep raw input as text. A layout accepts ordinary markup, so a page can use the application's own layout or controls alongside the built-ins.

A [named template](TEMPLATES.md) accepts a trusted HTML file and typed text, URL, attribute and markup bindings. The [observer example](../../examples/pulse/phoenix/observer.blood) checks one layout at startup and uses it for two script-free responses. When several handlers use the same fields, [derive a record](TEMPLATES.md#prepare-a-layout-with-a-record) so the compiler can check each call. An [embedded layout](TEMPLATES.md#check-an-embedded-layout-during-compilation) also checks the hole names and field kinds at build time. Use [render_many](TEMPLATES.md#render-several-rows-in-order) to render a list of records directly into one result.

## The Blood Eagle artwork

[Welcome](welcome.blood), [error pages](error_page.blood) and the [dashboard frame](dashboard.blood)
return complete HTML documents. They use the system color scheme, with Parchment for
light and Iron for dark. You can pin either theme for a particular page.

```blood
let home = views.welcome(views.Welcome { name: "north", theme: .Parchment })?
let missing = views.not_found("/library", .Iron)?
let unavailable = views.error_page(503, "/library")?
```

The caller sets the HTTP status. The error view accepts a local return path
and a status from 400 through 599. It renders a 500 for other values.
It never needs an exception, request path or user record.

To build your own page, put `views.eagle_theme()` in `Page.head`. It supplies
the palette and styles for the mark, actions and artwork. Use the pieces
individually in ordinary `html.strict` markup.

| Component | Use |
| --- | --- |
| [`eagle_mark()` and `eagle_brand()`](eagle.blood) | Winged drop alone or paired with the Blood Eagle name |
| [`voyage()`](voyage.blood) | Full-width longship at sunrise. Use once per document because its trees share SVG IDs. |
| [`illustration(.Beacon)`](illustrations.blood) | Beacon, Wayfinder, Shield, Raven, Forge and Chest scenes |
| [`divider(.Wings)`](dividers.blood) | Wings, Weave and Waves ornaments |
| [`icon(.Refresh)`](icons.blood) | 48 symbols that inherit the text color and accept a CSS `--be-icon-accent` |

Use `icon(.Pulse)` (the eye) for [reactive pages](../pulse/) and
`icon(.Vitals)` (the heartbeat) for [request monitoring](../vitals/view/).
If you used the earlier names, see the [upgrade guide](../../docs/pulse-upgrade.md).

| Feature | Icon | Suggested illustration |
| --- | --- | --- |
| Routes | `.Routes` signpost | `.Wayfinder` map and compass, used in the empty [Vitals route table](../vitals/view/page.blood) |
| Authentication | `.Auth` round shield | `.Shield` shield and axes |
| Messaging | `.PubSub` horn | `.Raven` sealed message |
| Background jobs | `.Work` hammer | `.Forge` hammer and anvil |
| Storage | `.Repo` chest | `.Chest` locked sea chest |
| Socket activity | `.Socket` chain links | `.Beacon` signal fire, used in the [socket inspector](../channels/diagnostics/view/page.blood) |

The drawings are decorative inline SVG. Give links, buttons and headings
their own text. Repeating icons, illustrations and dividers is safe.
No font, script or image load is required. The built-in pages use inline
style blocks. An app with an external-stylesheet-only policy can supply
its own CSS and layout and keep the SVG helpers.

### Regenerate the galleries

From the framework repository root, run `blood pkg fetch` on a fresh checkout,
then run the [gallery generator](../../tools/gallery/main.blood).

```sh
blood run gallery.main --dev
```

Open either file directly in a browser. Both work offline with JavaScript disabled.

- `build/Blood-Eagle-symbols.html` lists the icons, illustrations and dividers.
  Switch between Parchment and Iron, try four icon sizes, or select a graphic
  to download its SVG in the current palette.
- `build/Blood-Eagle-gallery.html` compares both themes at desktop and phone
  sizes. The welcome page, Vitals dashboard, socket inspector and selected
  error pages use fixed examples. Links inside previews are inactive.

The generator reads the artwork names from the Blood enums. When adding an
illustration, give it a feature caption in [artwork.blood](../../tools/gallery/artwork.blood).
The [page examples](../../tools/gallery/pages.blood) set the sample data and status codes.
Run `blood test tools/gallery pkg/views` to check the exports and renderers.
Git ignores the generated files.

## Titles across page visits

Use `Page.title` alone for a plain title. For a reusable heading, attach a `TitleFormat` to the page or call its `element` method in your own layout.

```blood
let format = views.TitleFormat { suffix: " · Library", fallback: .Some("Books") }
let page = views.Page { title: "New arrivals", title_format: format }
let doc = views.document(page, body)?
```

The initial HTML shows *New arrivals · Library*, including when scripts are disabled. An empty or whitespace-only heading selects the supplied fallback. Prefix, suffix, fallback and heading are always text. The layout emits optional `data-prefix`, `data-suffix` and `data-default` attributes on the title. The [LiveView client](../pulse/phoenix/NAVIGATION.md) can reuse them for later updates. The plain default emits none of these attributes.

## Render an edit page

```blood
fn edit(title: str, errors: Vec<str>, token: str) -> html.Html fails { views.Error, html.Error } {
    let field = views.Field {
        path: views.Path.root("book")?.child("title")?,
        label: "Title", value: title.clone(), errors: errors.clone(), required: true,
    }
    let input = field.input(.Text)?
    let controls = html.strict"$input<button>Save</button>"?
    let form = views.form(views.Form {
        action: "/books/42", method: .Patch, csrf: token.clone(),
    }, controls)?
    let body = html.strict"<main><h1>Edit book</h1>$form</main>"?
    views.document(views.Page { title: "Edit book" }, body)?
}
```

The page emits `book[title]`, a matching label and input ID, and any errors linked via `aria-describedby`. A PATCH submits a local POST with `_method=patch` and the supplied `_csrf_token`. PUT and DELETE work the same way. **The application must generate and verify the token, enable method overrides and validate all submitted data.** The renderer only writes the fields. Mutating forms require a nonempty token. Set `multipart: true` for uploads. GET forms omit tokens and reject multipart encoding. Keep action paths free of secrets. Only local absolute actions pass `html.Url.parse_local`.

### Let a same-origin script submit an edit

[Phoenix's root layout](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/layouts/root.html.heex.eex#L6)
publishes the form token in a meta tag. On a private page, an application
can choose the same convention without adding a session dependency to
the renderer.

```blood
let head = views.csrf_meta(state.csrf())?
let page = views.document(views.Page { title: "Edit book", head }, body)?
```

`csrf_meta` escapes the attribute value and rejects an empty token with
`Error.MissingToken`. Place the tag once. Return `Cache-Control: no-store`
and use only trusted scripts on that page. Any script that can read
this document can read its token. Public pages should omit the tag.
No token or script is included by default.

A same-origin client can read `document.querySelector('meta[name="csrf-token"]').content`
and send it in `X-CSRF-Token` to the local form action. Keep it out of
URLs and logs. [Check the token before selecting an action](../controller/README.md#accept-json-overrides-on-a-selected-post)
for both browser forms and JSON submissions.

## Choose a submit action

Use [typed submitters](SUBMITTERS.md) to preview and save from the same form. A group renders native buttons and maps the clicked value to an application action. It can sit outside the form when the path has an explicit owner.

## Link to an action without a script

[Phoenix's cart example](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/data_modelling/cross_context_boundaries.md#L395-L418)
uses a method-bearing link to add one item. With [Link.action](actions.blood)
a GET renders a normal local anchor. A write renders a native POST form
and button. Both work with page JavaScript disabled.

```blood
let detail = views.Link { href: "/catalog/42?tab=stock", label: "View stock" }
let add = views.Link { href: "/cart?item=42", label: "Add to cart" }
let page = detail.action()?
let submit = add.action(.Post, state.csrf(), views.Globals { attrs: [("class", "primary")] })?
let actions = html.strict"<section>$page$submit</section>"?
```

Pass a verified local target including any public path prefix. GET
preserves the query and fragment, omits the token and needs no extra
form. POST carries `_csrf_token` in the body. PUT, PATCH and DELETE
also carry the hidden method field. Enable the corresponding
[form routes](../routes/FORM_METHODS.md) and check both the session and
anti-forgery token before writing. Authorize the selected record on the
server. Never put secrets in an action URL.

### Place a separate action inside an editor

HTML does not allow a form inside another form. The
[quote editor](../../tests/testkit/quote_forms.blood) puts a Clear button
next to Update. A user can clear the saved estimate even with a missing
required quantity in the editor. Clear has its own form, so it submits
neither the quantity nor the editor's PATCH override.

```blood
let clear = views.Link { href: "/quote", label: "Clear estimate" }
let action = clear.detached_action("clear-estimate", .Delete, state.csrf())?
let controls = html.strict"$input<button type=\"submit\">Update</button>${action.control}"?
let editor = views.form(config, controls)?
let page = html.strict"<section>$editor${action.form}</section>"?
```

Put `control` at the interaction site. Render `form` exactly once,
outside any form. Supply a unique owner ID made from ASCII letters,
digits, underscores and hyphens. A detached GET returns the anchor
and empty form markup. Globals on either action apply to the visible
control, including `class`, `aria-*` and `data-*`. Write buttons also
accept a `disabled` flag. Routing, form ownership and method attributes
belong to the component. Pressing Enter in this editor submits its own
default Update button. Clear belongs to a different form.

Run `python3 tests/testkit/compare.py --browser` with the
[Chromium setup](../routes/FORM_METHODS.md) for the real submissions.

### Measure action rendering

Run `python3 tests/testkit/allocations.py --actions` against a local commit.
The [fixture](../../tests/testkit/bench/actions.blood) uses only `views`
and Blood's `html` package, with empty capability grants. It prepares a
runtime path with a query, a label containing an ampersand and a 43-byte
token before timing each render. To compare revisions that both support
the action helpers, append `--compare <earlier-commit>`.

| Rendered action | First version, allocations and bytes | Shared encoder, allocations and bytes |
| --- | ---: | ---: |
| GET anchor | 3 / 272 | 3 / 272 |
| POST form and button | 8 / 1,192 | 7 / 1,160 |
| PATCH form and button | 9 / 1,264 | 8 / 1,232 |
| DELETE button and separate form | 13 / 1,656 | 10 / 1,464 |

These are warm per-call measurements with five samples on Blood 0.0.25,
Linux x86-64. The first version copied the target, owner and token into
a temporary form configuration. The shared encoder borrows them and
reuses ordinary form validation. A literal path can hide string-copy
costs, so both versions used the same generated path. Measure your
own labels, attributes and paths when sizing a page of actions.

## Declaring components

Blood checks required function arguments, struct fields and enum variants at the call site. An ordinary argument or a typed callback is the simplest required slot. A default field such as `html.Html.empty()` is an optional slot. Sealed HTML slots remain markup when interpolated. A `str` stays escaped text.

Use [repeatable slots](slots.blood) when callers supply a list of named children. A `Slot<T>` has a stable `key`, typed `props` and optional HTML globals. `Slots.new` checks `SlotRule.min`, `max`, key validity, uniqueness and forwarded attributes before any renderer runs. Keys accept 1–128 ASCII letters, digits, underscores or hyphens. Render the prepared collection repeatedly with a callback receiving the key, props and checked `html.Attrs`. An empty optional collection renders empty HTML.

For a table with repeated column slots, choose an enum for the column kind and declare the columns in display order. The cell callback receives a row, the column kind and a zero-based index. It returns just the cell content. The grid supplies the caption, headers, row and cell wrappers, and the span of the empty state.

```blood
@derive(Copy)
priv enum BookColumn { Number, Title }

fn listing(titles: [str]) -> html.Html fails { views.SlotError, html.Error } {
    let spec = views.Grid<BookColumn> {
        caption: "Reading order",
        columns: [
            views.column<BookColumn>("position", "No.", .Number, true),
            views.column<BookColumn>("title", "Title", .Title),
        ],
        empty: html.strict"<i>No books yet</i>"?,
        rest: views.Globals { attrs: [("class", "books")] },
    }
    views.grid<str, BookColumn>(move spec, titles, { title, column, index =>
        match column {
            .Number => html.strict"${index + 1}"?,
            .Title => html.strict"<strong>$title</strong>"?,
        }
    })?
}
```

The fourth argument to `column` makes the cell a row heading. Its optional fifth argument holds attributes for the column header. See [slot tests](slots_tests.blood) for cardinality failures, typed columns and escaping.

To keep row IDs stable when sorting, filtering or replacing a table, [prepare a keyed grid](KEYED_GRIDS.md). Each row slot supplies an HTML ID, its typed record and optional attributes.

## Forwarding attributes

A `Globals` value separates string-valued `attrs` from boolean `flags`. Supply application-owned lowercase names. Attribute values can be text from the user. Call `rest.attributes(policy)?` to validate all entries before interpolation. It accepts common global attributes, `aria-*` and `data-*`. `AttributePolicy.include` and `flags` extend that set for a particular element. `reserved` excludes names the component owns. Duplicate names are rejected, including duplicates across flags and text. Blood's [HTML attribute policy](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/html/attr.blood) still applies. To add caller classes without losing the component's own classes, merge the result into `html.Attrs.new().class("base")`.

`Form.rest` permits globals, autocomplete and the novalidate flag. The action, method, encoding and ID stay under the form component's control. `Field.rest` accepts control-specific attributes such as placeholder, maxlength or autocomplete. It cannot replace a field's identity, value, type, required or disabled state, or the accessibility links to its messages. For a custom control, `field.attributes()` supplies only structural and validation attributes. Validate the globals against your control's own policy before merging them.

To forward application-specific string attributes, declare the namespace without a trailing dash. For example, `Globals { prefixes: ["phx"], attrs: [("phx-change", "review")] }` lets an application use LiveSocket form events. Supply application-owned event names, targets and commands. Never derive a binding from a request. Prefixes do not enable boolean flags, override reserved attributes or bypass the HTML encoder.

These choices follow [Phoenix.Component](https://hexdocs.pm/phoenix_live_view/1.2.0/Phoenix.Component.html) and its [example core components](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex). Compile-time validation covers the Blood types. Data-dependent checks run when preparing the slots or rendering the control.

## Binding validation results

The optional [formdata adapter](formdata/) connects a changeset to a control you choose. Use `formdata.bind` to copy the current value and its messages. A missing value keeps the control's default. A submitted blank clears it. Use `formdata.issues` for errors alone when the form already holds the original text. In a Pulse form, apply `FormState.bind` last so the unsaved draft wins.

## Reusing a form on one page

When two editors both post `book[title]`, each label needs to identify its own input. Give each form a stable, page-unique `id` and use `config.path(name)` to create the root passed to your components. The [library filters](../../examples/library/filter_form.blood) use this for independent GET parameters. Nested fields work the same way.

```blood
let config = views.Form { id: "edit-42", method: .Post, action: "/books/42", csrf: token }
let book = config.path("book")?
let title = book.child("title")?
assert title.name() == "book[title]"
assert title.id() == "edit-42--f-book-title"
let input = views.Field { path: title, label: "Title" }.input(.Text)?
let editor = views.form(config, input)?
```

A second instance with `id: "edit-73"` submits the same name and has input ID `edit-73--f-book-title`. Labels, hints, errors, radio options and hidden inputs follow the scoped path. Use the same root with `child`, `at` and `inputs_for`. Row markers and Pulse’s `_unused_` names keep their wire format. Each independently submitted form needs its own `FormState`, since it indexes controls by submitted name.

Use `views.Path.scoped("edit-42", "book")?` when rendering your own form wrapper. Scopes accept ASCII letters, digits, underscores and hyphens. Invalid or empty explicit scopes fail with `InvalidField`. When `config.id` is empty, `config.path(name)` falls back to `views.Path.root(name)`. Existing callers of `Path.root` keep their original IDs even inside a named form. The wrapper receives finished HTML and never rewrites controls. Compare [Phoenix.HTML.FormData’s name and ID options](https://github.com/phoenixframework/phoenix_html/blob/v4.3.0/lib/phoenix_html/form_data.ex#L21-L30).

### Render a control outside its form

Use `config.detached_path(name)` to put an editor in a different
part of the page from the submit bar. The browser associates each
control with the matching form using the
[`form` attribute](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/form).
This also works with page JavaScript disabled.

```blood
let config = views.Form {
    id: "edit-42", method: .Patch, action: "/books/42", csrf: token,
}
let book = config.detached_path("book")?
let title = views.Field {
    path: book.child("title")?, label: "Title", required: true,
}.input(.Text)?
let submit = views.form(config, html.strict"<button type=\"submit\">Save</button>"?)?
let page = html.strict"<main>$submit<section>$title</section></main>"?
```

The title submits `book[title]` and keeps the ID `edit-42--f-book-title`.
Only the submit bar contains the anti-forgery and method fields. Use a
trusted, page-unique form ID made of ASCII letters, digits, underscores
and hyphens. An absent or invalid ID fails before rendering. Changing the
form ID later does not change existing paths. The application must render
the matching form once.

- `child` and `at` preserve the owner. Hidden fields, each radio button,
  row order markers and row submitters all carry the form ID. Like the
  [Phoenix checkbox component](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex#L209-L233),
  the hidden fallback belongs to the same form as its checkbox.
- For a custom control, `field.attributes()` includes the owner.
  `path.form_id()` returns the optional form ID if you build your own
  attributes. The generic attribute policy prevents overriding `form`
  or `formaction` on standard fields.
- `config.path`, `Path.root` and `Path.scoped` keep relying on the nearest
  enclosing form. A scope by itself only changes DOM IDs.

The [parcel editor](../../tests/testkit/parcels.blood) puts its row
controls after the form. Keep the Save button first in document order
so Enter chooses it. The [delivery comparison](../../tests/testkit/delivery.blood)
puts its insurance checkbox before the form. The [native tests](detached_tests.blood)
cover control types. Run `python3 tests/testkit/compare.py --browser` with
the [Chromium setup](../routes/FORM_METHODS.md) to exercise both pages.

A path records the owner length inside its existing element ID. On
Blood 0.0.25 the ordinary 40-row nested decoder still used 48 heap
allocations and 17,536 bytes per submission in nine samples before
and after this change. Reading every final value cost no extra
allocations. The [rendering benchmarks](../../bench/rendering/README.md#render-detached-controls)
measure the browser attributes separately.

## Save several choices or clear them all

A [multiple select](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/data_modelling/in_context_relationships.md#L179-L237)
can replace a collection such as a product's categories. In a partial
edit you may also need to leave a different collection untouched. A
[browser form](https://html.spec.whatwg.org/multipage/form-control-infrastructure.html#constructing-the-entry-list)
omits unchecked boxes and unselected options. Without a separate signal
the server cannot tell the difference between clearing a list and not
editing it.

```blood
let field = views.Field {
    path: config.detached_path("prefs")?.child("events")?,
    label: "Delivery updates", hint: "Choose any events to show.",
}
let box = field.checkboxes([
    views.Choice { value: "packed", label: "Packed" },
    views.Choice { value: "sent", label: "Sent" },
], ["sent"])?
```

The [checkbox component](choices.blood) emits a fieldset, legend, one leading
hidden value and an individually labelled checkbox for each choice.
Initially *Sent* is checked. The browser sends `prefs[events][]` twice,
first empty and then `sent`. Uncheck it and the empty marker remains.
Place the controls in their owning form or use a detached path as above.
Errors, hints, disabled state and the form owner apply to each checkbox.
A disabled field omits the marker. Individual disabled choices stay
visible and contribute no values on submission. When you need to keep
previously selected disabled choices, merge them on the server or disable
the whole group. Its marker is omitted only when the field is disabled.

Reserve the empty value for the marker. An empty choice or setting
`required: true` on a checkbox group returns `InvalidField`. A native
required attribute on every checkbox would require **all** choices.
Validate any group minimum and allowed values on the server. Supply
nonempty, distinct values and include an explanation in the hint.

To use the same protocol on an ordinary `multiple_select` or
`multiple_select_items`, put the marker immediately before the control.

```blood
let marker = field.selection_marker()?
let menu = field.multiple_select(choices, saved)?
let picker = html.strict"$marker$menu"?
```

Existing selects still send only selected options. Use
[controller selection](../controller/README.md#read-a-marked-selection)
for the explicit form protocol. The [native checks](choices_tests.blood)
cover detached and disabled groups.

The [delivery preferences page](../../tests/testkit/preferences.blood)
edits two lists in one encrypted session. The checkboxes sit outside
their form. The days menu lives inside a different form with its own
marker. Each save changes just one list. The [browser test](../../tests/testkit/browser.mjs)
checks the order and values of the actual POST, follows the 303 back to
the page and clears both groups with page JavaScript disabled. Run
`python3 tests/testkit/compare.py --browser` with the
[browser form test setup](../routes/FORM_METHODS.md).

## Choose multiple files

Use a multipart POST with a [file field](forms.blood). Like the
[Phoenix upload form](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/howto/file_uploads.md#L25-L93),
the label and submitted name come from the same component. The field
uses the [bracket convention](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex#L184-L198)
for several files from one native chooser.

```blood
let config = views.Form {
    id: "receipt", action: "/quote/proofs", method: .Post,
    multipart: true, csrf: state.csrf(),
}
let parcel = config.path("parcel")?
let field = views.Field {
    path: parcel.child("proofs")?, label: "Proofs",
    rest: views.Globals { attrs: [("accept", "image/*,application/pdf")] },
}
let input = field.multiple_files()?
let form = views.form(config, html.strict"$input<button type=\"submit\">Check proofs</button>"?)?
```

`multiple_files()` renders one file control named `parcel[proofs][]` with
the `multiple` attribute. `input(.File)` keeps its singular name.
Neither repopulates values after validation. Both preserve required and
disabled state, errors and explicit form ownership. The multiple control
accepts `accept`, `capture`, `autofocus` and checked global attributes.
Browser hints do not enforce type, number or size on the server.

On the server [read the group](../controller/README.md#read-one-file-control)
using `parts.file_list("parcel[proofs]")?`. Check the session token and
apply limits to the HTTP body, the number of file parts and each file.
A named zero-byte file and a chooser with no selection are different.

## Local dates and times

The `.DatetimeLocal` input still accepts any text the application supplies.
Use [minute values](calendar.blood) for a civil clock such as a pickup
desk's opening times. The format matches
[Phoenix.HTML.Form.normalize_value](https://github.com/phoenixframework/phoenix_html/blob/v4.4.0/lib/phoenix_html/form.ex#L239-L262).
A submitted value carries no time zone or offset. Tell the visitor which
clock the form uses.

```blood
let start = views.parse_local_minute("2028-02-29T09:07")?
let finish = views.parse_local_minute("2028-02-29T11:07")?
let hours = views.MinuteWindow.new(start, finish, 15)?
let input = views.Field {
    path: views.Path.root("arrival")?, label: "Pickup time at the depot",
    required: true, value: views.format_local_minute(start)?, rest: hours.attributes(),
}.input(.DatetimeLocal)?
```

`format_local_minute` omits seconds and fractions in the initial value.
`parse_local_minute` requires exactly `YYYY-MM-DDTHH:MM` with a real date
in years 0001 through 9999, including leap days. A blank, an offset or
seconds fail with `std.Malformed`. Handle an optional blank separately.

`MinuteWindow.new` takes whole-minute bounds and a positive step in minutes.
It rejects reversed bounds, sub-minute values and zero steps. The first
bound anchors the sequence. The last bound is inclusive if it lands on
the sequence. The window can cross midnight. Its `attributes()` emits
`min`, `max` and HTML's step in seconds. A 15-minute step becomes 900.

On submission, decode exactly one field and call `hours.contains` on its
parsed value. The [HTML control](https://html.spec.whatwg.org/multipage/input.html#local-date-and-time-state-(type=datetime-local))
helps users choose a valid time. Recheck on the server for every request.
This example accepts 10:37 and rejects 10:30. The application still
resolves time zones, handles skipped or repeated times at daylight saving
changes and checks booking availability before saving.

The [unit tests](calendar_tests.blood) cover every minute of a day and
check a zero-allocation budget for parsing, validating and formatting
one choice. Rendering HTML and decoding the request are separate costs.
The [pickup example](../../tests/testkit/pickup.blood) checks a proposed
time without creating a booking. Run `python3 tests/testkit/compare.py --browser`
with the [Chromium setup](../routes/FORM_METHODS.md) to try the same
depot schedule in two browser time zones.

## Interactive form state

`FormState` is optional presentation state for interactive validation. Pass explicitly allowed paths and a bounded form snapshot to `read`. It records all matching values in order, including repeated array controls. Omitted controls lose previously submitted values. Exclude passwords, tokens and any data the page should never keep.

Pass the active path to `touch` after a field interaction. `bind(field)` applies the last submitted text value and hides validation messages until that control was touched. An empty string replaces the default. A missing value keeps the caller's default. `submit()` reveals all errors, `values(path)` returns all selections and `reset()` clears the values and interaction state. Supply validated messages from the application's domain layer. This helper does no casting, authorization or persistence. Fields compare by value, including their visible errors and attributes. A bound field can serve as a complete input to a stateful component.

Use `path.fields_for(rows, draw)` for repeated nested children. Give each child a stable numeric key and a typed value. The slot receives a nested path, the child and its display index. Keys survive reordering. Duplicate keys fail before the first slot is rendered. See [form state tests](form_state_tests.blood).

### Retain a rejected selection

A scalar binding uses the last submitted value. For a
[marked checkbox group or multi-select](#save-several-choices-or-clear-them-all),
use `bind_selection` to keep every submitted choice on a validation
error. Like [Phoenix's field-backed input](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex#L192-L200),
the binding combines a draft and the field's feedback.

```blood
let draft = views.FormState.new()
draft.read_change([field.path.clone()], pairs)
let (shown, active) = draft.bind_selection(move field, saved)?
let boxes = shown.checkboxes(options, active)?
```

The returned field has the same error visibility as `bind` and keeps
its scalar `value` unchanged. The second result borrows from `saved`
when the field is absent and from the snapshot when present. A marker
alone clears the selection. A nonempty first value or a second blank
fails with `InvalidField`. The value reader preserves duplicates.
Render the result before changing the snapshot. Binding itself has a
zero-allocation budget. Reading a snapshot and rendering allocate separately.

Validate the original request before any write. Presentation state
normalizes trailing `[]` and records only the requested names. It
cannot reject all conflicting input shapes. In the
[preferences handler](../../tests/testkit/preferences.blood) the
[controller](../controller/README.md#read-a-marked-selection) checks
the submitted shape. An excessive selection renders a 422 page using
the draft, with no cookie update. Correct it and the next save returns
a 303 to the saved choices.

### Untouched inputs on change

Use `read_change` for a complete form snapshot from the [LiveView 1.2 serializer](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts). It replaces the previous values and submission status. It derives touch state from the current fields and their `_unused_` markers, as in [Phoenix.Component.used_input?/1](https://hexdocs.pm/phoenix_live_view/1.2.0/Phoenix.Component.html#used_input?/1). Missing or marked controls remain untouched. For example, `survey[sites][7][_unused_tags][]` belongs to `survey[sites][7][tags][]`. Marker names are reserved. They never contribute values. `Path.unused_name()` returns the corresponding marker without the optional array suffix.

```blood
let group = views.Path.root("survey")?
let site = group.child("site")?
let recorder = group.child("recorder")?
let state = views.FormState.new()
state.read_change([site.clone(), recorder.clone()], [
    ("survey[site]", "Reef"), ("survey[_unused_recorder]", ""), ("survey[recorder]", ""),
])
assert state.used(group) && state.touched(site) && !state.touched(recorder)
assert state.value(site) == .Some("Reef")
```

Use `touched(path)` for one control and `used(path)` for that control or any permitted descendant. `value(path)` returns the last value and `values(path)` keeps all occurrences in order. Call `submit()` after reading a final snapshot to show all messages. These hints only control presentation. The [survey example](../../examples/pulse/phoenix/notes.blood) verifies the form token, sequence, uniqueness and actual values before accepting a save. It uses the same validation in a regular POST and a connected event.

## Round-trip nested edits

`Path.inputs_for` adds a hidden `[_order][]` marker before every child rendered by `fields_for`. For parents with special placement rules, such as a table, put `path.row_marker(key)?` inside one cell instead. A row with key 37 keeps names like `books[37][title]` and IDs like `f-books-37-title` across moves. Move its hidden marker together with its controls.

On submission, pass `path.read_for` the server's complete list of editable keys, field rules and bounded decoded pairs. It returns `NestedRow` values in marker order. A changed order is a request from the browser. The application decides whether to allow it. The marker sequence must be a complete permutation, with no missing, duplicate or invented IDs. The decoder checks only this namespace, so multiple groups can share a form. Reject unsupported top-level fields separately.

```blood
fn edited_titles(
    allowed: [u64], pairs: [(str, str)],
) -> Vec<(u64, str)> fails { views.Error, views.NestedError } {
    let path = views.Path.root("books")?
    let rows = path.read_for(allowed, [views.FieldRule { name: "title" }], pairs)?
    let result: Vec<(u64, str)> = []
    for row in rows { result.push((row.key, row.require("title")?)) }
    result
}
```

| FieldValues | Accepted submission | Read it with |
| --- | --- | --- |
| `Single` (default) | One pair, including an explicit empty string | `require` |
| `Optional` | Zero or one pair | `optional` |
| `Many` | Zero or more pairs with the `[]` suffix | `all` |
| `FieldRule.selection("care")` | A marked `Many` group. Zero pairs, or one leading blank followed by nonempty choices | `submitted` and `all` |
| `Checkbox { on, off }` | A hidden fallback followed by the checked value when selected | `require` for the final value |

Exclude disabled controls from the required rules because browsers omit them. The decoder rejects undeclared fields in the selected group and ambiguous scalar submissions. It does no persistence, casting or authorization. Limit the number of editable rows and configured fields as well as incoming pair count and body size. The decoder indexes the allowed row keys once and matches submitted names against a sorted list of declared field suffixes. The same list supports binary search when reading a row. The decoder reorders validated row positions in place, then checks for missing controls in submission order.

The [40-row draft](../../bench/layers/views_nested.blood) has two text
controls and a checkbox per row, with 20 boxes checked. On Blood 0.0.23,
sharing indexes and keeping the first value inline cut allocations from
362 to 79 and bytes from 75,440 to 25,392. On Blood 0.0.25, reordering in
place and keeping both checkbox values inline reduced this to 48 and
17,536 bytes in 21 samples.

Copying the new marker flag with each field rule increased that figure
to 17,664 bytes. Sorting field positions instead keeps both the decoder
and the version that reads every final field at 48 allocations and 17,304
bytes per submission. These five-sample checks used the same 40-row
fixture on Blood 0.0.25. Shared CPU load made timing comparisons
inconclusive. Rerun `blood bench bench/layers -k views_nested --json`.

Use [marked selections in a row](ROW_EDITS.md#keep-a-separate-list-on-every-row)
to save several choices or remove them all without clearing a field
the user never edited. Both `read_for` and `read_edit` accept the rule.

[Decoder tests](nested_tests.blood) exercise malformed submissions and nested namespaces. Compare [inputs_for](https://hexdocs.pm/phoenix_live_view/1.2.0/Phoenix.Component.html#inputs_for/1) and [Phoenix.HTML.Form](https://hexdocs.pm/phoenix_html/4.4.0/Phoenix.HTML.Form.html). Here the application already owns the stable row keys and explicitly declares accepted field shapes.

### Add, move or remove rows

Use [named row actions](ROW_EDITS.md) when the set can change.
`path.row_button(.Append, "Add row")` submits one explicit operation.
`path.read_edit` checks all the existing keys and controls before
applying it. The application chooses the new key, bounds, ordering
permissions and save behavior. Structural edits can preserve incomplete
drafts without requiring JavaScript. The fixed-set reader remains strict.

## Mix individual choices, groups and separators

Use `field.select(choices, groups)` when every individual choice can come
first. For a group between two individual options, prepare one ordered
list of [select entries](select_items.blood). Both controls use the
field's name, label, hint, validation links and selected value.

```blood
let air = views.option("express", "Express").with_attrs(views.Globals {
    attrs: [("data-zone", "Air"), ("title", "Delivered the next day")],
})?
let services: Vec<views.SelectItem> = [
    .Option(views.option("ground", "Ground")),
    .Group(views.SelectGroup { label: "Air", options: [
        air, views.option("sample", "Sample", true),
    ] }),
    .Separator,
    .Option(views.option("pickup", "Collect locally")),
]
let field = views.Field {
    path: views.Path.root("service")?, label: "Delivery service", value: "ground",
}
let menu = field.select_items(services)?
```

For a multiple select, replace the last line with
`let menu = field.multiple_select_items(services, ["ground", "pickup"])?`.
The second argument supplies the entire selection. An empty list clears
it. The browser sends a `service[]` pair per selection. Disabled choices
and disabled groups can still be forged by a client. Check submitted
values against current availability and reject duplicates where required.

The third argument to `views.option` disables a choice when true.
Call `choice.option()` to convert an existing `Choice`. Option metadata
is checked by `with_attrs` when the list is prepared. Calling it again
replaces the previous extras. Use it for globals, including data and
accessibility attributes. An option owns its value, label, selected and
disabled states. Labels are escaped as text. The same prepared list may
be reused with different fields and selected values.

Compare [Phoenix.HTML.Form.options_for_select](https://github.com/phoenixframework/phoenix_html/blob/v4.4.0/lib/phoenix_html/form.ex#L282-L405).
Each `.Separator` emits a decorative `<hr>`. Use a labeled `.Group` when
the distinction matters to users. A group holds only options. All
entries render inside a strict `select` context. Arbitrary element names
and unclassified HTML fragments are unsupported.

The [delivery comparison](../../tests/testkit/delivery.blood) reads prices
from the same tariff settings as the API. It renders a disabled sample
option for parcels over two units. The [request tests](../../tests/testkit/delivery_tests.blood)
check a forged choice and the [browser test](../../tests/testkit/browser.mjs)
compares three services in a single GET. Run the
[postage fixture](../testkit/endpoint/README.md#submit-the-editors-forms-to-the-actual-write-routes)
for both checks.

## Extend or replace a control

- Use `Path.root("book")?.child("chapters")?.at(2).child("title")?` to generate `book[chapters][2][title]`. Each part accepts ASCII letters, digits and underscores. Brackets and hyphens belong to the encoding. Root the path in a unique name when displaying independent instances on one page.
- `Field` accepts explicit text, validation messages, hints, required and disabled flags. Decide when to display errors before calling the renderer. Password and file inputs never echo the field value. Hidden controls are always visible to the browser.
- The select and radio components use the same `Choice` values. Pass optional `ChoiceGroup` values to `select` or `multiple_select` after the existing arguments. Flat options appear first, so a choice with an empty value can act as a prompt before the groups. For multiple selection pass the selected strings explicitly and read repeated `name[]` pairs. An unchecked checkbox submits no pair unless the application passes an explicit fallback. That mode emits the hidden value first. [Validate and collapse the pair](../controller/README.md#read-a-hidden-checkbox-fallback) on just this field.
- For a custom input, call `field.wrap(control)?` to render its label, hint and errors. A completely custom control can read `path.id()` and `path.name()` directly.
- `views.table<T>` takes a row slot receiving a typed row and its index. Return cells such as `html.strict"<td>$label</td>"?`. The table owns headers, caption, row wrappers and the empty-state slot.

Run `blood test pkg/views` and `blood bench bench/layers -k views_`. The [nested form benchmark](../../bench/layers/views_nested.blood) reads a 40-row draft. See [component tests](components_tests.blood) and [form tests](forms_tests.blood) for executable examples. The API follows the [Phoenix component and layout model](https://github.com/phoenixframework/phoenix/blob/v1.8.19/guides/components.md) using ordinary Blood functions.
