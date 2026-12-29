# Submit several file fields together

Use [FormFiles](form_files.blood) for a form with several distinct
single-file controls on the same LiveSocket root, such as a photograph
and a separate proof of purchase. Each has its own input ID, preflight,
one-use grant, upload topic and progress. All share a peer, a total byte
limit and one application save. Use [FileSet](FILE_SET.md) for one
`multiple` control or a component, and [FileInput](FILE_INPUT.md) for
one independent control.

```blood
let limits = pulse.UploadLimits {
    files: 2, file_bytes: 12288, total_bytes: 18432, chunk_bytes: 4096, idle_ms: 30000,
}
let files = phxview.FormFiles.new(root, ["photo", "proof"], limits)?
```

The application declares distinct references and the maximum number of
controls. The current form adapter uses in-memory storage. This example
allows 12 KiB in either control and at most 18 KiB across the two selected
files. The server checks declared file sizes before allocating transfer
space and checks the actual offset and chunk size on every write.

## Route the exchange

1. Render `files.state("photo")?.attrs()` on the first input and use the
   other reference on the second. Keep the page token and ordinary
   multipart action for the native path. Display reference lists and
   checked progress. Keep tickets and contents out of the markup.
2. Authorize the connection, page, event, editor and target. On a named
   file change, pass the decoded form event to
   `files.select(peer, reference, event, now)`. Use `select_with` for an
   application check before reservation. A replacement releases the old
   selection on that control. One entry number cannot name two active
   controls. Use `cancel(peer, reference)` for a removal.
3. Follow the [single-file exchange](FILE_INPUT.md#exchange-a-file).
   `allow` looks up the field from the parent preflight. Supply a fresh
   unpredictable ticket per request. On the same connection, route
   `lvu:` joins and binary chunks to `join` and `chunk`. Verify parent
   membership before each call. `progress` verifies both the field
   reference and the entry number against server-confirmed bytes.
4. On submit, check the editor, current record version and forgery token
   again. When `files.len() > 0`, call `consume` once. The callback sees
   every selected field in declaration order. A missing optional field
   has no entry. A required field remains an application decision.

```blood
let saved = files.consume(peer, now, { complete =>
    let parts: Vec<(str, str)> = []
    complete.for_each { reference, _metadata, bytes =>
        parts.push((reference.clone(), std.enc.base64_str(bytes, .Standard)))
    }?
    save_record(parts)?
})?
```

`for_each` borrows the checked bytes without making another raw file
copy. Perform the durable write in one application transaction. A failed
callback retains all controls for retry or explicit cancellation. Success
retires them together. An empty selection yields `pulse.UploadError.Missing`.
The storage deadline runs on monotonic milliseconds. If any selection
expires, `prune(now)` clears the whole group. Handle expiry by prompting
the user to reselect files. Cancellation does not undo a committed write.

## Attach the form to a page

The [page registry](PAGES.md) can own the transfers. Use
[`pages.join_form`](page_files.blood) in place of the ordinary join,
passing the references, limits, authorization policy and a restore
callback. The first join uses the original render. A returning peer
receives a new render after the restore callback clears stale picker
markup. That transition cannot send commands. A refused join or failed
restore leaves the previous peer and selection intact.

`pages.with_form(key, id, now, body)` checks the active peer and lends the
callback mutable access to the form, projection and session, along with
the configured origin. Only enable upload metadata in the projection for
the intended event. Keep the visit short and serialize work for the same
page. A concurrent visit can return `pulse.Error.Busy`.

Call `leave_form` when the parent leaves. It releases the selection unless
the page is occupied, and always tries to detach the departing peer. A
visit already in progress can finish. Its storage remains bounded until
the next successful join, owner expiry or close. Retire the page on logout.
A stale peer cannot cancel a replacement's selection.

See the [form protocol tests](form_files_tests.blood) and
[page ownership tests](page_files_tests.blood).

The [replay](../../../bench/replay/FILE_FORM.md) measures a two-control form
with one or both files selected.
