# Files, event subscriptions and incremental reports

The same Blood executable runs a development listener, builds a static generation, serves it alongside stream routes, and cleans generated artifacts. The example's JavaScript is optional and lives only in its development page.

```sh
mkdir -p build
blood build streaming.main -o build/streaming
export BLOOD_ROOT="$(mktemp -d)" BLOOD_PORT=4140
cp -R examples/streaming/site/. "$BLOOD_ROOT"
BLOOD_MODE=dev build/streaming
```

Open [the reload page](http://127.0.0.1:4140/reload.html) and edit `$BLOOD_ROOT/reload.html` or `app.css`. A dedicated task scans the filesystem while the HTTP workers serve files. The browser subscribes once and reloads on a change. Stop with Ctrl+C, then keep the same environment for the next two commands.

```sh
BLOOD_MODE=digest build/streaming
BLOOD_MODE=serve build/streaming
```

The serving listener uses the [manifest](../../pkg/assets/README.md) for gzip and immutable cache headers. It routes ordinary files and POSTs to bounded workers. Its inline [stream handlers](../../pkg/streams/README.md) send one CSV batch at a time or subscribe to server-sent events. Use separate terminals for the event listener and the publisher.

```sh
curl -N http://127.0.0.1:4140/events
curl --data-binary 'quarterly report ready' http://127.0.0.1:4140/publish
curl -o report.csv 'http://127.0.0.1:4140/report.csv?rows=100000'
```

A publication returns the number of connections whose queues accepted it. The example caps simultaneous CSV streams at two. Additional report requests receive 503 while event delivery and files remain available. The demo topic is public to local clients. Add application authorization before publishing sensitive data. Once the server stops, `BLOOD_MODE=clean build/streaming` removes all tracked generations from the selected root.

## Public links

In serving mode, open [/reports](http://127.0.0.1:4140/reports) to try the
CSV and event routes. The application builds this HTML once, using the
same declarations as the stream router. Its stylesheet URL and integrity
attribute come from the loaded manifest. The page works without JavaScript.

When a proxy strips a public directory, set `BLOOD_PUBLIC_BASE` to the
external HTTP(S) origin and directory. Set `BLOOD_ASSET_BASE` separately
when a file server delivers the digested assets. For example, run the
following command after building the manifest.

```sh
BLOOD_MODE=serve BLOOD_PUBLIC_BASE=https://read.example/library \
  BLOOD_ASSET_BASE=https://files.example/v3 build/streaming
```

The report page links to `https://read.example/library/report.csv?rows=10000`.
The stylesheet and its relative assets come from the matching generation at
`https://files.example/v3/`. Configure cross-origin stylesheet access on that
server for browsers to check integrity. Without an asset override, styles
follow the public base. Without either setting, links use local paths.
The listener still receives `/reports` and `/report.csv`. The original static
index and the development server keep their local links.

To select a different stylesheet, add the file to the root **before**
digesting. In serving mode set `BLOOD_STYLESHEET='styles été/reader + 100%.css'`.
Use the exact decoded relative manifest key. To start from an encoded
local URL with a query or fragment, set only the following variable instead.

```sh
BLOOD_MODE=serve \
  BLOOD_STYLESHEET_TARGET='/styles%20%C3%A9t%C3%A9/reader%20%2B%20100%25.css?theme=dark#chart' \
  build/streaming
```

The lookup uses just the decoded path. The published fingerprint ends in
`?vsn=d&theme=dark#chart`. The server receives the query. The browser keeps
the fragment. Both settings together, a malformed target or a missing entry
exit with status 2 before listening. With neither setting, the page uses the
digested `app.css` if available and otherwise links to `/app.css` without an
integrity attribute.

The [checked link](../../pkg/assets/README.md#checked-asset-links) provides
both the encoded URL path and integrity value. The asset base supplies the
origin and optional deployment directory. A CDN should remove its own
directory when forwarding the request and preserve the encoded path.
Integrity applies to the bytes after CSS rewriting and HTTP decompression.

The [base parser](../../pkg/routes/README.md#public-directories-and-static-urls)
rejects malformed settings before binding the listener. The app reports
the setting name and exits with status 2. The [wire checks](../../tests/assets/listener.py)
exercise root, prefixed and separate asset destinations, including with
a different incoming Host header. They also request the rendered stylesheet
from the loopback origin after removing the CDN directory. They compare its
identity bytes with the HTML integrity attribute and the decompressed gzip
response. No external CDN is contacted.

## A child application under two mounts

The optional [field guides](guides.blood) mode runs an index, a current
edition and an archive on the bounded HTTP endpoint. Use the same
`BLOOD_ROOT` and `BLOOD_PORT` as above. Digesting first makes the
stylesheet link carry an integrity value.

```sh
BLOOD_MODE=digest build/streaming
BLOOD_MODE=guides build/streaming
```

Open [the catalogue](http://127.0.0.1:4140/), choose Canal + Lake, then
follow Continue, Français and Ancienne édition. The links keep the selected
branch and chapter. The child serves `/` and `/chapters/{number}` in
both editions. No JavaScript or language cookie is involved.

The parent renders the catalogue once before listening. It selects the
current and archive tables by configured names, then
[binds their mounts](../../pkg/routes/README.md#linking-to-a-sibling-before-a-request-exists)
from a typed record or named fields. In a chapter request, the parent
captures the active mount, prepares the other language and edition, and
hands all three choices to the same child. Each finished link passes its
own router and its selected parent. Incoming query values never appear on
the canonical or navigation links.

A deployment can give archived pages a separate origin and directory.
For example, a proxy can map both public addresses below to this listener.

```sh
BLOOD_MODE=guides BLOOD_PUBLIC_BASE=https://read.example/current \
  BLOOD_ARCHIVE_BASE=https://history.example/previous \
  BLOOD_ASSET_BASE=https://static.example/spring build/streaming
```

The archive link for chapter 1 under Canal + Lake is
`https://history.example/previous/archive/en/org/Canal%20%2B%20Lake/chapters/1`.
Strip `/previous` before forwarding the request. With no archive override,
the archive uses the current public base. With no public base, the example
uses its configured loopback port. Request headers never choose the origin.

The stylesheet always uses the asset base or the current public base, even
when a chapter moves to the archive. The proxy or asset server must allow
cross-origin stylesheet access if origins differ. This keeps the same
[endpoint-only asset scope](https://github.com/phoenixframework/phoenix/blob/v1.8.19/test/phoenix/verified_routes_test.exs#L643-L648)
and [endpoint integrity lookup](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L923-L935)
as Phoenix 1.8.19. A Phoenix [per-request static override](https://github.com/phoenixframework/phoenix/blob/v1.8.19/lib/phoenix/verified_routes.ex#L599-L605)
uses a validated path directly. This example applies its configured asset
origin after manifest lookup to keep the fingerprint and integrity value
together. The [loopback checks](../../tests/assets/listener.py)
follow the rendered links, compare the integrity value with the served
bytes and mix both editions under concurrent load. The
[browser check](../../tests/assets/guides.mjs) disables page JavaScript,
follows both language and edition switches and checks the stylesheet
was applied on every page.

## Checks

```sh
blood test pkg/assets pkg/staticfiles pkg/streams pkg/devserver
python3 tests/assets/listener.py build/streaming
npm ci --prefix tests/chat --ignore-scripts
python3 tests/assets/browser.py build/streaming
BLOOD_SAMPLES=100 python3 tests/assets/bench.py build/streaming > build/streaming.json
```

The socket test uses only the Python standard library. It changes real files in a temporary directory, checks SHA-512 and gzip against the generated files, fills the report slots with slow readers during fan-out, and verifies request limits and shutdown. The browser test uses the pinned Playwright client from the chat tests. Set `CHROMIUM_PATH` if Chromium lives outside `/usr/bin/chromium`.

Timings include loopback client work and any required reconnection. The benchmark covers incremental builds including process startup, identity and gzip responses, revalidation with idle event subscribers, CSV generation, publish-to-receive time through every subscriber, and edit-to-notification latency at a 100 ms scan interval. Use a release build and an otherwise quiet machine for comparisons.

## Download one asset

In serve mode, `curl -OJ http://127.0.0.1:4140/download` saves the application's mark as `Eagle mark.svg`. The [worker](app.blood) selects `mark.svg` regardless of the query, limits each selection to 256 KiB and uses [controller file responses](../../pkg/controller/README.md#send-a-download). Use `curl -i -H 'Range: bytes=0-19' http://127.0.0.1:4140/download` to request just the first 20 bytes.

## Stream a larger file

`GET /download/sample` returns eight bytes starting at offset one as `sample.txt`. The worker supplies the offset and length. A browser range or a whole-file validator leaves that selection unchanged.

In serve mode the worker also accepts `GET /archive`. Put a disposable file named `archive.bin` in the demo's **public** root. Both `/archive.bin` and `/archive` can read this file. Keep private downloads in a separate trusted directory in a real application.

The [worker](app.blood) opens the file and hands it to one of two [file readers](../../pkg/streams/files/). Each has room for a single 64 KiB block and a three-second idle timeout. The example limits selections to 64 MiB. File readers and CSV streams have separate limits. Two stalled archives leave HTTP workers and CSV slots available. [The listener](main.blood) binds once, starts both groups, drains on shutdown and joins both groups before releasing their resources.

Run `python3 tests/assets/files.py build/streaming` for byte ranges, admission, truncation and cleanup. On Linux `python3 tests/assets/file_bench.py build/streaming` compares full and paused downloads with the buffered route.
