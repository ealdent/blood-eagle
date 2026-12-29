# Edit a variable number of form rows

A shipment begins with one parcel. The user can add another parcel, move
it up or down and remove the original. On each edit the application must
preserve every remaining draft, even if some fields are still blank.
Only Save should run the final quantity checks.

[Phoenix.HTML.FormData](https://github.com/phoenixframework/phoenix_html/blob/v4.4.0/lib/phoenix_html/form_data.ex#L117-L173)
supports collections of nested inputs, including prepended and appended
entries. [Phoenix.Component](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_component.ex#L2588-L2674)
shows how named buttons can add or remove rows. Blood Eagle uses ordinary
HTML submitters and stable numeric keys. The framework needs no script,
HTTP package or persistence layer for these operations.

## Render one submitter per operation

Use the same parent `Path` for every action on a group. Put Save first
so an implicit submit from a text field chooses a nonstructural action.

```blood
let group = config.path("boxes")?
let save = group.row_button(.Save, "Use total")?
let fields = group.inputs_for<str>(rows, { path, units, i =>
    let key = rows[i].0
    let field = views.Field {
        path: path.child("units")?, label: "Units in parcel $key",
        value: units.clone(), required: true,
    }
    let input = field.input(.Text)?
    let remove = if rows.len() > 1 {
        group.row_button(.Drop(key), "Remove parcel $key")?
    } else { html.Html.empty() }
    html.strict"$input$remove"?
})?
let add = if rows.len() < 4 { group.row_button(.Append, "Add parcel")? }
    else { html.Html.empty() }
let page = views.form(config, html.strict"$save$fields$add"?)?
```

Here `config` is a `views.Form` with a POST action and a forgery token.
`rows` contains one `(u64, str)` pair per displayed parcel. An edit button
includes `formnovalidate` so the user can build an incomplete draft. The
browser still applies its constraints to Save. Set optional button globals
with `views.Globals`. The component owns the submission attributes.
For custom controls, use `group.row_action_name()` and `action.value()`.
Keep the hidden `[_order][]` markers emitted by `inputs_for`.

## Check one complete submission

Verify the session, forgery token, current ownership and revision before
applying an edit. Supply a bounded list of body pairs. For example,
`controller.form_data(req, limits)?.fields.pairs` preserves repeated
values. Handle other fields and reject unknown groups at the caller.
Never derive the allowed keys from a submitted marker list.

```blood
let policy = views.RowPolicy {
    min_rows: 1, max_rows: 4, next_key: .Some(next_key),
    allow_drop: true, order: .Buttons,
}
let changes = group.read_edit(keys, [views.FieldRule { name: "units" }], pairs, policy)?
let draft: Vec<(u64, str)> = []
for row in changes.rows {
    let units = if changes.inserted == .Some(row.key) { "" }
        else { row.require("units")? }
    draft.push((row.key, units))
}
```

The new row in `changes.rows` has a stable key and path, with no submitted
values. Give it application defaults. Issue a new unique key for the next
insert. Only `.Save` requests a final save. Validate all domain rules
before persisting. The renderer and decoder do not authorize writes,
manage revisions, remove records or allocate IDs.

| Submitted action | Effect after checking the original controls |
| --- | --- |
| `.Save` | Preserve all posted rows for final validation. |
| `.Prepend`, `.Append` | Insert the server's optional `next_key` at the front or back. |
| `.Drop(key)` | Remove exactly one known row if `allow_drop` is enabled. |
| `.Earlier(key)`, `.Later(key)` | Move one row by one position within bounds. |

`max_rows` is required. By default the minimum is zero and all structural
edits are disabled. Setting `next_key` enables insertion. Each policy
specifies how to treat existing hidden markers.

- `.Fixed` requires the original server order and disallows moves.
- `.Buttons` requires the same marker order, then permits a move by one
  position. Send the resulting order back as the next server snapshot.
- `.Markers` accepts an entire permutation, for example from a drag
  interaction. Any selected button applies after this reorder.

Exactly one `boxes[_edit]` value must select the operation. The decoder
rejects omissions, repeated or malformed actions, unknown keys, out-of-range
moves and edits across either row bound. It checks every original row,
including any row about to be dropped. `RowError.Fields` wraps the regular
`NestedError` for missing, duplicated or unexpected controls. Omission
cannot silently delete a child. With `min_rows: 0` an explicit drop may
remove the last child. The next form can post Save or Add with no markers.

Use [`read_for`](README.md#round-trip-nested-edits) for fixed sets. It still
rejects edit controls. Both readers share the same field rules, checkbox
semantics and stable row validation. `read_edit` also scans for the submitted
button and validates the resulting operation before returning the draft.

## Keep a separate list on every row

The [shipment editor](../../tests/testkit/parcels.blood) records
handling notes for individual parcels. Adding a row, moving a parcel
and removing its neighbour should all preserve those notes.

Render [marked choices](README.md#save-several-choices-or-clear-them-all)
from the row path. A multiple select gets one hidden marker immediately
before it. A checkbox group supplies its own marker.

```blood
let care = views.Field {
    path: row_path.child("care")?, label: "Handling for parcel $key",
}
let marker = care.selection_marker()?
let menu = care.multiple_select(handling, selected)?
let picker = html.strict"$marker$menu"?
```

Declare `views.FieldRule.selection("care")` alongside the scalar
rules. This is shorthand for `values: .Many, marked: true`. Read
the result after checking the structural edit.

| Values received for `boxes[4][care][]` | `row.submitted("care")` | `row.all("care")` |
| --- | --- | --- |
| No pair | `false` | `[]` |
| A single empty string | `true` | `[]` |
| Empty string, `fragile`, `upright` | `true` | `["fragile", "upright"]` |

The draft chooses defaults for an inserted key. On an existing row,
absence retains its previous list and a marker alone clears it.
The marker is consumed during decoding. A value before the marker
fails with `Missing` and a second blank fails with `Duplicate`.
These checks run before a row can be removed. A marked scalar rule
fails with `InvalidRule`. Ordinary `Many` fields still preserve every
value, including blanks. Repeated nonempty choices survive in order.
Check permitted values and duplicates before replacing a saved list.

The [nested selection tests](selection_rows_tests.blood) cover fixed
sets, structural edits and malformed markers on a dropped row.

## Run a complete browser submission

The [postage editor](../../tests/testkit/parcels.blood) starts at
`/quote/edit`. Follow **Split a shipment** to open `/quote/parcels`.
Its worker verifies a token and checks the revision against an encrypted
cookie scoped to `/quote`. The cookie holds one to four parcel drafts.
This route and its form reader accept at most 1,536 body bytes and the
reader accepts 24 fields. Four parcels with two notes each submit 23
pairs including the hidden controls. Notes stay in the draft and do
not affect the price. Each successful edit redirects to a fresh GET. An
invalid total returns the submitted draft with status 422. A successful
Save updates the estimate and redirects back to the editor.

The [native cases](../../tests/testkit/parcels_tests.blood) post stale
and malformed input. The [Chromium test](../../tests/testkit/browser.mjs)
adds a blank row, checks that a move preserves control IDs and notes,
clears one selection, drops a parcel, inserts another, corrects an error
and presses Enter to save the quote. Reopening the editor verifies both
the clear and the retained notes.
Run `python3 tests/testkit/compare.py --browser` with the
[browser prerequisites](../testkit/endpoint/README.md#submit-the-editors-forms-to-the-actual-write-routes).
The test disables JavaScript in the page.

The cookie revision detects a stale form paired with the newest cookie.
An old cookie and its matching form can still be replayed. Concurrent
updates to this draft can overwrite one another. This loopback example
only computes a quote. For durable writes check authorization, row keys
and the revision against current server data in one transaction.
