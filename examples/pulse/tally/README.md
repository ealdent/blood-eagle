# Bird tally

One form counts birds. Start with HTML. Add a WebSocket only if you want
the released LiveView client to update the count in place.

From the repository root, run the following and visit
<http://127.0.0.1:4201/>. Use the numeric host. The demo checks it against
the configured origin. Set `BLOOD_PORT` to change the port.

```sh
blood pkg fetch
mkdir -p build
blood build tally.main --dev --frozen -o build/tally
build/tally
```

Click **Add one**. A successful native POST returns a 303 redirect.
Refresh the page and the count stays put. Another browser profile has
its own count. A stale form returns 409.

## Turn on connected updates

Stop the first process. The demo uses the same pinned browser dependencies
as [Field log](../phoenix/). No package manager is required for native forms.

```sh
npm ci --prefix examples/pulse/phoenix --ignore-scripts
build/tally --javascript
```

The document now loads the application's small bootstrap and the stock
Phoenix 1.8.19 and LiveView 1.2.0 modules. With scripting disabled the same
page still submits a native form. With scripting enabled the connected form
sends one event per submit. Reloading joins again with the latest count.

## Follow one submission

1. [The site](main.blood) issues a random HttpOnly cookie. It uses that
   private key to find one [managed page](../../../pkg/pulse/phoenix/PAGES.md)
   and sends a distinct opaque ticket in the HTML.
2. [The renderer](page.blood) puts the count, form version and forgery
   token in a single region. Each successful command adds exactly one,
   so the count equals the session revision in this example.
3. Native HTTP and the connected form both call `change`, which checks the
   token and displayed version. The returned transition renders the next
   count. The adapter commits the revision and returns either a fresh
   document for HTTP or a component diff for the channel.
4. A connected owner rejects native writes until the connection leaves.
   A stale form cannot repeat a count. The owner directory holds up to
   128 sessions and expires idle sessions after 20 minutes.

This is a loopback demonstration. The count lives in memory and is lost
on process exit. It uses a non-Secure cookie for local plain HTTP. Real
applications should use HTTPS, a Secure cookie, their own authenticated
identity and a durable store for counts that must survive restarts.

Run the [Chromium checks](../../../tests/pulse/tally.test.mjs) against the
built binary with the browser dependencies installed.

```sh
CHROMIUM_PATH="$(command -v chromium)" node tests/pulse/tally.test.mjs build/tally
```
