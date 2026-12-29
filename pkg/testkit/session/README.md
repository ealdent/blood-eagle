# Test cookie and server-stored sessions

Add `sessiontest` as a test dependency alongside [testkit](../) and [session](../../session/). Use the same configuration and test key ring as the handler. Provide `std.sys.Random` and the application's exchange.

```blood
let client = testkit.Client.new("localhost", true, 100)?
sessiontest.init(mut client, cfg, keys, [("user", "Eva")], [("notice", "Welcome")])?
let pending = sessiontest.peek(client, cfg, keys)? ?? fail session.Error.Unavailable
assert pending.flash("notice") == .Some("Welcome")
let reply = client.get("/demo/home")?
assert testkit.text(reply, 200)? == "Eva, Welcome"
let next = sessiontest.peek(client, cfg, keys)? ?? fail session.Error.Unavailable
assert next.flash("notice").is_none()
```

The [executable example](session_tests.blood) uses a handler that loads the session, reads an incoming flash message and commits the session on every response. A peek opens a separate snapshot. It never commits it. Peeking multiple times leaves the next request's incoming messages intact. Use `peek(client, cfg, keys, "/demo/home")` to check path matching or omit the fourth argument to use the configured cookie path.

The helper uses the client's clock in Unix seconds. Keep the application's clock in sync. The result is `.None` if the client has no matching cookie. A present but invalid value follows the application's normal session-opening rules and can yield a fresh session. Assert expected values inside the session. Presence of a cookie alone cannot establish identity.

For server-side records, provide the same `session.Store` as the application. Use `init_stored` and `peek_stored` with the same arguments. Initializing again replaces all values, rotates the session identifier and retires the old reference through the store's version check. A client that cannot accept a secure cookie is rejected before the store changes. Both modes preserve unrelated cookies and request defaults. Use a fresh, disposable key ring and store in tests.

## Edit a pending browser session

[Phoenix.ConnTest](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/test/conn_test.ex#L249-L299)
lets a test put or clear flash without running an action. Use `edit`
after signing in or seeding the browser to prepare the next request
without starting a new session. The operations run in order, and the
last operation for a key wins.

```blood
sessiontest.edit(mut client, cfg, keys, [
    .Put { key: "locale", value: "fr" },
    .Delete("old_filter"),
    .Dismiss("hint"),
    .Flash { key: "notice", message: "Saved" },
])?
let ready = sessiontest.existing(client, cfg, keys)? ?? fail testkit.Error.InvalidCookie
assert ready.get("locale") == .Some("fr")
assert ready.flash("notice") == .Some("Saved")
```

- `Put` and `Delete` affect session values. `Flash` and `Dismiss` affect
  individual messages. `ClearFlash` removes every message staged so far.
  Other values, pending flash and the CSRF token survive an edit.
- `existing` inspects a matching cookie without creating a fresh anonymous
  session. Missing, invalid or expired cookies give `.None`. An optional
  path selects the request to inspect. Authorization remains an application
  decision.
- `edit` requires a valid session at the configured cookie path. It fails
  with `testkit.Error.InvalidCookie` when the session is missing. Updates
  use the normal session writer and the client's clock, including cookie
  lifetimes, key rotation and size checks. An empty edit only validates.
- For a server-side session use `existing_stored` and `edit_stored` with
  the same arguments. A missing record is a miss, and a store failure
  propagates. Updates use the current record's version. A conflict leaves
  the test browser unchanged. Use `init_stored` to deliberately replace a
  session.

The [tests](edits_tests.blood) send a protected POST with the original
CSRF token after editing a stored session. A missing token or a different
Origin still receives 403. A [port change](../#exercise-a-different-origin)
can leave the cookie in scope without making that port an accepted
Origin. The test explicitly sends the browser's Origin on each such
request. Reading or editing a fixture never commits a request that would
consume pending flash.
