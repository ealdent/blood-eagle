# Asset generations

`assets` has no HTTP dependency. Supply Blood's filesystem and clock layers for builds and cleanup. Rendering URLs or subresource integrity attributes needs neither.

```blood
provide { std.sys.Host } {
    let manifest = assets.digest("priv/static")?
    let url = manifest.url("/css/app.css")
    let integrity = manifest.integrity("/css/app.css")
    let removed = assets.clean("priv/static", assets.Cleanup { keep: 2 })?
}
```

## Checked asset links

`manifest.reference("css/read me.css")` accepts an exact, decoded relative
manifest key. `manifest.reference_path("/css/read%20me.css")` accepts an
encoded local URL path. Both select the latest fingerprint and return the
same `Option<assets.Reference>`. Missing or inconsistent rows return `.None`.
The lookup checks the selected row and its integrity format from memory.
It does not read or hash any file.

- `reference("a%20b.css")` selects a file whose name contains a percent sign.
  Its encoded spelling is `reference_path("/a%2520b.css")`.
- `reference_path` accepts a path alone. Use
  `reference_target("/icons/flags.svg?theme=night#eagle")` for a query or
  fragment. Only the path selects a file. Each segment decodes once.
  A plus sign stays a plus and encoded separators are rejected.
- The target above produces `/icons/flags-<digest>.svg?vsn=d&theme=night#eagle`.
  The suffix must already be encoded. Its order, escapes, repeated fields
  and plus signs survive unchanged. A malformed escape, second fragment
  marker or unescaped space returns `.None`.
- The returned `path` starts with `/`. It contains the percent-encoded
  fingerprint and `?vsn=d`. Pass `false` as the second argument to omit the
  version query. The `integrity` field is the full `sha512-…` attribute for
  those bytes after any source rewriting and before HTTP compression.

Pass `path` as-is to a prefix or origin helper such as `routes.Base.url`.
The [streaming example](../../examples/streaming/README.md#public-links)
shows a separate asset origin. Existing `url` and `integrity` helpers accept
raw names with optional suffixes. `url` leaves unknown paths unchanged and
does no percent encoding.

## Generation and cleanup

Each build walks one application-owned root, resolves local CSS `url(...)` and quoted `@import` references and JavaScript or CSS source map directives, then fingerprints the **served** bytes. A changed logo invalidates its stylesheet too. The original input stays in place. Relative and root-relative references keep their meaning. Pass `Options { version: false }` to omit `?vsn=d` in generated references, or `rewrite: false` when a bundler already owns URL resolution. `Manifest.url` takes the same version switch separately and keeps query strings and fragments.

The [Phoenix v1.8.19 digest format](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/digester.ex) supplies the version, latest and digests fields, Gregorian timestamps and 32-digit MD5 cache filenames. MD5 only names files. Use `Manifest.integrity` for SHA-512 integrity checks. Our source maps get their own content fingerprints and retain their internal metadata. The scanner handles common unescaped references, skips unsupported or external references and rejects dependency cycles. Use a bundler for syntax that requires a full CSS or JavaScript parser.

### Migrating URLs containing percent signs

Earlier releases looked up the source text of a CSS or source map URL as a
literal filename. The digester now decodes URL segments **once**, matching
the browser and static server. It encodes each segment of the fingerprint
before writing the URL back. This can select a different file when names
contain percent signs. For example, if both of the first two files below
exist, `icon%20blue.svg` now selects the first one.

| File on disk | URL in CSS |
| --- | --- |
| `icon blue.svg` | `icon%20blue.svg` |
| `icon%20blue.svg` | `icon%2520blue.svg` |
| `icon%2Fblue.svg` | `icon%252Fblue.svg` |
| `icon + 100%.svg` | `icon%20%2B%20100%25.svg` |

Encode a literal percent as `%25` before rebuilding. The resolver never
tries a second filename if the decoded one is missing. It leaves unknown
targets, malformed escapes and encoded separators such as `%2F` and `%5C`
untouched. Quoted paths can still contain raw spaces and UTF-8. Queries
and fragments keep their original bytes. The optional `?vsn=d` precedes
them on stylesheets and is never added to source map directives.

Rebuild the generation and deploy the new manifest with its files. The
[rewrite tests](rewrite_tests.blood) exercise both names in one directory.
[Loopback checks](../../tests/assets/listener.py) follow each resulting
stylesheet URL through a public asset directory to the file bytes.

### Publish to another directory

Like [Phoenix's digest task](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/mix/tasks/phx.digest.ex),
`eagle digest` accepts `-o` or `--output`. Supply the source first, or
omit it to use `priv/static`.

```sh
eagle digest frontend/public -o build/site --zstd
eagle digest.clean --output build/site --keep 2
```

```blood
provide { std.sys.Host } {
    let m = assets.digest_to("frontend/public", "build/site", assets.Options { zstd: true })?
    let path = m.url("/app.css")
}
```

[`digest_to`](output.blood) copies each source under its logical name.
It also publishes rewritten fingerprints and compressed variants beside
the copies. It reads the **output** manifest for previous versions and
does a second source metadata scan before writing. Use `digest_to_with`
to provide the compressor. Release staging uses this same path with a
16 MiB limit per source and fingerprint.

- Use a dedicated, trusted output tree. A missing output directory is
  created when files are ready to publish. Neither root may be under the
  other. Identical roots select the ordinary in-place build.
- The `copies` map records the SHA-512 of each original placed there.
  An existing file must match the previous copy or the new source exactly.
  A conflicting file or a symlink within an output path stops publication.
- Cleanup preserves logical files, including copies, even with `--all`.
  A deleted input may leave a public copy behind. A full clean removes
  replacement history. Use a fresh destination when a matching original
  can no longer be established or when packaging a tree that must exclude
  removed files.

### Compressed files and cleanup

`assets.digest` builds gzip for [compressible types](build.blood) by default.
Enable [Zstandard](https://github.com/anomalyco/blood/blob/v0.0.25/std/compress/zstd/encode.blood)
or [zlib-wrapped deflate](https://github.com/anomalyco/blood/blob/v0.0.25/std/compress/deflate.blood)
independently. The command line equivalents are `eagle digest --zstd --deflate`
and `eagle release --zstd --deflate`. Add `--no-gzip` to omit gzip.
The [static server](../staticfiles/) and generated apps negotiate the available
representations. A source and a rewritten fingerprint have different contents.
Each has a sidecar with the corresponding bytes.

```blood
provide { std.sys.Host } {
    let site = assets.digest("priv/static", assets.Options { zstd: true, deflate: true })?
    let url = site.url("/css/app.css")
}
```

A version 1 Phoenix manifest can omit `copies` and all three encoding fields.

- `gzip` maps a relative path to the SHA-512 of the generated `.gz` bytes.
- `variants` lists additional codings and their corresponding ownership maps, in preference order. `br` uses `.br`. Other codings use `.eagle-<coding>`, so a downloadable `.zst` archive stays an input.
- `retired` retains hashes by full sidecar path when a compressor declines a file or a build disables a coding. The server ignores these files. The next cleanup checks and removes them. A new build can reclaim an unchanged retired file.

Names ending in `.gz`, `.br` or `.eagle-<coding>` are reserved. Untracked
sidecars stay application-owned. Scans also ignore fingerprinted names,
dot files, symlinks and the manifest. Avoid naming sources like generated files.

`clean` retains current names and at most two older versions per source for
up to an hour by default. `Cleanup { all: true }` removes every tracked
generation, its compressed files and the manifest. Cleanup verifies names,
parent directories and recorded hashes before deleting any files.

### Supply a compressor

[Phoenix.Digester.Compressor](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/digester/compressor.ex)
lets applications choose which files to compress. Here the same
[`Compressor` service](compressor.blood) drives the built-in layer and custom
policies. `digest_with` calls `codings` once. It passes each selected coding,
the logical path and the exact bytes to `compress`. A rewritten file gets a
second call for its original contents. Return `.None` to skip a representation.
A failure stops the build before publication.

```blood
pub layer Stylesheets: assets.Compressor {
    fn codings(options: assets.Options) -> Vec<str> { ["zstd"] }

    fn compress(coding: str, path: str, bytes: [u8]) -> Option<Vec<u8>> fails { assets.Error } {
        if coding != "zstd" { fail .InvalidCoding }
        if !path.ends_with(".css") { return .None }
        let encoded = std.compress.zstd.compress(bytes)
        if encoded.len() >= bytes.len { return .None }
        .Some(move encoded)
    }
}

provide { std.sys.Host, Stylesheets } {
    let site = assets.digest_with("priv/static")?
}
```

Choose distinct lower-case coding names of 1 to 32 ASCII characters.
Start with a letter and use letters, numbers and hyphens. `identity` and
`x-gzip` are reserved. Use at most seven names besides `gzip`. The layer
is responsible for emitting valid bytes for its coding. For instance, an app
offering `br` must supply a Brotli encoder. The bundled layer implements
gzip, Zstandard and deflate.

### Build and storage limits

Use a trusted directory with one writer. A build checks existing files, runs
the compressors and serializes the manifest before starting any writes.
Publication uses atomic file replacements and installs the manifest last.
A filesystem failure can still leave unlisted files. An occupied fingerprint
stops the build to protect unrelated content.

Default limits are 32 levels, 50,000 directory entries and 32 MiB per source
or fingerprint. Encoded files allow 1 MiB of additional space per file.
Total inputs, rewritten outputs and pending encoded buffers each have a
256 MiB limit. They can coexist along with encoder scratch space, paths
and metadata. `Limits.max_encoded_bytes` counts the capacity of staged
buffers, sharing a single buffer between an unchanged source and its
fingerprint. A matching up-to-date file needs no pending write. The manifest
is capped at 16 MiB. `snapshot` collects metadata without reading bodies and
can power an independent watcher.

Run `blood test pkg/assets` and `blood bench bench/layers -k asset_ --samples 7 --min-ms 25` from the workspace to exercise generation, cleanup, URL lookup and compression.
