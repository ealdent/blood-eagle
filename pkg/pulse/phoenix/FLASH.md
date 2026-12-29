# One-time notices across redirects

Use [Flash](flash.blood) to carry a typed value between two requests authorized for the **same server-side owner**. A review can leave the active LiveSocket view and show a confirmation in the next view. The server stores the message. The browser carries an opaque, short-lived reference.

This adapter has no HTTP, randomness or storage dependency. Choose ordinary [session flash](../../session/session.blood) for cookie sessions. Choose a flash receipt when a channel and the destination share a bounded owner. Keep one slot per live session. A new successful redirect replaces an unclaimed notice.

## Leave a view

After authorizing the submitter and destination, generate a fresh unpredictable reference in application code. The [Field log handler](../../../examples/pulse/phoenix/channel.blood) uses 32 bytes from the system random provider encoded as hexadecimal. Generate a new value even when retrying. The adapter accepts 32–256 ASCII letters, digits, underscores or hyphens so the reference also fits an HTTP cookie.

```blood
let flash = phxview.Flash.new<str>()
let reply = flash.redirect(ticket, "Review complete.", "/log", now_ms)?
```

Store `flash` with the authorized owner. Send `channels.Payload.json(reply)` as the successful event response. The reference goes in the redirect object alongside the local destination.

| Last argument | Client behavior | Where to collect |
| --- | --- | --- |
| `.Push`, the default | Join a replacement view and add a history entry | `JoinRequest.flash` |
| `.Replace` | Join a replacement view and replace the history entry | `JoinRequest.flash` |
| `.Redirect` | Load a document | The `__phoenix_flash__` cookie |

## Stop a mount with a notice

If two destinations still share an authorized owner, return a [declined join](NAVIGATION.md#stop-a-mount) with a fresh receipt.

```blood
let denied = flash.redirect_join(ticket, "Review already closed.", "/log", now_ms)?
```

`redirect_join` defaults to a document request. Use `.Push` or `.Replace` as the fifth argument for a new live mount. The optional sixth argument carries immediate hook events to the departing page. A malformed event, receipt or destination leaves any previous pending notice intact. The destination receives the notice only after the checks below. If the owner is gone, use `phxview.redirect_join` without flash instead.

## Receive a notice

1. Check the origin, root, session, caller and destination as usual. A receipt never grants access to the destination.
2. For a LiveSocket navigation, opt into redirect joins with `phxview.join_request(message, origin, true)`. After authorizing the resulting request, call `flash.take_join(request, now_ms)` inside the same owner lease. Include its optional value in the initial render of the new view. An ordinary join cannot carry a receipt.
3. For an HTTP destination, extract `phxview.FLASH_COOKIE` from the request cookie header. Call `flash.take(ticket, local_target, now_ms)` after authorizing the request. Clear the cookie at path `/` with `Max-Age=0` when consumed. Handle this path even if usually navigating within a live session. A declined redirect join can fall back to a document request.
4. Treat missing, unknown, replayed, expired or mismatched references as no notice. Match the exact local path and query. URL fragments are left out because HTTP never transmits them. Display the server's value as escaped content. Never display a submitted token as the message.

For a script-free form use `flash.stage(ticket, value, path, now_ms)`. Issue a 303 with the same cookie name, path `/` and lifetime of 60 seconds. The HTTP destination uses the same collection step. The [example](../../../examples/pulse/phoenix/finish.blood) serves both an ordinary print document and a live page this way.

## Lifecycle

Use monotonic milliseconds for all operations. A receipt expires at 60 seconds. `prune(now_ms)` releases an expired value. `clear()` discards any pending value immediately. Also clear the slot on owner replacement or sign-out. Bound the size of the application value and the lifetime of its containing owner. A successful take removes the value before delivering the next render. The notice can be lost if delivery fails. Never rely on flash for durable work, authentication or commit acknowledgement.

Dismissing a rendered message is a separate state change. [Field log](../../../examples/pulse/phoenix/render.blood) renders an escaped status and a native dismissal link. Its connected button sends `lv:clear-flash` with a known key to the navigation component. The handler validates the target, clears the visible message and restores focus.

The protocol follows the stock [LiveView view](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts), [history navigation](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts) and [document redirect](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/browser.ts). The cookie name and path are shared across the browser origin. Concurrent full-page redirects can overwrite the reference. Keep the application origin isolated and serve over HTTPS outside the loopback example.
