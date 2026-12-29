# Routing a list of path components

A transport may already have a list of path components, as in
[Phoenix.Router.route_info/4](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/router.ex#L1418-L1457).
Blood Eagle's [matcher](../pkg/routes/README.md) borrows a single encoded
target. Build that target once and keep it alive while reading the selection.

```blood
priv fn selected_id(book: routes.Matcher, parts: [str]) -> Option<u64> fails {
    routes.SegmentError, routes.LinkError
} {
    let path = routes.segment_path(parts, .Decoded, 4096)?
    let .Matched(hit) = book.route_info(.Head, path) else { return .None }
    .Some(hit.capture<u64>("id")?)
}
```

For a matcher with `GET /books/{id}`, `selected_id(book, ["books", "42"])?`
returns `.Some(42)`. The matcher uses GET for HEAD as usual. Parameters and
pipeline names come from the selected declaration. For a virtual host pass
the same path to
`sites.route_info(host, .Head, path)?` and supply the TLS server name when
available. Use the original target directly if you have it. An HTTP handler
normally already has the server's selection.

## Pick one representation

| Input list | Format | Origin path |
| --- | --- | --- |
| `[]` | Either | `/` |
| `["assets", "été", ""]` | `.Decoded` | `/assets/%C3%A9t%C3%A9/` |
| `["tags", "a+b%2F"]` | `.Decoded` | `/tags/a%2Bb%252F` |
| `["tags", "a+b%2fB"]` | `.Encoded` | `/tags/a+b%2fB` |
| `["tags", "a/b?#"]` | `.Decoded` | `/tags/a%2Fb%3F%23` |

Decoded components are literal UTF-8 text. The standard component encoder
escapes each independently. Encoded components keep the spelling of every
escape, including hex case. A plus always means plus in a path. Encoded
`%FF` can reach a byte-oriented matcher, but decoding it as text fails.

The caller's input format and the route's capture policy are independent.
For instance, `a/b` in one decoded component becomes `a%2Fb`. Only a
compatible parameter with `encoding: .Encoded` can match it. A strict
parameter or wildcard still rejects the escaped separator. To describe a
wildcard spanning two path levels pass two components.

The list denotes a path only. Supply query fields separately. For an
outbound link, ask `Links.from_segments` to verify the intended route
before adding query fields, a fragment, a mount or a configured origin.

```blood
let page = urls.from_segments(90, ["books", "42"], .Decoded)?
let href = page.path([("tag", "a/b"), ("tag", "C++")], "part 1")
// /books/42?tag=a%2Fb&tag=C%2B%2B#part%201
```

Here `urls` contains `GET /books/{id}` at ID 90. If a literal route takes
precedence over that ID, verification returns `LinkError.Shadowed`.
Constructing the path alone makes no claim about the selected handler.

## Bounds and failures

Only the last component after a nonempty one may be empty. This preserves
a trailing slash and prevents accidental authority or double-slash paths.
Use `[]` for root. The builder rejects control bytes, backslashes, dot
components, empty or dot subcomponents inside encoded slashes, and
malformed wire input. Raw `/`, `?` and `#` are invalid in encoded components.
The matcher still applies its own target and capture rules.

`SegmentError` contains only a category and a zero-based component index.
An empty list with a zero-byte limit fails at index 0. The optional byte
limit includes all slashes and escapes, defaults to the 32-bit span limit,
and covers only the assembled path. Set it to the transport's own path
allowance. It does not limit later URL additions, pre-existing allocations
or scratch capacity.

For repeated lookups, use `routes.segment_path_into(mut path, parts,
format, max_bytes)`. It clears the caller's buffer on entry and validates
the whole list before reserving or appending any output. Finish reading
the previous selection before reusing its buffer. Clearing retains storage
and does not erase sensitive data.

The preflight measures the encoded length without copying components.
It reserves a little extra capacity when Blood 0.0.25's
[native encoder](https://github.com/anomalyco/blood/blob/427981f4d5a53da52eaa1f70b75170bd23c2de46/std/enc/percent.blood#L650-L682)
needs room during a long escaped append. The caller pays for assembly
only on this adapter path. Existing raw-target matching stays unchanged.
