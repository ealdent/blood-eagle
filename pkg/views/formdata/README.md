# Bind validation to a form

Use `formdata` when an operation returns [changes](../../changes/) and your page uses [views](../). Supply a field with the path, label, default and display choices your application owns. The adapter returns a `views.Field` ready for a standard input, a custom component or interactive validation. Neither the validator nor the renderer requires the adapter.

## A single field

```blood
let values = changes.cast([("title", "")], ["title"])
values.require(["title"])
let title = views.Field {
    path: views.Path.root("book")?.child("title")?,
    label: "Title", value: "Earlier", required: true,
}
let bound = formdata.bind(move title, values, "title")
assert bound.value.is_empty()
assert bound.errors == ["This field is required."]
let control = bound.input(.Text)?
```

The control submits `book[title]`. Its validator used the flat key `title`, so the call supplies that key explicitly. Without a key, the adapter matches the complete field name. IDs never participate in lookup.

- `bind(field, changeset, key)` uses the current value, including a normalized value or an explicit blank. An absent value preserves the field default. For a partial edit, pass `edit.values`.
- `issues(field, errors, key)` leaves the value alone. Use it after validation returned a list of issues and the page still has the original input. The [single editor](../../../examples/library/pages.blood) chooses how to display duplicate values. The [batch editor](../../../examples/library/batch_form.blood) omits the key to match `books[17][year]` after a row moves.
- Both append matching messages in validator order to any existing field messages. Start each render with the original field. Unrelated, group and form errors remain available to the application. Each call scans the supplied issues once.

## Choose the message and control

Use `bind_with` or `issues_with` for a translation or other application-specific wording. The callback sees only matching issues. Return plain text. Standard field renderers escape it when generating HTML.

```blood
let displayed = formdata.issues_with(move field, errors, { issue =>
    if issue.code == "required" { "Enter a book title." } else { issue.message.clone() }
}, "title")
let area = displayed.textarea(4)?
```

To share native required, length and integer bounds with server validation, pass a declared rule to the [optional validation helpers](VALIDATIONS.md). Existing binding calls leave these choices to the application.

Keep control kind, required state and length constraints explicit. For example, the [changeset length check](../../changes/changes.blood) counts Unicode scalar values, while [HTML `maxlength`](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/maxlength) counts UTF-16 code units. Choose only public, application-owned field names. A trusted `put` may add values outside a cast allowlist. Skip value binding for secret data and use `issues` on a blank field when only feedback is needed.

## Pulse drafts

For a Pulse change, apply [form state](../README.md#interactive-form-state) last. A present draft takes precedence over the normalized value, even when empty. An untouched field hides messages until submission.

```blood
let state = views.FormState.new()
state.read_change([field.path.clone()], pairs)
let shown = state.bind(formdata.bind(move field, values, "title"))
```

Use one state per form, read a bounded snapshot of explicitly permitted controls and call `submit()` after reading a final submission. Validate writes independently. None of these functions sends events, decodes requests or changes the validation result.

## Install and verify

Use the same Blood Eagle Git revision for every package. Declare the packages you call directly. In a workspace, the [library manifest](../../../examples/library/package.blood) shows local dependencies. For an external consumer use the [Git dependency format](../../../docs/using-blood-eagle.md#choose-the-packages) with the following names and paths.

| Package | Git path | Capabilities |
| --- | --- | --- |
| `formdata` | `pkg/views/formdata` | `[]` |
| `views` | `pkg/views` | `[]` |
| `changes` | `pkg/changes` | `[]` |

Add `html` from `.Blood` with `caps: []` for direct HTML calls. Run `blood test pkg/views/formdata` and, after committing, `python3 tests/docs/packages.py` to build the [external consumer](../../../tests/docs/packages.py).

Compare [Phoenix.HTML.FormField construction](https://github.com/phoenixframework/phoenix_html/blob/v4.3.0/lib/phoenix_html/form.ex#L107-L129) and [Phoenix.Component.used_input?](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_component.ex#L1690-L1756).
