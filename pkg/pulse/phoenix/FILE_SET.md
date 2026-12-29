# Multiple files and component ownership

Use `FileSet` for a LiveSocket file input with the HTML `multiple` attribute. It can live at the root or target a region component. The [Field log importer](../../../examples/pulse/phoenix/imports.blood) uses one component and a three-file, 8 KiB aggregate policy. Its [event handler](../../../examples/pulse/phoenix/file_events.blood) accepts automatic selection and ordinary connected submits over WebSocket and long polling. The same form also submits over ordinary multipart HTTP.

For a root control that replaces its single selection, use [FileInput](FILE_INPUT.md). Browser multiple selection adds to the current set. Each byte reservation, upload channel, ticket and progress count stays with its file until the application consumes or cancels it.

## Bind and render

Mount the frame with an initial empty `FileSetState { reference: "sightings" }` in the render model. Once its projection exists, create the private transfer owner.

```blood
let limits = pulse.UploadLimits {
    files: 3, total_bytes: 8192, file_bytes: 8192, chunk_bytes: 1024, idle_ms: 30000,
    file_types: [pulse.UploadType { media: "text/plain", extensions: [".txt"] }],
}
let uploads = phxview.FileSet.new(wire, "sightings", limits.clone(), "upload")?
let attrs = uploads.state().attrs_for(limits)?
```

For a consistent [picker hint](../README.md#share-a-file-picker-policy), use `attrs_for(limits, automatic)` on the initial empty snapshot and each connected render. The `accept` attribute then follows the admission policy. One invalid member prevents reservation of the new group. The application still decides whether to keep or cancel an older selection.

The final argument of `FileSet.new` names the current frame region. Omit it for a root-level control. A component's form and any separately bound buttons need `phx-target="#<root>-upload"`. Every accepting operation takes the current projection. Reordering preserves component identity. Removing and reinserting the same key gives it a new ID. Discard the old transfer owner and create a new one for that component.

Keep `FileSet` beside the session inside an authenticated owner. Render `uploads.state()`, a small snapshot in selection order. Its `attrs(automatic)` supplies the input ID, multiple selection flag, stock upload hook, active references, preflight references and completed references. Put the input in a multipart form with `phx-change`, `phx-submit`, `phx-auto-recover="ignore"` and a forgery token. Set native `required` only while the connected selection is empty. LiveSocket retains selected files privately and can clear the native file value.

On an image picker, each selected entry can render a [stock local preview](FILE_INPUT.md#preview-a-selected-image). Key the surrounding row by the entry number. A stable ID lets a moved image keep its object URL. When a row disappears, the hook releases that image.

### Offer a file drop area

Use the same state to render the input and its optional drop area. Keep a labelled file picker and a submit button for keyboard users and ordinary HTTP visits.

```blood
let state = uploads.state()
let picker = state.attrs_for(limits)?
let drop = state.drop_target()
let controls = html.strict"""
    <div id="cover-drop" $drop>
      <label for="${state.reference}">Choose covers</label>
      <input type="file" name="book[cover]" $picker>
    </div>
    """?
```

Place `controls` inside the existing multipart form. [LiveSocket](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts#L1043-L1115) finds the closest element with `phx-drop-target` and looks up its value as an HTML ID. The helper writes the input's reference without a `#`. Use a unique ID on the page. The input's own name, form, change binding and component target drive the request. Disabled inputs ignore drops. All admission, cancellation and progress checks stay the same.

The stock client adds `phx-drop-target-active` during a file drag. The [field log stylesheet](../../../examples/pulse/phoenix/log.css) outlines the area and shows its extra instruction only while connected. The picker still works when scripts are unavailable.

## Follow a selection

1. Authenticate the root and authorize the submitted form. Allow upload metadata only on the expected change event through `wire.read(message, origin, true)`. Pass the resulting `Event` to `uploads.select(wire, peer, event, now_ms)`. The adapter checks target, control, metadata, peer and aggregate limits before adding any new files. Completed automatic entries remain active when omitted by a later browser selection.
2. On the parent's `allow_upload` event, cap `entries.len()` at your file limit before generating random tickets. Provide a distinct unpredictable ticket per incoming entry in that message's order. `uploads.allow(wire, peer, message, tickets, now_ms)` checks the whole group before issuing any ticket. A group may contain only the newly selected files. Return `grant.reply(rendered_reply)` after projecting the new state. An unsuccessful preflight can return `uploads.reject(rendered_reply, reason)`.
3. Recheck the parent membership on each `lvu:<entry>` channel. Call `join(wire, peer, message, now_ms)` on its join and `chunk(wire, peer, message, now_ms)` on each binary message. Tickets are consumed on join. Chunk offsets come from the server. Channels can make progress independently. A complete channel may leave before the parent receives the last progress message. `interrupted(peer, topic)` identifies an incomplete transfer on a departing upload channel.
4. Call `progress(wire, peer, message, now_ms)` on a parent progress event. A client percentage cannot complete missing bytes. Render the next state after accepting progress. Preflight and done references preserve selection order even when the first file finishes last.
5. Verify the final form and application preconditions. `consume(wire, peer, now_ms, save)` calls `save` once with all completed files. Use `files.for_each { key, file, bytes => ... }` to validate the complete set in admission order. A callback error keeps the bytes for retry or explicit cancellation. Commit external effects in an application transaction if needed.

### Explain an invalid addition

A [LiveView upload](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_component.ex#L1194-L1255) can show problems on a group or on an individual file. Pulse exposes these [metadata diagnostics](../README.md#explain-a-rejected-batch) on demand. After a rejected selection call `uploads.upload_errors(wire, peer, event)?` with the same authorized change. The ordinary success path collects no extra report. A PNG picker can collect type errors in a list.

```blood
let issues = uploads.upload_errors(wire, peer, event)?
let notes: Vec<html.Html> = []
for issue in issues {
    if issue is .Entry { name, reason, .. } && reason == .InvalidType {
        notes.push(html.strict"<li>Choose a PNG instead of $name.</li>"?)
    }
}
```

For a multiple picker, the entry index counts **new additions**. Each entry key is its browser reference. Already selected files may appear again in the event. They keep their reservations and contribute to group limits, even when omitted by automatic upload. A repeated active file alone produces no issue. An excessive event count produces `.TooManyFiles` before any file metadata is read.

The [reader](file_issues.blood) checks the root, component, peer and message shape. Malformed messages, conflicting active metadata and duplicate entry numbers fail as protocol errors. The caller authorizes the form first. Review never repeats a custom validator and never advances the idle clock. Handle application, writer and provider errors at their source.

To preserve a previous valid selection after rejection, render the current `uploads.state()` and the message together. The active references keep the original browser files and previews available. [Field log](../../../examples/pulse/phoenix/photos.blood) uses the same messages for a plain multipart submission. [Native cases](file_issues_tests.blood) exercise repeated entries, quotas, expiry and owner checks.

See [the three-file comparison](../../../bench/replay/ISSUES.md) for measurements with ordinary admission, application validation and an optional explanation after refusal.

### Validate each new file

[LiveView 1.2](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L893-L913) accepts a custom upload validator. In Blood, call `select_with` in place of `select` on each change. The callback receives a borrowed [UploadEntry](file_validation.blood) and can fail with your own typed reason. Here an editor accepts cover names up to 100 bytes and reports the offending name.

```blood
uploads.select_with(wire, peer, event, now_ms, { item =>
    if item.field()? != .Some("book[cover]") { fail phxview.Error.InvalidMessage }
    if item.file.name.len() > 100 { fail CoverPolicy.LongName(item.file.name.clone()) }
})?
```

Authenticate the form first. Pulse checks the owner, component, entries, names, media, sizes and available capacity before calling the validator. It visits new files once in selection order. An existing entry sent again skips validation. The first error rejects the whole **addition** and preserves earlier unexpired files. Application code decides how to translate the error and which files to keep. Render that state so the client sees the active references. Only grant preflight for accepted entries.

The [three-file benchmark](../../../bench/replay/ADMISSION.md) checks the default path, a policy inspecting four browser fields and a policy refusing the last file. It includes admission and cleanup, excluding network traffic and file chunks.

| Selection detail | Meaning |
| --- | --- |
| `reference`, `entry` | The file control's upload reference and this file's numeric browser reference as a string. |
| `file` | The declared `pulse.File` name, size and media type. |
| `field()?` | The file input name sent as `path` with a change. |
| `relative_path()?` | The directory picker label, often empty. |
| `last_modified()?` | Signed milliseconds since the Unix epoch. |
| `meta()` | A borrowed JSON value from the application's client-side `File.meta()`, when present. Explicit JSON null and an absent field remain distinct. |

The three typed readers return `.None` for absent or null fields and fail with `.InvalidMessage` on an unexpected type. All hints come from the [browser selection](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_uploader.js#L45-L65). Never use them as credentials or storage paths. Check file contents again during processing. The validator borrows the event for one call, so the control retains no directory name, timestamp or custom metadata in its progress state. Bound any details you choose to copy.

The [Field log](../../../examples/pulse/phoenix/file_events.blood) counts the new entries alongside active uploads. Each nonempty list adds at least one sighting. Rejecting a group that cannot fit saves a transfer. Exact capacity and file contents are checked again when the reader submits the list.

## Handle one progress event

The usual `progress(wire, peer, message, now_ms)` call accepts a numeric report for an active file. For [per-entry progress handling](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/channel.ex#L170-L207), call `progress_event` **instead**. It checks the same component, owner, message and group deadline. A [FileProgress](file_progress.blood) tells your application which file to update.

- `.Update { entry, percent, receipt, done }` distinguishes the browser percentage from the server byte counts. A full receipt can arrive before the browser acknowledgement. Only `done` means both have arrived.
- `.ClientError { entry }` reports a [browser failure](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js#L89-L95) without exposing the browser's text. Nothing is consumed. Choose whether to cancel that entry, abort an atomic group or inspect your provider before deciding. A browser report never authorizes a provider object.
- `.Inactive` means the same active owner sent a well-formed message for an absent reference. A late report from an already processed or cancelled entry can be acknowledged with an empty reply. This preserves the sibling files. Once the entire group is gone there is no active owner to verify.

The strict group method rejects the latter two cases. Invalid owners or components, malformed messages, unjoined entries, premature acknowledgements and expired groups still fail. The [progress tests](file_progress_tests.blood) cover client errors, stale references and mismatched percentages.

## Process files as they finish

When each file is independent, use [`consume_entry`](file_consume.blood) after processing progress. This supports the [automatic upload workflow](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L911-L932) and [postponement](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L1007-L1041) in LiveView 1.2. Tell users before selection if choosing a file starts delivery.

```blood
uploads.progress(wire, peer, message, now_ms)?
let refs = uploads.uploaded_entries()
for entry in refs.completed {
    let decision = uploads.consume_entry(wire, peer, entry, now_ms, { file, content =>
        let .Memory(bytes) = content else { fail pulse.UploadError.WrongStorage }
        let note = inspect_file(file, bytes)?
        if ready { pulse.UploadDecision<str>.Consume(move note) }
        else { pulse.UploadDecision<str>.Postpone(move note) }
    })?
    show_result(entry, decision)
}
```

`uploaded_entries()` returns owned `completed` and `pending` lists of browser entry references in original selection order. Numbers belong only to this authenticated selection. A completed entry requires both the server receipt and final progress. A snapshot is safe to iterate while consuming entries. If you already know the browser reference, pass it directly to `consume_entry`. Only the current parent and component can authorize access.

An entry can finish before another file has even joined its channel. A [successful decision](../README.md#process-one-completed-entry) releases just that entry. Send the latest `uploads.state()` with your response so the browser retires the matching preview. Other files keep their numbers, tickets and current offsets. Postponement or a failed callback leaves the completed entry eligible for a later attempt without extending its deadline. If any reservation expires, the usual group expiry rule still applies to the remaining selection. The application owns storage cleanup and rollback.

The [native tests](file_consume_tests.blood) check that an unacknowledged or stale reference cannot invoke the callback. They also cover finishing out of order, a failed commit, explicit postponement, all storage strategies and later group submission. Keep using the group API for all-or-nothing validation.

## Stream a group to a writer

Use `pulse.UploadLimits { storage: .Writer, files: 3 }` with the same control and preflight. `write_chunk(wire, peer, message, now_ms, write)` delivers the browser entry, declared metadata, checked offset and current bytes to the application. Each successful callback accepts an entire chunk. `consume_written(wire, peer, now_ms, commit)` waits for every file and progress acknowledgement. Use `files.for_each { entry, file => ... }` to visit the group in selection order. The [core writer contract](../README.md#write-chunks-as-they-arrive) describes retries and cleanup. The [automatic importer](../../../examples/pulse/phoenix/list_writer.blood) checks a bounded list of names without collecting the original file bytes.

## Clean up

Call `cancel(peer, entry)` for a single removal or `cancel(peer)` on parent leave. `reset()` discards all transfers after authorized owner replacement. `prune(now_ms)` invalidates the whole selection if any remaining member expires, preventing an accidental partial import. Use monotonic milliseconds and a bounded owner lifetime. Browser reconnects require reselecting the files.

With writer storage the application also owns its staged objects. Reconcile them with `state().entries` after expiration or removal. Discard all remaining staged objects on replacement, parent departure or shutdown.

The protocol follows the released [LiveView uploader](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_uploader.js), [upload entries](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js) and [progress and preflight handlers](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts). File reservations are bounded in every storage mode. File names, media types, entry references and browser percentages are untrusted metadata. Inspect file contents and never interpret names as storage paths. Use [application uploaders](EXTERNAL.md) for a separately verified staging endpoint. Provider selection, object cleanup and durable resumability belong to the application.
