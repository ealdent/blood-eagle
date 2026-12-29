# Browser sessions

For experimental apps with test data. The default store puts encrypted, authenticated state in a cookie using [token](../token/README.md). It has no server table. A copied cookie can remain valid until expiry, including after logout. Keep revocable account access in a server-side repository and verify it on each request. Concurrent responses that both change the cookie can overwrite each other. A flash is consumed on the next request that commits the updated cookie.

1. At startup validate `Config` and give `Keys.new` a secret of at least 32 random bytes. Keep it out of logs. Supply previous keys during rotation, then remove them. `Keys.fresh` is for ephemeral local servers and invalidates sessions at restart. Set `secure: false` only for local HTTP. The default cookie has HttpOnly, Secure, SameSite=Lax, Path=/ and a one-day lifetime.
2. Call `session.load(req, config, keys, now)` with trusted Unix seconds. Missing, expired and invalid cookies start an anonymous session. Never grant access based on the mere existence of a session.
3. Include `state.csrf()` in a form's `_csrf_token` or send it in the `X-CSRF-Token` header. Call `state.protect(config, req, field)` **before** any write including sign-in and sign-out. Pass a single decoded body field, never a query parameter. With a configured origin, any supplied Origin header must match it. The token check is still required on writes without an Origin header.
4. Use `get`, `put` and `delete` for small string values. `put_flash` stages a message and `flash` reads it. `renew` rotates the CSRF value, `reset` also clears state, and `discard` requests cookie removal. Avoid mutating a discarded session.
5. Return `state.commit(config, keys, now, response)` on both successes and recoverable application errors. It adds a private cache policy unless explicitly set and only sends Set-Cookie for changed or renewed state. The default 4096-byte limit counts the cookie attributes. Handle oversized state as an error before writing the response.

The [tests](session_tests.blood) show round trips, rotating keys, origin and token checks, and sending the response. Run `blood test pkg/session`.

## Require an existing session

Use `session.existing(config, keys, cookie, now)` for an encrypted
cookie and `session.existing_stored(config, keys, cookie, now)` with a
`session.Store`. Both accept the raw Cookie header. Missing, expired or
invalid cookies yield `.None`. A revoked server session also yields
`.None`. Configuration errors and storage failures remain errors.

These lookups need no random source and create no anonymous session.
Successful reads return the same `Session` as the normal HTTP path,
including previous-key rotation and incoming flash. No write or flash
consumption occurs until commit. A valid cookie alone gives no account
authorization. The [socket adapter](../channels/session/) checks a
browser proof before passing the session to the application's policy.

## Store state on the server

Use a [server-side store](store.blood) for individual revocation, larger values or optimistic conflict detection. Provide one shared table for the application lifetime. Each request uses the same session operations for data, flash and cross-site request forgery (CSRF) protection.

```blood
let table = std.sync.Shared.new_mutex(session.Table.new(session.Limits {
    sessions: 4096, record_bytes: 16384, total_bytes: 16777216,
})?)
defer std.sync.Shared.release_mutex(move table)
provide { session.Memory(table) } {
    // Serve the application inside this scope.
}
```

In the handler, declare `needs { session.Store, std.sys.Random }` and `fails { session.Error, session.StoreError }`. Capture an application key ring and use trusted wall-clock seconds.

```blood
let state = session.load_stored(req, config, keys, now)?
state.protect(config, req, submitted)?
state.put("shelf", "reading")
state.commit_stored(config, keys, now, move response)?
```

1. `load_stored` verifies the cookie's purpose, expiry and signature before a lookup. The browser holds a signed random ID. The store receives a sealed payload bound to that ID and revision. Avoid recording cookies, IDs, keys and payloads in logs.
2. A clean read performs no write. A change or one-use flash consumption increments the revision. The store must atomically check the old revision. Only a successful save returns a new cookie. Keep the same configuration and key ring for the whole request. Pair the load and commit APIs from the same backend.
3. `renew` keeps values and rotates the CSRF token. `reset` also clears values. Both rotate the ID at commit. A request using an old signing key gets a fresh ID on successful commit. `discard` revokes the current ID even if another request updated it first. Existing in-flight handlers can still complete.
4. `StoreError.Conflict` means another request changed, revoked or expired the record. Reload before offering a retry. Session commit and application writes are separate operations. Never blindly replay a side effect. Two simultaneous reads can observe the same flash, but only one can commit its consumption.
5. `StoreError.Capacity` and `StoreError.Unavailable` should lead to a controlled failure. [Memory](memory.blood) rejects excess rows or bytes without evicting live records. A save reclaims up to 16 expired rows through a timer index. Limits count encrypted payload bytes separately from keys, timers and allocator overhead. Restart loses this process-local state.

For persistent storage, wire up the [SQL adapter](sql/) with a bounded owner task. [Preferences](../../examples/sessions/) runs the same API against all three server-side stores.

Use different cookie names when running multiple backends together. The [contract tests](store_tests.blood) cover alternate storage, byte limits, stale snapshots, reset and revocation. The same [Blood safety guidance](https://github.com/anomalyco/blood/blob/v0.0.25/.github/SECURITY.md) applies to both session modes.

## More than one flash message

[Flash helpers](flash.blood) keep pending and incoming messages separate. `flashes()` takes a snapshot of both. `merge_flash` stages a list of pairs, with the last value for a key taking precedence. `take_flash` returns the visible message and removes both copies of that key. `keep_flash` carries only the named message over one more redirect. It returns false for a missing key. Commit the session to persist these choices. If a rejected request must leave the old cookie untouched, return its error before committing.

## Flash through redirects

By default, `commit` and `commit_stored` persist only staged messages.
A notice set before a 204 can appear on the next request. An incoming
notice expires on commit unless explicitly kept. For a browser flow use
the optional `.Redirects` policy on every response in that flow.

```blood
let redirect = http.Response.status(303).with_header("Location", "/account")
state.put_flash("notice", "Saved")
state.commit(config, keys, now, move redirect, .Redirects)?
```

Following [Phoenix.Controller.fetch_flash](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/controller.ex#L1638-L1660),
all visible messages carry over on statuses 300 through 308 inclusive,
including 304. Every other status consumes the messages, including
new ones rendered with a 422. A 303 followed by a 302 can therefore
deliver one notice on the first 200. Overwrites, `take_flash` and
`clear_flash` apply before status selection. Discard still removes the
session. Custom adapters can pass `.Some(response.status)` to `header`
or `stored_header` to select the same behavior.

The encrypted cookie API borrows the session. It makes a temporary copy
of the values only when it must replace the staged flash map. A stored
commit consumes its snapshot and keeps the same revision check. A stale
redirect cannot restore a notice after a successful write. See the
[status tests](flash_tests.blood), [browser sequence](../testkit/session/session_tests.blood)
and [three-store listener](../../tests/sessions/listener.py).
