# Receive large files alongside ordinary requests

[This example](main.blood) gives incoming uploads two writers and ordinary HTTP requests two workers. A 64 MiB upload route can coexist with a 4 KiB ordinary request limit. It stages temporary files, checks their size and removes them before returning the response. It keeps no application data.

## Run locally

Use a scratch directory owned by the server user. Set a fresh bearer value in both shells. Use loopback only for the cleartext example.

```sh
mkdir -p build
blood build intake_demo.main -o build/intake
export BLOOD_UPLOAD_DIR="$(mktemp -d)"
export BLOOD_UPLOAD_TOKEN="$(openssl rand -hex 32)"
build/intake
```

From a client with the same token, send an ordinary form and an opaque file. The multipart response identifies the collection, title, file count and total file bytes. The raw response contains the route capture and byte count.

```sh
curl --fail -H "Authorization: Bearer $BLOOD_UPLOAD_TOKEN" \
  -F title=Draft -F document=@README.md http://127.0.0.1:4158/forms/inbox
curl --fail -H "Authorization: Bearer $BLOOD_UPLOAD_TOKEN" \
  -T README.md http://127.0.0.1:4158/files/notes
curl -i http://127.0.0.1:4158/health
```

- `POST /forms/{collection}` accepts up to three files of 32 MiB each and four text fields of 512 bytes each within the total 64 MiB cap. The `title` field is required.
- `PUT /files/{name}` accepts an opaque entity. Neither the path parameter nor a client filename determines a disk path. `PUT /small` echoes at most 32 bytes.
- `GET /health` reports active writers, peak usage, full-pool refusals, cancellations and cleanup errors in headers. `POST /buffer` echoes ordinary requests up to 4096 bytes. Both are public diagnostics.
- The [intake adapter](../../pkg/uploads/intake/) enforces limits and owns cleanup. Increasing `BLOOD_WRITERS` increases the maximum temporary storage requirement. Other settings include `BLOOD_PORT` (4158), `BLOOD_BODY_MS` (15000) and `BLOOD_RESPONSE_MS` (5000).

## Multiplex uploads and downloads

Run `build/intake --h2` for cleartext prior knowledge. Run `build/intake CERT_PEM KEY_PEM` with a localhost certificate and key to negotiate HTTP/1.1 and HTTP/2 on the same TLS port. Both forms add `GET /download`, a 256 KiB pull response. The default command serves HTTP/1 only.

With the same environment and a curl build that supports HTTP/2, this sends an opaque body over cleartext HTTP/2.

```sh
curl --http2-prior-knowledge --fail -H "Authorization: Bearer $BLOOD_UPLOAD_TOKEN" \
  -T README.md http://127.0.0.1:4158/files/notes
```

All protocols share the writer budget. The [stream checks](../../tests/intake/streams.mjs) run both variants using Node and a temporary development certificate. They inspect staged data before the final frame, finish a second upload and a download on the same connection, and test reset, deadlines and shutdown.

## Verify

```sh
BLOOD_RT_LOCKDEP=strict python3 tests/intake/listener.py build/intake
BLOOD_RT_LOCKDEP=strict node tests/intake/streams.mjs build/intake
python3 tests/intake/bench.py build/intake >build/intake.json
```

The [wire checks](../../tests/intake/listener.py) create their own directories, tokens and processes. They inspect a partial upload while unrelated requests complete, saturate the pool, check pipelining and test cleanup on errors, timeout and shutdown. The [Linux comparison](../../tests/intake/bench.py) alone enables `BLOOD_BUFFERED_COMPARE=1`. That setting raises the ordinary body limit to 64 MiB and enables the buffered comparator. Keep it off in regular use.
