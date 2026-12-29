# Stream an opened file

`filestream` lets a worker authorize a download, open a regular file and return to serving unrelated requests. A separate bounded group reads the file as the connection accepts data. It depends on Blood's HTTP package. The [streaming example](../../../examples/streaming/) combines it with a second pull handler, event subscribers and buffered workers on the same HTTP/1.1 port.

For a small file, [buffered downloads](../../controller/README.md#send-a-download) can use keep-alive and usually involve less scheduling. For a large file, a stalled reader should not retain the whole response in memory. Blood frames a pull response as a chunked transfer on HTTP/1.1 and closes the connection. HTTP/1.0 closes to delimit the response. This adapter uses the HTTP exchange interface and requires a listener that drives worker-returned pulls.

## Wire a file route

1. Register a GET route with a worker plan. Pass its ID to `filestream.Drive(readers, [7])` after providing the application's ordinary `http.Exchange`. Only those IDs use file pulls. Other streams keep their own callbacks.
2. In the worker, authorize the request. Choose a trusted directory and a raw URL path within it. The directory tree must be protected from untrusted replacements. Leave symlinks forbidden. Do not use a client filename as a storage key.
3. Pass the opened selection to `readers.send`. It consumes the file on every outcome. An optional disposition is a complete, validated header value. [Controller helpers](../../controller/download.blood) can supply one.
4. Start `readers.run(handle)` alongside the HTTP worker group with the bound listener's handle. After the listener stops, close both groups and join them before releasing the pools and handle. See [the complete wiring](../../../examples/streaming/main.blood). One pool serves one listener for one lifetime.

```blood
let opened = http.open_static_file(std.path.OsPath.from_str(root), "/archive.bin", req, http.FileOptions {
    index: .None, redirect_trailing_slash: false, sniff_content_type: false,
    cache_control: .Some("private, no-cache"),
})
return readers.send(meta, move opened, .Some("attachment"))
```

The HTTP file service validates the path, methods, conditional headers and ranges. A missing file, a revalidation reply, HEAD and an empty selection return without taking a reader slot. A single valid byte range returns 206 and keeps the range headers. The selection limit applies to GET and HEAD, independently of the source file size. An oversized selection returns 413. Saturation returns 503 with Retry-After and no-store. All file opens, including those for a saturated pool, run on an HTTP worker.

## Ownership and limits

`Pool.new` accepts `Options`. Defaults are four readers, 65,536 bytes per read, 1 GiB per selection and a 15,000 ms idle timeout. The reader count must fit the task runtime and cannot exceed 64. Use a chunk size from 1 to 65,536 bytes and an idle timeout from 1 ms to an hour. Choose the open-file, HTTP worker, response, connection and socket queue budgets separately.

Each admitted selection has a single task that owns its descriptor. The task publishes one block, then waits for consumption or cancellation. A pull swaps in the block and signals the reader without waiting for I/O. A connection generation and request ID must both match. A producer wakes the listener only if a pull was waiting for a new block. The transport has its own output buffers and the client can still be receiving data after the last block leaves the pool.

A disconnect stops the producer. A read error or unexpected EOF after headers aborts the transfer without a successful terminator. A ready block that goes unclaimed for the idle interval releases its slot and descriptor. This also covers abandoned worker replies that never reached the reactor. Shutdown wakes parked tasks. A filesystem operation that never returns can still delay shutdown. Serve stable snapshots to avoid mixing versions if a file changes in place.

For a custom exchange, delegate the selected routes to `readers.pull` and `readers.closed` with the original metadata and flight. Use [the adapter](exchange.blood) as a reference.

```sh
blood test pkg/streams/files
blood build streaming.main -o build/streaming
BLOOD_THREADS=1 python3 tests/assets/files.py build/streaming
BLOOD_THREADS=4 python3 tests/assets/files.py build/streaming
python3 tests/assets/file_bench.py build/streaming > build/file-bench.json
```

The Linux benchmark measures fresh loopback connections with the same bytes on a buffered and a streaming route. It also records process memory and times unrelated downloads with two stalled readers. The peak includes runtime and transport buffers. Treat it as a process-level observation.
