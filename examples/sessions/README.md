# Browser preferences on revocable sessions

A small HTTP example for [server-side sessions](../../pkg/session/README.md#store-state-on-the-server). The same [request handlers](main.blood) use an in-memory table, SQLite or PostgreSQL. There is no account system. Use disposable preferences, keys and databases on loopback. Cookies are deliberately non-Secure for this local HTTP test. Blood's [security guidance](https://github.com/anomalyco/blood/blob/v0.0.25/.github/SECURITY.md) applies.

## Start a listener

From the repository root with Blood 0.0.25 and a locked package checkout, run the following commands.

```sh
mkdir -p build
blood pkg fetch && git diff --exit-code package.lock
blood build preferences.main --dev -o build/preferences
build/preferences
```

The default is process-local memory and an ephemeral key. The listener uses port 4162 or `BLOOD_PORT`. For a persistent store set `BLOOD_SESSION_KEY` to at least 32 random bytes encoded with unpadded URL-safe Base64. Keep it outside source control and logs. Use the same key on restart and across processes sharing the store.

| `BLOOD_SESSION_STORE` | Additional settings |
| --- | --- |
| `memory` | Neither a path nor a connection URL is needed. |
| `sqlite` | `BLOOD_SESSION_PATH` names a disposable local file. |
| `postgres` | `BLOOD_SESSION_POSTGRES` contains a private PostgreSQL URL. Use test credentials. |

The [database adapter](../../pkg/session/sql/) creates two session tables and an expiry index. The listener starts a database owner inside the signal watcher's scope and drains it before shutdown. The optional `BLOOD_PREFERENCE_DELAY_MS` waits between loading a session and saving an edit (0 through 2,000 ms). This makes concurrent edits reproducible.

## Make a change

1. GET `/preferences`. Save the response cookie and the `csrf` value from the JSON body. The other fields are `preference` and `notice`. Clean reads retain the same cookie.
2. POST up to 6,144 bytes of plain UTF-8 to `/preferences` with the cookie and `X-CSRF-Token`. Send a matching origin if you include `Origin`. A saved change returns 204. Keep any new cookie. The next GET returns the notice `saved` once.
3. POST an empty body to `/renew`, `/reset` or `/discard` with the same protection. Renewal keeps values. Reset clears values. Both replace the session ID and CSRF token. Discard revokes the ID. GET again before the next write.
4. Two requests that loaded the same revision cannot both save. The loser receives 409 and no replacement cookie. Reload before deciding what to do. A missing CSRF token yields 403. Store capacity or availability failures yield 503.

An older bookmark at `/settings` redirects to `/preferences`. The handler
uses the [redirect flash policy](../../pkg/session/README.md#flash-through-redirects)
to carry a saved notice through that extra request. The 204 response from
POST keeps the default staging policy so the next page can display the notice.
Replace the cookie after **each** response that supplies one.

The application stores no other business state, so acknowledging a save requires only the session commit. GET `/health` is an inline route and does not access sessions or the database.

## Verify

```sh
BLOOD_RT_LOCKDEP=strict python3 tests/sessions/listener.py build/preferences
PG_BINDIR="$(pg_config --bindir)" BLOOD_RT_LOCKDEP=strict python3 tests/sessions/listener.py build/preferences --postgres
```

The second command also runs a private temporary PostgreSQL cluster. It needs a local server installation. Both tests use their own random cookie keys. They check the response after two concurrent updates, persistence after process exit, renewal, reset and revocation.
