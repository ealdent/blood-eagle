# Application uploaders

Use an application uploader when file bytes should travel directly to a storage endpoint. The framework coordinates authorization, reservations, verification and grouped submission. The application chooses the browser code and storage service. The [Field log demo](../../../examples/pulse/phoenix/external.blood) uses a separate same-origin HTTP request and the existing text importer. It needs no cloud account or additional provider libraries.

The negotiated shape follows the released [LiveView 1.2 uploader](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_uploader.js#L158-L192), [upload entry](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js#L52-L100) and [view preflight](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L2090-L2130). The adapter sends an entry object with an `uploader` name and application-defined `data` instead of a channel token.

## Choose and authorize a destination

Start with the [FileSet selection lifecycle](FILE_SET.md). Set `storage: .External` and use a one-file limit if appropriate. Continue to authenticate the form, caller and component. Use a fresh unpredictable receipt for each incoming entry in message order.

```blood
let target = phxview.Destination { uploader: "FieldLog", metadata_bytes: 2048 }
let grant = files.allow_external(wire, peer, message, receipts, now_ms, target,
    { entry, file, receipt => describe_object(entry, file, receipt)? })?
let response = grant.into_reply(rendered_reply)?
```

All selected entries, metadata, receipts and component IDs are checked before the first call to `describe_object`. It must return a JSON object. That object is visible to the browser as `entry.metadata().data`. Supply only public metadata or narrowly scoped permissions, keeping provider credentials private. The receipt stays private unless the application explicitly includes it. The demonstration includes a one-use permit for a single same-origin request. A remote storage application can keep it server-side with the provider's object ID and verify a signed provider notification separately.

Choose `into_reply` to hand off the grant once without copying its public metadata. Use `grant.reply` when the application needs to retain it.

The default budget of 16,384 bytes covers the complete encoded `entries` object. Choose a separate transport limit for the rest of the reply. A callback error or exceeded budget leaves all candidates unissued. Arrange cleanup of any external objects provisioned by the callbacks. The browser must use the registered uploader. A normal file-channel join cannot transfer these files.

## Confirm independently before final progress

Register the named callback in the browser's `LiveSocket` options. The [application JavaScript](../../../examples/pulse/phoenix/external.js) handles each file separately. It sends no receipt in a URL and reports final progress only after confirmation. Keep the ordinary multipart form working when scripts are disabled.

On a trusted provider result, reauthorize access to the original owner before calling

```blood
let received = files.confirm_external(wire, entry, receipt, now_ms, { key, declared =>
    inspect_verified_object(key, declared)?
})?
```

The adapter checks the projection, active selection, entry, deadline and receipt before the callback. Check the content, immutable object identity and association with this reservation. Return a trusted byte count. An exact match consumes the receipt. A wrong size or failed inspection cannot acknowledge the object. A cancelled or expired selection cannot be revived. The callback runs synchronously, so perform blocking I/O before entering the owner.

Process browser `progress` events through the usual `files.progress`. The client cannot raise the trusted byte count. A final 100 percent requires successful verification. Conversely a verified object still waits for the browser's final acknowledgement before submission.

### Handle a browser failure

For a custom provider, [`progress_event`](FILE_SET.md#handle-one-progress-event) can distinguish `.ClientError { entry }` from a missing entry or an invalid progress message. The [stock uploader](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js#L89-L95) can send an error even after the provider received bytes. Treat the browser's report as a failure signal. It supplies no proof of deletion, ownership or completion.

An import of several related files should release the entire selection, including already staged data. For independent entries an application can cancel the failed file alone. Choose a safe message for the user and arrange any provider cleanup. [Field log](../../../examples/pulse/phoenix/external_tests.blood) stages one list, receives a browser error for another, releases both and rejects a late receipt. A [Chromium check](../../../tests/pulse/phoenix.test.mjs) exercises the same wire contract after the demo provider declines a retry.

## Commit and clean up

Call `files.consume_external(wire, peer, now_ms, commit)` once the final form is authorized. Iterate the verified entries in selection order with `files.for_each { key, metadata => ... }`. A failed commit leaves the selection available for retry. Keep application side effects transactional when committing the group.

Discard external staged data after cancellation, failed groups, expiry or owner retirement. The framework has no storage credentials and cannot remove provider objects. [Adapter tests](external_grant_tests.blood) cover rejected preflights, size mismatch, cancellation, expiry, repeated receipts and missing acknowledgements. [Chromium tests](../../../tests/pulse/phoenix.test.mjs) exercise the stock client over HTTP, cancellation during a request and script-free multipart fallback.
