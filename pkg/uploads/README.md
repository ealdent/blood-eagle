# Temporary multipart files

Use this optional adapter when an operation needs a file on disk. For an ordinary byte reader [controller.multipart_index](../controller/multipart.blood) can lend the file data directly from the buffered request. Set a route body cap in either case. For large uploads, the [incremental writer](writer.blood) can stage files while the client is sending them.

## Choose the directory and limits

When using this package as a Git dependency, include `.Env` in addition to the HTTP capabilities. Blood checks the temporary-file service at package load time. The directory adapter provides a fixed map containing only its configured temporary path. It needs no process environment in the worker.

At startup call `uploads.Directory.open(root)?` with a trusted, private, pre-existing directory. It resolves the directory once. Keep the directory and its ancestors stable for the lifetime of the application. Pass this value to a shareable worker layer with the filesystem service. [The listener](../../examples/transports/uploads.blood) demonstrates complete error and cleanup handling.

```blood
let batch = root.receive(req, controller.Limits {
    bytes: 65536, files: 2, fields: 4, file_bytes: 32768, field_bytes: 512,
})?
defer { let _ = batch.close() }
let title = batch.fields.require("title")?
for entry in batch.files() {
    let path = entry.path() ?? continue
    // Validate the content and use the generated path during this call.
}
```

Authorize the operation before writing anything. The adapter checks the whole message, field and file counts, individual sizes and header limits before creating files. It creates each file exclusively using [Blood's TempFile](https://github.com/anomalyco/blood/blob/v0.0.25/std/fs_ops.blood). On POSIX that requests mode 0600. Files are closed before the batch is returned. Upload bytes are written directly from the request buffer. Submitted field names, filenames and media types are untrusted metadata and never select storage paths.

`uploads.receive(req, limits)` and `uploads.stage(content_type, body, limits)` use the process temporary directory through the active environment service. The directory method supplies a fixed environment internally. A handler can replace the filesystem layer, as the [write failure test](batch_tests.blood) does.

## Staging from a body stream

For a complete listener, [intake](intake/) ties this writer to a bounded worker pool. It supports early authorization, pause and resume, per-body deadlines and cancellation. The [upload example](../../examples/intake/) runs ordinary requests while an upload waits.

Call `root.begin(content_type, limits)?` once after admission. Give `writer.write(bytes)?` bounded, decoded body chunks in order. These calls can block on disk. Pause upstream reads when the writer falls behind. One request holds at most one open file, metadata and complete text fields, plus the decoder window. Bound field size and count separately from the file cap.

- On transport EOF after successful framing call `writer.finish()?`. A fully validated message yields the same `Batch` as the buffered API. This consumes the writer and attempts all cleanup on error.
- On write failure, cancellation or timeout call `writer.abort()`. This closes any active file, removes all staged files and reports the number of failed operations. A failed writer refuses further input.
- Do not publish any result before `finish`. A client can send a valid first file followed by a malformed or oversized part. [Writer tests](writer_tests.blood) exercise early disk writes, cancellation, truncation and a failing filesystem.

## Ownership and failures

The linear batch must be closed. The buffered API validates the whole message before opening the first file. On a failed write or close the adapter attempts to remove the partial file and all completed siblings, then reports the original I/O failure. `batch.close()` attempts every remaining removal and returns the number of failures. Inspect that count when cleanup failure must affect the response.

To transfer one file, call `batch.take(index)`. The first successful call returns a linear `Temporary`. The original inventory retains its metadata with no path. Closing the batch cannot delete a transferred file. The receiving task must call `remove()` or explicitly `keep()` to take responsibility for the path. Keeping a path neither moves it to durable storage nor makes it safe to publish. Use an application-assigned storage key, validate the contents and finish any durable write before acknowledging it.

Filesystem work is synchronous. Keep this off inline routes. Limit concurrent requests and provision disk space independently of the per-request limit. A process trap or forced termination can leave temporary files. Use a private lifecycle-managed directory and reclaim abandoned files only after their owners are gone.

Run `blood test pkg/uploads` and [the transport suite](../../tests/transports/listener.py) for multiple files, ownership transfer, write failure, rejected content, request reuse and cleanup.
