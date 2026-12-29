# Preview and save from the same form

The [Phoenix button component](https://github.com/phoenixframework/phoenix/blob/v1.8.19/installer/templates/phx_web/components/core_components.ex.eex#L90-L125)
supports native button names and values. A browser submits the clicked
button with its form controls. Blood Eagle can use the same declaration
to render those buttons and recover the chosen application action. No
JavaScript or request decoding dependency is required.

## Declare the buttons

This example uses a typed action, so the controller never dispatches a
method by interpreting arbitrary request text. The wire value is a
stable protocol choice and the label can be translated.

```blood
@derive(Copy, Eq, Show)
enum Edit { Save, Preview, Publish }

fn options(form: views.Form, publishing: bool)
    -> views.Submitters<Edit> fails { views.Error, views.SubmitError } {
    form.detached_path("intent")?.submitters<Edit>([
        views.Submitter { value: "save", label: "Save", action: .Save },
        views.Submitter { value: "preview", label: "Preview", action: .Preview, validate: false },
        views.Submitter { value: "publish", label: "Publish", action: .Publish, disabled: !publishing },
    ])?
}
```

Use `form.path("intent")` for ordinary buttons inside a form. This
example puts the buttons in an editor footer. The form has a unique
`id` and each button carries that ID in its `form` attribute.
Only use `validate: false` for actions such as previewing a draft.
It skips the browser's built-in constraints. The application still
validates every field it uses.

```blood
fn editor(token: str, publishing: bool)
    -> html.Html fails { views.Error, views.SubmitError, html.Error } {
    let form = views.Form { action: "/edit", method: .Post, id: "editor", csrf: token.clone() }
    let buttons = options(form, publishing)?
    let name = views.Field { path: form.path("title")?, label: "Title", required: true }
    let body = views.form(form, name.input(.Text)?)?
    html.strict"$body<footer>${buttons.controls()}</footer>"?
}
```

`controls()` borrows the complete button group. Its values must be
unique, nonempty and free of line breaks and NUL. Duplicate
declarations and conflicts with `_csrf_token`, `_method`, `_format`
or `_unused_` markers fail before any buttons render. Additional
[global attributes](README.md#forwarding-attributes) cannot replace the
submit name, action, owner, value, validation setting or disabled state.
If a button has an ID, keep it distinct from its detached owner and
other buttons in the group. The application owns IDs in the rest of
the document.
Use a separate [action link](README.md#link-to-an-action-without-a-script)
for a write that should send only its own form and token.

## Select a submitted action

Pass one bounded source of decoded text fields to `selected`. For an
editor that writes data, check the method, session and anti-forgery
token, reject unexpected files, then use the form body. A query
parameter cannot override the pressed button if it is never mixed into
that body. For a GET filter form, use its query alone.

```blood
test "a disabled choice and two submitters both fail validation" {
    let form = views.Form { action: "/edit", method: .Post, id: "editor" }
    let buttons = options(form, false)?
    let draft = buttons.selected([("title", ""), ("intent", "preview")])?
    assert draft is .Some(.Preview)
    assert (try buttons.selected([("intent", "publish")])) is .Err(.Disabled)
    assert (try buttons.selected([("intent", "save"), ("intent", "preview")])) is .Err(.RepeatedControl)
    assert buttons.selected([("title", "Example")])?.is_none()
}
```

The return value borrows the action from the declaration. An absent
control returns `.None`. The application decides whether a client that
omitted the submitter has a valid default. A duplicate name, an
unexpected list or nested value, an unknown value or a disabled
choice returns a `views.SubmitError`.

Use options built for the current request whenever the choices depend
on the user or the record. A cached group is appropriate for a stable
set of buttons shared by all callers. The server remains responsible
for authorization, form limits, file fields and domain validation.

## A script-free browser example

The [postage application](../../tests/testkit/preferences.blood)
prepares buttons for its **Delivery updates** form before listening.
Both choices enforce the same maximum of two enabled updates.

| Click | Result |
| --- | --- |
| Preview updates | Display the selected settings with HTTP 200. Store nothing. |
| Save updates | Commit the selected settings in the encrypted session and redirect with HTTP 303. |
| Either button with three updates | Return HTTP 422 with the three selected checkboxes and an error. The previous settings remain saved. |

Run `python3 tests/testkit/compare.py --browser` with the
[listener test dependencies](../testkit/endpoint/README.md). The
Chromium check runs with JavaScript disabled. It inspects each
successful control, checks a second tab for the saved state after a
preview and submits from the original tab to save. The two-worker
listener handles preview, duplicate button and save requests from
twelve independent cookie jars. Save remains the default for clients
that originally sent no button with the updates form.

## Measure the controls

Run `python3 tests/testkit/allocations.py HEAD --submitters` from the
checkout. The [independent consumer](../../tests/testkit/bench/submitters.blood)
uses only Blood’s HTML library and views, with no capability grants.
It also compiles and runs this guide’s example and validation test.

| Operation | Heap allocations | Bytes |
| --- | ---: | ---: |
| Prepare three detached buttons | 7 | 1,176 |
| Insert a prepared group into the page | 3 | 848 |
| Read Preview from six fields | 0 | 0 |
| Decline a disabled action from six fields | 0 | 0 |

The preparation case measures creation of the buttons and their typed
index. The page case includes the surrounding `aside`. Reading either
choice borrows an already decoded form body and a prepared group.
Writing the three buttons into one buffer replaces an intermediate
fragment per control. The earlier implementation used 14 allocations
and 2,288 bytes to prepare the same choices.

These are warm allocation counts over five samples on x86-64 Linux
with Blood 0.0.25. HTTP parsing and session storage are separate.
