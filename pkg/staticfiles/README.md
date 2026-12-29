# Static files

`Site.new(root)` serves a mutable directory. `Site.load(root)?` also reads the [asset manifest](../assets/README.md) once at startup and uses it for immutable caching, precompressed files and URL helpers. To replace the asset builder, supply your own `assets.Manifest` to `Site.new`.

```blood
pub layer Files(site: staticfiles.Site): http.WorkerHandler needs { std.sys.Fs } {
    fn handle(_meta: http.RequestMeta, mut req: http.Request, _body: http.CompletedBody) -> http.Outcome {
        .Reply(site.reply(req))
    }
}
```

Mount the layer on GET routes with `http.RouterBuilder.add_with_plan(..., .Worker {})` to keep filesystem calls off the reactor. `site.reply(req)` uses the raw path with the query stripped. For a prefix mount, pass only the unmodified path suffix including its leading slash to `site.serve(req, path)`.

For a checked link to a digested file, give `site.reference("css/front page.css")`
the decoded relative [manifest key](../assets/README.md#checked-asset-links),
or use `site.reference_path("/css/front%20page.css")` for an already encoded
local logical path. For a path with a query or fragment, use
`site.reference_target("/icons.svg?theme=dark#crest")`. The suffix stays on
the public link. Only the file path counts toward the adapter's path limit.
All three return the encoded public path and its matching
SHA-512 integrity attribute together. They return `.None` for a missing
entry, an invalid row or a path over the adapter's 8,192-byte limit.
They also exclude path components ending in a space or dot, which
[Blood's HTTP wildcard](https://github.com/anomalyco/blood/blob/v0.0.25/pkg/http/app/router.blood#L1887-L1904)
cannot dispatch. These lookups use the loaded generation and never reopen a file.

The adapter hides dot files, the manifest and raw sidecars. Blood's HTTP
package checks safe path components and symlinks and implements GET, HEAD,
conditional requests, directory redirects, MIME types and byte ranges.
Originals revalidate, while fingerprinted names default to a year of immutable caching.

## Choose an encoded representation

[Build the variants](../assets/#compressed-files-and-cleanup) with
`eagle digest --zstd --deflate` or supply a custom `assets.Compressor`.
`Site.load` reads the manifest once. A request follows these steps.

1. [Read all Accept-Encoding fields](../contentcoding/) and rank eligible
   representations. An explicit weight outranks a wildcard for the same
   coding. If a range is requested and the original is acceptable, use it.
2. Check the highest weight first. Ties follow the manifest's variant order,
   then gzip, then the original. The built-in order for a build with all
   formats enabled is Zstandard, deflate and gzip.
3. Skip a missing, retired, untracked or older sidecar. Return 406 when
   no permitted representation remains. Send `Vary: Accept-Encoding` even
   for identity and 406 responses.
4. Apply validators and byte ranges to the selected file. The selected bytes
   determine content length, modification time and the weak file tag. The
   original path determines the MIME type.

Set `Options { variants: false }` to serve only gzip and originals.
Set `gzip: false` to disable gzip independently.

Use a trusted root and immutable deployments. File timestamps cannot prove two mutable files belong to the same generation. Disable gzip and additional variants while editing originals, or rebuild the site and replace the loaded manifest together. Each response is buffered up to `Options.max_bytes` (16 MiB by default) and larger selections return 413. Set the endpoint's worker response ceiling high enough to include headers. See the [development server](../devserver/README.md) for a complete listener.

Run `blood test pkg/staticfiles`. For [independent HTTP checks](../../tests/assets/encodings_check.py) with the `zstd` command installed, build `eagle.main` and `streaming.main`, then run `python3 tests/assets/encodings_check.py build/eagle build/streaming`.
