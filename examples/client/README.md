# Folio, the migration example

Folio is a two-book React client with a local reference responder. The web toolchain lives here so the Blood packages can be used without Node.js.

## Run it

Use Node.js 22.18 or newer and npm. The tests use headless Chromium at `/usr/bin/chromium`. Set `CHROMIUM_PATH` if your browser lives elsewhere.

```sh
cd examples/client
npm ci
npm test
npm start
```

Open [Folio](http://127.0.0.1:3000/) and search for book ID `7`, a missing book (`99`) or an invalid ID (`abc`). The default reference responder supports these searches without Blood. **Choose edition** links to the server-rendered page and requires the full [Blood catalog](../../README.md) running locally.

## Move a route and roll back

With the Blood catalog running, stop the client server and restart it from this directory.

```sh
BOOKS_BACKEND=blood npm start
```

The browser still requests `GET /api/books/{id}`. The [development proxy](server.mjs) now forwards that request to Blood. The [reference responder](reference.mjs) continues serving `/api/collection` with the author, year and description. To roll back, stop the client server and restart with `npm start`. The HTML page and edition fragment under `/books/` always come from Blood.

Set `PORT` for the client (default `3000`) and `BLOOD_PORT` for the upstream listener (default `4000`). Both use loopback. The tests pick a free port for the client.

One literal path stays with the reference responder. A reader typing `featured` in Folio's ID field still gets the original invalid-ID message. Open [the Blood Eagle route directly](http://127.0.0.1:4000/api/books/featured) to get the featured book.

## Verify the change

To exercise a specific Blood build from the repository root, run
`python3 tests/migration.py build/catalog` after installing the client
dependencies. The test starts that executable on a free loopback port,
waits for it to accept connections and shuts it down on exit. You can
leave a local development server running on port 4000.

| Command | What needs to be running | What it exercises |
| --- | --- | --- |
| `npm test` | Nothing | React, local reference responses and mobile layout |
| `npm run test:api` | Plain Blood or Blood Eagle | Reference, switch and rollback, same client bundle and collection |
| `npm run test:migration` | Full Blood Eagle catalog | All API checks plus the edition form with JavaScript off, a live update, duplicate submissions during a slow request and a page reload |

[Browser tests](browser.test.mjs) compare the HTTP status, JSON content type, field types and values with [fixed cases](fixtures.json) and check what the reader sees. Keep the cases independent of the server implementation. Passing these tests covers this example client only.
