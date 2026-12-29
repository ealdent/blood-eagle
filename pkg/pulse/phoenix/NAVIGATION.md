# Navigating within a LiveSocket session

The [release 1.2.0 browser](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts) has two different ways to change a URL without requesting a new HTML document. A patch keeps the active view. A redirect replaces the main view and joins its channel again. An ordinary link with a valid `href` continues to work with scripts disabled.

| Intent | User link | Blood event response |
| --- | --- | --- |
| Update the current filter | `data-phx-link="patch"` | Dispatch the change with `pulse.Command.navigate(path)?` and return the projected reply. |
| Mount a different view in the same live session | `data-phx-link="redirect"` | Return `phxview.live_redirect(path)?` as the entire response. |
| Leave the live session | Normal link | Use `pulse.Command.navigate(path, .Redirect)?` to request a full local redirect. |

Set `data-phx-link-state="push"` to add a history entry or `"replace"` to replace it. Server-driven live redirects accept `.Push` or `.Replace` as the second argument. A server response cannot ask the browser to replay an arbitrary history entry. The adapter checks local URL syntax. The application still authorizes every destination.

## Link and title helpers

Build the destination in the application, then spread `link_attrs` onto your own anchor. It validates a local absolute path and sets `href`, `data-phx-link` and `data-phx-link-state`. Both modes keep an ordinary HTTP destination. `.Traverse` and an unsafe route return `.InvalidCommand`.

```blood
let filter = phxview.link_attrs("/books/new", .Patch)?.aria("current", "page")
let shelf = phxview.link_attrs("/shelf", .Navigate, .Replace)?
let nav = html.strict"<nav><a $filter>New releases</a><a $shelf>My shelf</a></nav>"?
```

A [formatted page title](../../views/README.md#titles-across-page-visits) can keep a common prefix or suffix in the initial document. Send only the changing text through `join_payload` and `pulse.Command.title`. The [LiveView 1.2 title updater](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom.ts) uses the existing page metadata on each main mount and title diff. It selects `data-default` for blank titles and leaves the previous title alone when no default exists.

## Match the pathname of a bookmark

The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L193-L205) sends the full URL when it joins. A browser fragment never reaches the original HTTP route. Comparing the entire join URL to an HTTP route literal can reject a page the application just rendered.

Use `request.location()` on a [decoded join](request.blood) or `phxview.split_location(local)` on a decoded patch or local referer. For `/library?tag=a&tag=b%23z#row-4` the [borrowed parts](location.blood) are

| Field | Value | Use |
| --- | --- | --- |
| `path` | `/library` | Match the route and check access to the selected resource. |
| `target` | `/library?tag=a&tag=b%23z` | Match an HTTP request target, for example a [one-time notice](FLASH.md). |
| `query` | `.Some("tag=a&tag=b%23z")` | Parse using the application's own field limits and duplicate-value policy. |
| `fragment` | `.Some("row-4")` | Select a client-side anchor. |

Splitting borrows the original bytes without decoding escapes or combining repeated fields. Missing delimiters yield `.None`. An explicit empty query or fragment yields `.Some("")`. The helper does no origin validation. Start with the decoder's configured-origin check, authorize the exact path, then validate every parameter that can change behavior. Keep the full URL when restoring browser history.

## Mounting a replacement

1. Match the destination in both HTTP and LiveSocket handlers. An ordinary GET must render the correct initial page for direct visits, history restores, reloads and script-free browsers.
2. Call `phxview.join_request(message, origin, true)?` to opt into receiving redirect joins. The default rejects this form of navigation. The [decoder](request.blood) requires one absolute destination from the configured origin. It preserves the local path, query and fragment.
3. A request with `navigating` set presents the previous root's ticket and element ID. Check the connection, owner, credential, forgery token, path and destination permissions again. On a denied redirect join, `phxview.page_fallback()` declines the channel and lets LiveSocket request the page through HTTP. Enforce the same rules there.
4. Mount the new view and its projection under that root ID. Return `projection.join_payload(session, title)?`. Route subsequent events only to the new view. Clear any earlier child subscriptions, upload selections and per-connection addresses that no longer apply. An application may retain the old model for a later return.
5. If a `.Patch(path)` request belongs to another view, check the destination and return `phxview.link_redirect()`. LiveSocket issues a redirect join for that path.

An existing [View](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts) can keep sending `redirect` on a lost connection. `request.rejoining()` reads the client's `_mounts` count. Use this hint to distinguish a fresh history change from a reconnect that needs authoritative server state. Never use it for authorization. A reconnect can recover a missed URL change through the third argument to `join_payload`. Avoid replaying the original write.

## Stop a mount

When an owner has expired, a fresh request for the same URL cannot restore it. Decline the join with a local destination that works on its own.

```blood
let notice = [pulse.Command.announce("Log expired")]
phxview.redirect_join("/expired", .Redirect, notice)?
```

Return this `channels.Join` directly from the socket handler. If [`Owners.join_with`](../registry.blood) manages membership, fail its authorization or preparation callback first and build the rejected join outside that call. A successful callback attaches the peer even when its return value describes a refusal.

- `.Redirect` is the default. The browser requests a complete document.
- `.Push` and `.Replace` ask the client to mount another view in the same authorized live session. Always authorize that join separately.
- `page_fallback()` and `page_fallback(.Stale)` instead request the current main destination over HTTP. Use them when ordinary HTTP handling can decide what to render.

The [server protocol](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/channel.ex#L1419-L1438) can include pending hook events in a rejection. The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1153-L1192) dispatches them in order before navigating. There is no DOM patch and no separate before and after phase. Keep private page data out of these events. Use a [one-time receipt](FLASH.md#stop-a-mount-with-a-notice) if the authorized destination needs a notice.

## End a connected visit

If an event arrives after the live owner has expired, return `phxview.document_redirect("/expired")?` as the entire successful event response. The stock client loads a fresh document, so the destination can use a different session, a different root or plain HTML. There is no frame to diff. For an unsolicited server notification, use `phxview.push_redirect("/closed")?` on the authorized generation instead. Both helpers require local URLs.

The [field log](../../../examples/pulse/phoenix/close.blood) removes access before requesting the redirect. If the notification cannot be delivered, the next event or join still sees a missing owner. The application handles bad credentials separately.

## Example

In [Field log](../../../examples/pulse/phoenix/README.md), the **Starred** link patches the current list. **Summary** starts a separate [render](../../../examples/pulse/phoenix/summary.blood) under the same authorized root. The **Back to sightings** form uses a server-generated live redirect to the saved filter. **Print view** requests an ordinary HTML document. Both can deliver a [one-time notice](FLASH.md) from the same private owner. The [browser tests](../../../tests/pulse/phoenix.test.mjs) verify browser Back and Forward without document requests, native links, a full reload, child reconnection and recovery after a lost history reply.
