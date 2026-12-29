# Private echo with a browser session

Start a temporary guest account, join its private channel over WebSocket
or long polling, and echo a message. Change the transport without signing
in again. Sign out to revoke access on every connection with that grant.

The example binds to loopback. It creates a fresh, random guest account
on request and consumes its synthetic sign-in link internally. It accepts
no user-supplied email address or choice of identity. A real sign-in flow
must prove ownership of an account separately. The in-memory directory
holds at most 128 guests per run. Restarting clears them. Account grants
expire after 30 minutes.

## Run

From the repository root, install the pinned browser client used by the
chat tests. The JavaScript library belongs to this example. No part of
the Blood framework depends on npm.

```sh
npm ci --prefix tests/chat
blood build session_chat.main --dev -o build/session-demo
build/session-demo
```

Open [127.0.0.1:4171](http://127.0.0.1:4171/). Use the numeric address.
The server checks the exact origin and Host. To change the port, set
`BLOOD_PORT`. The example loads its local page, JavaScript and the installed
Phoenix client at startup, so run the binary from the repository root.

## How it works

1. `GET /session` issues an encrypted, HTTP-only session cookie and
   returns its cross-site request forgery (CSRF) proof. Responses use
   `Cache-Control: private, no-store`.
2. `POST /session/start` checks the origin and CSRF header, resets the
   browser session, creates the guest and stores the private account
   grant in the encrypted cookie. The page receives a fresh proof and
   the account's public subject.
3. The [page](guest.js) opens a stock Phoenix socket. The
   [session adapter](../../pkg/channels/session/) checks the proof,
   cookie, origin and Host. The [handler](rooms.blood) verifies the
   active grant and retains the grant and original proof in the
   server's private socket identity. It accepts only
   `account:<public subject>` for that account. The server ignores
   any claimed identity in a join payload.
4. A resumed poll checks the original proof against the current cookie
   and compares the account grants. The live guard checks every
   connection against the directory. A busy directory fails closed so
   the listener never waits behind a contended directory lock. In this
   example a concurrent account change can therefore require reconnecting.
5. `POST /session/end` checks CSRF, revokes the account grant and expires
   the cookie. Pending polls and WebSockets lose authorization when
   the owner checks them again. Independent guests stay active.

All three HTTP session routes run on the listener's bounded HTTP workers.
The socket owner uses only local checks. The listener accepts plain HTTP
for this loopback demo. Use HTTPS and secure cookies for real accounts.

## Choosing the proof transport

The default `BLOOD_SESSION_PROOF=header` uses the Phoenix client's
`authToken` option. The browser sends the proof in the WebSocket
subprotocol offer and on polling GETs. The stock client omits that
header on polling POSTs. A valid resume still requires the cookie
bound to the original proof.

For clients using `params: {_csrf_token: ...}`, run
`BLOOD_SESSION_PROOF=query build/session-demo`. This places the CSRF
proof in the socket URL. In both modes a polling token can appear
in query strings. Suppress full URLs and credential-bearing headers
in access logs, proxies, traces and diagnostics. Neither mode should
send a private account grant to client JavaScript.

## Verify

```sh
blood test pkg/channels/session examples/session_chat --engine native
CHROMIUM_PATH=/usr/bin/chromium python3 tests/chat/session_browser.py build/session-demo
```

The browser check uses two independent Chromium contexts and both
transport modes with the unmodified Phoenix client. It verifies that
cross-account joins, mixed proofs and stale proofs fail. It keeps extra
WebSocket and polling connections open during logout and checks that they
lose access while the second guest can still send messages. Native tests
also cover a replacement cookie for the same grant and server-backed
session revocation.

## Measure admission work

```sh
blood build session_chat.main --dev -o build/session-profile
BLOOD_SESSION_PROFILE=1 build/session-profile > build/session-profile.jsonl
python3 tests/chat/allocations.py --session build/session-profile.jsonl
```

This mode runs in one process and exits without opening a listener. It
emits one Blood benchmark report per case. Each case creates a temporary
key and session with a 43-byte example grant before measurement. The
checksums count recovered grant bytes or confirmed rejections. No cookie,
proof, grant or key appears in the reports.

Compare `session_cookie` for successful HTTP session recovery with
`session_auth_token` and `session_query` for socket admission. The latter two
also check the request, origin and browser proof. `session_resume` checks
the cookie against the original proof on a polling request that omits
the auth header. `session_invalid` measures an invalid cookie with a
well-formed origin and proof. The measurements exclude the account
directory, wire parsing, TLS and network I/O. Compare allocations and
heap bytes separately from timing. Use an idle host for timing.

### Cookie admission allocations

On Blood 0.0.25 with `--dev`, the original profile (714cca7) showed
five extra allocations on an authenticated WebSocket. The adapter now
borrows the Cookie, Host and query text and scans cookie names in place.
Invalid cookies no longer require a fresh anonymous session. The same
15-sample fixture reported these per-iteration counters.

| Operation | Original allocations | Current allocations | Original heap bytes | Current heap bytes |
| --- | ---: | ---: | ---: | ---: |
| HTTP cookie | 18 | 18 | 2848 | 2848 |
| Socket authToken | 23 | 20 | 3792 | 2976 |
| Socket query | 24 | 20 | 3856 | 2976 |
| Resumed poll | 24 | 21 | 3856 | 3040 |
| Invalid cookie | 9 | 5 | 552 | 328 |

The optional check allows two additional 64-byte allocations over
ordinary cookie recovery for either admission mode, and three for a
resumed poll. Invalid cookies have a separate five-allocation and
384-byte budget. The checker allows 16 bytes of sizing variation.

These are cumulative allocations per check. The fixture runs locally
with temporary credentials. It measures neither retained memory nor
end-to-end connection latency.
