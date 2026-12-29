# LiveView connection hints

The stock LiveSocket sends root connect parameters on each join. Decode a [join request](request.blood), authorize it as usual, then read these [presentation hints](connect.blood). They are supplied by the browser and cannot establish identity, permission or the success of an earlier operation.

| Method | Result |
| --- | --- |
| `request.mount_count()` | Number of previous successful mounts of this client view, from `_mounts`. |
| `request.rejoining()` | Whether the client reports at least one previous mount. |
| `request.mount_attempts()` | Attempts since the last successful mount, excluding this attempt, from `_mount_attempts`. |
| `request.live_referer(origin)?` | Previous local path including query and fragment, if supplied. |
| `request.static_changed(origin, current)?` | Whether any tracked asset is from a different origin or absent from the current path set. |

Missing or malformed counters read as zero. A redirect join can be both navigating and reconnecting. For example, apply a requested filter on fresh navigation and recover the committed filter on reconnect. Keep the server’s committed state and revision authoritative. The [field log](../../../examples/pulse/phoenix/channel.blood) exercises both paths.

Use an exact trusted origin including scheme and port, without a trailing slash. A missing or null `_live_referer` yields `.None`. A non-string fails with `.InvalidMessage` and a different origin or invalid local URL fails with `.InvalidRoute`. Even a well-formed referrer can be forged.

## Detect an older document

Mark the application's versioned assets. The following example leaves the application in charge of the asset server and asset names.

```blood
let script = html.Url.parse_local("/assets/log-blue-2.js")?
let tag = html.strict"""
    <script type="module" phx-track-static src="$script"></script>
    """?
```

The [client collects marked URLs](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L221-L235). The server compares local paths without query or fragment. A fixed path with only a different query string will look current. Version the filename or its containing directory. A missing or empty list reports no change.

```blood
let stale = request.static_changed(origin, { path => path == "/assets/log-blue-2.js" }) ?? true
if stale {
    let events = [pulse.Command.event("field:assets", true)]
    return projection.join_payload(session, title, "", events)?
}
projection.join_payload(session, title)?
```

A malformed list or entry fails with `.InvalidMessage`, and an unsafe local path fails with `.InvalidRoute`. Choose the presentation fallback. Here a malformed hint results in the same advisory event. The [field log](../../../examples/pulse/phoenix/README.md#offer-a-reload-after-a-release) shows a reload button and lets the reader decide when to use it. An automatic reload can lose unsaved work.

The [native page reader](TESTING.md#start-with-the-http-document) derives `_track_static` from the initial HTML. It preserves document order and duplicates, resolves relative `src` and `href` values and keeps the join URL independent of the document base.

## Match a digest manifest

An application using [assets.Manifest](../../assets/README.md) can look up both logical paths and the currently deployed digests. Stored historical files are not necessarily current. This example assumes a site rooted at `/` with manifest keys relative to it.

```blood
let stale = request.static_changed(origin, { path =>
    let key = path[1..path.len()]
    if manifest.latest.contains_str(key) { return true }
    let entry = manifest.digests.get_view_str(key) ?? return false
    let latest = manifest.latest.get_view_str(entry.logical_path) ?? return false
    latest == key
})?
```

Keep the callback a pure lookup. It receives browser-supplied paths. Never open a file or make a request using those values. For assets hosted under a separate origin, supply that asset origin and track only assets it serves. The [LiveView reference](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L1338-L1423) matches filename suffixes. This adapter requires an exact origin for absolute URLs and delegates path matching to the application.
