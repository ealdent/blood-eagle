# Content coding

Read `Accept-Encoding` once to choose among original, gzip and additional encoded bytes. The [controller](../controller/README.md#prepare-a-shared-public-response) and [static file server](../staticfiles/README.md) use the same policy. No capabilities or dependencies are required. Apps can use this package with their own body store.

```blood
let accepted = contentcoding.headers(req.rx.view_of(), req.head.headers)
if accepted.prefers_gzip() && compressed.is_some() { return serve_gzip(req) }
if accepted.accepts_identity() { return serve_plain(req) }
return http.Response.empty(406).with_header("Vary", "Accept-Encoding")
```

Both success paths must also vary by `Accept-Encoding`. Select a representation before comparing entity tags. Each byte sequence needs its own strong tag. The sender supplies `Content-Encoding: gzip` for compressed bytes.

- `headers` reads every field line in the span of an already parsed request without heap allocation. Use `parse(field)` for an already combined value. A missing or empty field selects the original. More than 8,192 bytes including joining commas refuses both alternatives.
- An explicit coding overrides the wildcard. The lowest weight wins for duplicates, including `x-gzip` and `gzip`. A malformed weight is zero. `quality(bytes)` returns integer thousandths from 0 to 1,000.
- Prefer gzip at equal positive weights. Identity remains available unless explicitly forbidden or excluded by `*;q=0` without a more specific allowance. Pass `range: true` to prefer an acceptable original for a byte range.

## Rank additional codings

Use `headers_with(bytes, lines, ["zstd", "deflate"])` for a request span or
`parse_with(field, names)` for a combined field. Supply up to seven distinct
names besides gzip. Leave out `x-gzip`, `identity` and `*`. The parser tracks
those separately. An oversized list rejects every choice.

- `weight(0)` gives the first supplied coding's weight and `weight(1)` gives
  the second. `gzip_weight()` is available even with no additional names.
- An unknown index, a refusal or a quality below the explicit identity
  preference returns zero. Pass `true` as the range argument to either method
  to suppress compressed choices when the original is acceptable.
- Select the highest positive weight among available representations. The
  caller chooses how to break ties. The [static file adapter](../staticfiles/)
  uses manifest order and tries the next best choice when a file is stale.

If the requested variant is unavailable, check whether the original is acceptable before falling back. Compression, authorization, range selection and storage remain with the caller.
