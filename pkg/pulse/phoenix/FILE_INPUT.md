# File uploads

[FileInput](file_input.blood) connects a single root-level file control to the stock LiveView upload channel. Files are optional. Ordinary `Projection.read` continues to refuse nonempty upload metadata. Use one `FileInput` per control and a [bounded pulse.Uploads](../uploads.blood) policy with `files: 1`. Transfer state belongs to the owner. Only the small, public `FileState` belongs in the rendered model. The join ticket and file bytes do not belong in a frame.

For several different fields in one save, use [FormFiles](FORM_FILES.md) with a shared byte budget.

### Render a control

Create `FileInput.new(root_id, "sightings", limits)`. The reference is a unique application ID, separate from the root ID. Borrow `input.state()` and call `attrs()` for the ID, stock hook and current active, preflighted and finished references. For automatic uploads call `attrs(true)` and tell users the file transfers immediately on selection. In both modes the application must explicitly consume the completed data. The application controls labels, form tokens, accepted types and the multipart endpoint. The multiple-file [Field log form](../../../examples/pulse/phoenix/imports.blood) uses [FileSet](FILE_SET.md) and also handles browsers with scripting disabled.

```blood
let limits = pulse.UploadLimits {
    file_types: [pulse.UploadType { media: "text/plain", extensions: [".txt"] }],
}
let input = phxview.FileInput.new(root_id, "sightings", limits.clone())?
let field = input.state().attrs_for(limits)?
let picker = html.strict"""
    <label for="sightings">Import a list</label>
    <input type="file" name="sightings" $field>
    """?
```

Use `attrs_for(limits, automatic)` to add the [picker's accept hint](../README.md#share-a-file-picker-policy). Pass the same limits used to open the control and omit any manual `accept` attribute. The ordinary `attrs(automatic)` still leaves that attribute to your application. Even if an extension matched, the preflight must repeat the exact original media string, including an empty one.

Place the control in a form with `phx-change` and `phx-submit` handlers. Handle only the named upload event with `projection.read(message, origin, true)`. Check the root membership, form token, allowed event, available application capacity and user permissions before reserving any bytes.

Use `input.state().drop_target()` on the enclosing [drop area](FILE_SET.md#offer-a-file-drop-area) to let LiveSocket forward a dropped file to this same control.

### Preview a selected image

A [stock image preview](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_component.ex#L3380-L3423) needs two elements. Keep the original file input on the page with the ID from `attrs_for`. Render an image beside it **after** selection. For one file, `state` below is `input.state()`. For a group use each entry in `uploads.state().entries`.

```blood
let preview = if state.file is .Some(file) {
    let attrs = state.preview_attrs()?
    html.strict"""
        <img $attrs alt="Preview of ${file.name}" width="72" height="72">
        """?
} else { html.Html.empty() }
```

The [attributes](file_preview.blood) bind the picker reference and entry number to `Phoenix.LiveImgPreview`. Keep `src` unset. The [LiveSocket hook](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/hooks.ts#L286-L298) creates a local object URL from the selected browser file and releases it when the image leaves the page. Progress can change around the image without replacing it. Remove the image on cancellation, consumption or disconnection. The preview needs `blob:` in the page's `img-src` policy. It does not need a download route or an application script.

By default the ID is `phx-preview-<entry>`. To show the same file elsewhere, pass a distinct stable ID such as `state.preview_attrs("dialog-${state.entry}")?`. Include the entry in each ID. Reusing an ID for a different file can preserve the previous preview. Empty or malformed selections fail with `InvalidMessage`. A malformed ID or one matching the picker fails with `InvalidCommand`. Other page-wide ID collisions are the application's responsibility.

Use this opt-in helper only for image controls. File extensions and declared media types are hints. Validate received bytes independently. Keep a multipart action on the form to allow an ordinary submission when scripts are disabled.

### Exchange a file

1. The change event carries the file metadata. `input.select(peer, event, now_ms)` checks size, name and media policy and reserves capacity. Render its new state. A subsequent selection on the same control releases the old reservation. Explicitly cancel when the browser clears the field.
2. The parent topic receives `allow_upload`. Generate a fresh unpredictable ticket for this preflight and call `input.allow(peer, message, ticket, now_ms)`. It checks that the name, size, type and entry still match the selection. Render the updated state and reply with `grant.reply(projection_reply)`. A failed preflight can return `input.reject(projection_reply, reason)`. This reply must contain a diff and no navigation.
3. The browser joins `lvu:<entry>` on the same connection. Require the original parent membership again and call `input.join(peer, message, now_ms)`. The ticket is single-use. An entry number identifies a browser-selected transfer within that connection. It never grants access or names a storage destination.
4. For each binary `chunk`, call `input.chunk(peer, message, now_ms)` and acknowledge it. The server derives the offset from accepted bytes. A completed transfer can retire its upload channel with `channels.Action.close`. Retain the bytes for the parent form. Budget the outer channel message size for a chunk plus binary headers and allow for the long-poll encoding when sizing the HTTP body.
5. `progress` arrives on the parent topic. Pass it to `input.progress` and render the latest state. The byte count comes from the server. A percentage from the client never marks an incomplete transfer complete.
6. On form submission, validate the token and application preconditions again, then call `input.consume(peer, now_ms, callback)`. The callback receives metadata and all bytes. A successful callback releases the reservation. A failed callback leaves bytes available until retry, cancel or expiry. Validate the actual content before writing or displaying anything.

Use `input.select_with(peer, event, now_ms, validate)` for an [application validator](FILE_SET.md#validate-each-new-file). A new single selection supersedes the previous one, including when the replacement fails validation. A repeated active entry skips validation. A change of name, type or size under the same active entry number is a protocol error. The old transfer stays active. Use a fresh number for a replacement, as LiveSocket does. A rejected replacement leaves the input empty and releases the old reservation.

When a file can be replaced during delivery, use `input.progress_event(peer, message, now_ms)?` **instead of** `input.progress`. A [typed report](FILE_SET.md#handle-one-progress-event) distinguishes the browser percentage, acknowledged server bytes and a client error. A valid report for another entry on the same active input returns `.Inactive`. Acknowledge it without clearing the replacement. Once there is no active selection, a message has no owner to authenticate. The [replacement test](file_input_progress_tests.blood) covers both paths.

If validation and finalization happen separately, `input.consume_entry(peer, entry, now_ms, decide)?` accepts the browser's current entry number. The [same callback](FILE_SET.md#process-files-as-they-finish) can return `pulse.UploadDecision<T>.Postpone(value)` to keep the upload or `.Consume(value)` to release it. It verifies the peer, current entry, deadline and final progress before exposing the file. This is separate from the input's persistent reference.

### Hand off the bytes

For a [writer](../README.md#write-chunks-as-they-arrive), choose `pulse.UploadLimits { storage: .Writer }`. Use `input.write_chunk(peer, message, now_ms, write)` and `input.consume_written(peer, now_ms, commit)`. The write callback receives the browser entry, declared file metadata, offset and bytes. The commit callback receives the same entry and metadata after the final progress acknowledgement. Entry numbers are scoped to the current admission. Cleanup of external handles and staged objects belongs to the application, including replacing the active selection.

Pass monotonic milliseconds to every operation. Cancel on user request, unrecoverable errors and parent departure. Call `input.prune(now_ms)` during owner maintenance for abandoned transfers. [Field log's handlers](../../../examples/pulse/phoenix/file_events.blood) keep the same selected peer and root for each step. A new connection selects the file again. On a single-peer owner, call `input.reset()` after an authorized reconnect to discard any orphaned transfer. A multi-peer owner must cancel by the departing peer's ID. Delivery over this channel is ordered and unresumable.

The adapter follows the [LiveView upload entry](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js), [binary uploader](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/entry_uploader.js) and [built-in file hook](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/hooks.ts). Use this API for a single selected file per root-level control with bounded in-memory storage. [FileSet](FILE_SET.md) supports multiple files and component-targeted uploads. Both APIs leave external storage providers to applications.
