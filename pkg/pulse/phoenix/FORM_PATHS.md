# The changed field in a connected form

Use [`FormEvents.read_path`](form_path.blood) to recognize a nested input or a command that explicitly supplies a list of field names. Use [`FormEvents.read`](form_post.blood) when the exact control name matters. Both check the event type, declared action and component before returning a phase and a borrowed URL-encoded body. They work without a specific HTML renderer, controller or storage layer.

```blood
let fields = phxview.FormEvents {
    change: "check-notes", submit: "save-notes", recovery: .Event("restore-notes"),
}
let post = fields.read_path(event)?
let site_changed = post.phase == .Change && post.path == ["survey", "site"]
```

For a component form, pass the current region key as the second argument. For example, a form with `target_id: "desk-editor"` in the editor component of the desk view would use `fields.read_path(event, "editor")`. The region key is separate from the keys in `post.path`. See the [survey handler](../../../examples/pulse/phoenix/weather.blood) for a complete consumer.

## What the reader returns

[LiveSocket](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1822-L1879) sends the changed input name in `meta._target`. An explicit `JS.push` value can replace that name with an array. As in [LiveView's channel](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/channel.ex#L805-L835), a string target is decoded once as a form name. A list already contains the literal keys.

| `meta._target` | `read_path` gives `post.path` | `read` gives `post.field` |
| --- | --- | --- |
| Absent | `[]` | `.None` |
| `""` | `[]` | `.Some("")` |
| `"undefined"` on an unnamed reset | `["undefined"]` | `.Some("undefined")` |
| `"survey[site]"` | `["survey", "site"]` | `.Some("survey[site]")` |
| `"trip[rows][07][tags][]"` | `["trip", "rows", "07", "tags"]` | `.Some("trip[rows][07][tags][]")` |
| `"items[][label]"` | `["items", "label"]` | `.Some("items[][label]")` |
| `"a+b%5B%2B%5D"` | `["a b", "+"]` | `.Some("a+b%5B%2B%5D")` |
| `["a+b", "x[y]"]` | `["a+b", "x[y]"]` | `.InvalidMessage` |

The path owns the keys. The flat reader borrows the name. A submit or recovery declaration always wins over the supplied field. A field named `_target` in the body remains ordinary submitted data. The adapter never merges metadata into the body, so limits, duplicate controls, unused markers and application-owned field checks still apply.

## Grouped controls

For repeated checkboxes with a hidden empty marker, clearing the selection still sends one `parcel[tags][]=` pair. Selecting two sends the marker and both checked values in document order. In either case `post.path` is `["parcel", "tags"]`. Only the body can distinguish those choices. The [native test](form_path_tests.blood) compares a connected change with a native submission of the same form.

An external multiple file input named `parcel[proofs][]` gives the path `["parcel", "proofs"]`. Each proposed upload retains the full field name in [`UploadEntry.field()`](file_validation.blood). The [native test](form_path_tests.blood) exercises this through a separate form and two files. On native HTTP, [`file_list("parcel[proofs]")`](../../controller/file_list.blood) selects that exact multiple control from the multipart body.

The change path omits empty brackets. A single and a multiple control can produce the same path. Validate the original control, allowed files, upload owner, session, token and application revision separately. Use a server-chosen selector when retrieving files. Do not derive a storage location or write permission from a target.

## Bounds

A string can use up to 256 decoded bytes and sixteen bracket pairs after the root. Empty pairs count toward that depth. An encoded string is checked against a 768-byte ceiling before decoding. A list can supply a root and sixteen further nonempty strings, totaling at most 256 bytes. Exceeding a bound fails with `.CounterLimit`.

The adapter accepts a single unambiguous name. Unbalanced brackets, missing roots, raw `&` or `=` separators, malformed escapes, ASCII controls, non-string list members and other target types fail with `.InvalidMessage`. Explicit list entries keep literal punctuation. The [tests](form_path_tests.blood) exercise each boundary and check both reader contracts.

For `survey[site]` the flat reader borrowed the name without allocating. The path reader used one 104-byte allocation for its two keys. The [paired comparison](../../../bench/replay/PATHS.md) measures the field check separately from parsing the form body.
