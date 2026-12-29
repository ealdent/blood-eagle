# Browser sessions for sockets

`socket_session` is an optional adapter between [HTTP sessions](../../session/)
and [channel connection data](../). It verifies the browser origin, cookie
and cross-site request forgery (CSRF) proof before exposing a session to
application code. It works for WebSockets and long polling without adding a
session dependency to the channel hub or listener.

The adapter uses `session.existing` or `session.existing_stored`.
A failed lookup never creates a new anonymous session or requests
random bytes. A missing, expired or revoked session fails with
`session.Error.Forbidden`.

The returned value is a regular `session.Session`. Read the application's
private account grant from it, then use the account service to authorize
the socket and each channel. Successful proof only shows that the client
holds the expected browser session. Applications still decide which user
may join which topic.

## Admission

Use the same cookie configuration and key ring that served the page. Set
`session.Config.origin` to the canonical public HTTP or HTTPS origin.
A secure cookie requires HTTPS. The request Host must match the origin's
authority, including any nondefault port. The browser must send that exact
Origin. A same-origin long-poll request may omit Origin only with
`Sec-Fetch-Site: same-origin` and the matching Host. The adapter never
derives trust from forwarding headers. Run the listener's own origin
checks as well.

```blood
// Inside SocketHandler.connect with a trusted current time in Unix seconds.
let state = socket_session.open(req, config, keys, now) ?? return .None
let grant = state.get("account_token") ?? return .None
let binding = state.csrf()
// Verify the grant, then keep it and the original binding private.
```

Pass the CSRF token returned by the HTTP session to the stock Phoenix
client. The default source, `Proof.AuthToken`, keeps this proof out of
the URL.

```js
const socket = new Phoenix.Socket("/socket", {authToken: state.csrf})
socket.connect()
```

The Phoenix client sends this proof in an extra WebSocket subprotocol
or the long-poll `X-Phoenix-AuthToken` header. The transport decodes the
proof into `channels.Connect.auth_token`. Treat all request headers,
especially `Cookie` and `Sec-WebSocket-Protocol`, as sensitive. Do not
record them in access logs, traces, telemetry or diagnostics.

For clients configured to send `params: {_csrf_token: state.csrf}`,
select `.Query` explicitly on both admission and resumption. The proof is
then part of the request URL. Redact the whole query at every proxy,
logger and tracing layer. Long polling can also carry its transport token
in the query on either mode. Never use a session cookie or account grant
as the client proof.

Choose one proof transport. A duplicate decoded parameter, both sources,
an absent proof at admission or a mismatch is rejected. The adapter
allows at most 8 KiB each for the raw target and Cookie field, 512 bytes
for Host, 64 decoded query pairs and a 256-byte submitted proof. The
underlying session and socket policies may set tighter limits. Exactly
one cookie with the configured session name is required. Keep the
listener's normal duplicate-header protections enabled.

## Poll resumption and revocation

Retain the original `state.csrf()` in private server-owned connection
state. On every resumed poll GET and POST, use the stored binding in
`channels.Guard.resume`. Reject an error or any change of account grant.

```blood
let state = socket_session.resume(req, original_csrf, config, keys, now) ?? return false
let current = state.get("account_token") ?? return false
std.crypto.ct_eq(current, original_grant)
```

The adapter checks the current cookie against the original proof using
`Session.check` on every resume. It also checks any submitted proof.
The [Phoenix long-poll client](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/longpoll.js)
includes the auth token on GET and omits it on batched POST. A missing
header is accepted only during resumption with a verified binding.
Query mode requires its parameter even during resumption. An expired,
revoked or rotated session fails if its original binding no longer
matches.

Cookies cannot revoke an already open WebSocket. Check a live, revocable
account grant in `Guard.active` before handling messages or delivering
output. Use the listener's guarded entry point. The
[guest example](../../../examples/session_chat/) uses a nonblocking
directory lookup and stores the grant and binding only in the private
socket identity. It sends a public subject in a join reply and never
publishes the identity.

## Server-backed sessions

`open_stored` and `resume_stored` apply the same proof rules using
`session.Store` and propagate storage failures. Reads never commit a
session, rotate a cookie or consume a stored flash on behalf of a page.
Make those changes through ordinary HTTP. Use bounded workers for slow
lookups and a local, nonblocking authorization check in the owner.
A network or database read on the owner delays every connection.

Run `blood test pkg/channels/session --engine native`. The native cases
exercise encrypted and stored cookies, mismatched browsers, proof
selection, expired sessions, origin validation and revocation.
