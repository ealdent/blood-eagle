# Folio reading list

A server-owned reading list with ordinary HTML forms and an optional WebSocket. Add, finish, reorder, filter and remove books. Search by title or author, review progress and save a private reading note. With scripting disabled, native forms submit to the same state owner. The [optional application client](CLIENT.md) supplies keyed DOM edits and hook lifecycles. Folio chooses its transport, navigation rules and note shortcut. The [Pulse](../../pkg/pulse/README.md) and [views](../../pkg/views/README.md) packages depend only on Blood's HTML library.

## Run from the repository root

```sh
mkdir -p build
blood pkg fetch
blood build reading.main -o build/reading
build/reading config
BLOOD_PORT=4100 build/reading
```

Open [the reading list](http://127.0.0.1:4100/). The application reads its stylesheet and scripts from `examples/pulse` at startup. `BLOOD_PORT` defaults to 4100. Use the displayed loopback address or localhost. Stop with Ctrl+C.

The application holds up to 128 shelves in memory. An opaque, HTTP-only same-site cookie identifies a shelf shared by tabs in the same browser profile. A separate form token protects writes and channel joins. Each shelf holds up to 40 books. It expires after 20 idle minutes and disappears on a server restart. Reopen the page to start a new shelf. This is a local example with plain HTTP and a non-Secure cookie. Use only test data.

## Search and independent results

Open **Find a book** or request `GET /search?q=castle`. A normal form post filters the reader's current books by title or author. The search uses simple Unicode lowercase mappings. A **Show details** button expands one result, displaying its author and reading status. A new tab receives a new search session, even when two tabs share the same shelf.

The optional [search module](search.js) uses the same browser client as the socket pages. It enhances the ordinary form with POST requests asking for JSON. Input waits 180 milliseconds after the most recent keystroke. If an earlier request is still outstanding, the client keeps only the latest queued input. The status reports the number of matches and each updated details button keeps keyboard focus. A failed request suspends enhancement, leaving the ordinary form available to retry.

[Search actions](search.blood) check the reader cookie, forgery token, search stream and revision. A native button supplies its book key. A Pulse click supplies both a target and a value, which must match a visible result. If the query and shelf revision still match, an independent child update can commit just that card. A changed search or a shelf edit in another tab runs full reconciliation. An expanded result stays expanded across assign changes and moves. A removed result loses its local state.

**Show all details** and **Hide all details** are ordinary submit buttons. A submitted query or a change to the shelf first determines the new set of matching books. When the query and shelf are current, the server selects only cards whose visibility needs changing. One [batch update](../../pkg/pulse/batch.blood) advances the search revision once and writes those cards in result order. Repeating an action with no work keeps the current revision. With JavaScript enabled, already open cards keep their existing DOM nodes and the button retains focus.

The form posts to `/search`. These transient interactions do not change a book or append history entries. Each reader has room for eight search sessions. Each session expires after five idle minutes. A ninth search replaces the least recently used search, leaving the shelf and private note alone. A page exit can send a best-effort close event. Reloading starts a fresh search. Script-free tabs rely on expiration for cleanup.

## Follow an interaction

1. [The HTTP handler](http.blood) accepts `GET /` or `GET /?show=finished`, creates or resumes a session, and renders the whole page. A regular POST to `/event` validates its form token, applies the action and redirects with 303.
2. [The browser](reading.js) can also join `pulse:shelf` at `/socket/websocket?vsn=2.0.0` with its form token and revision. [The channel](channel.blood) checks the request origin, cookie and join token. It sends private replies. A row event carries a target key that must agree with the book ID.
3. Both paths call [the same state transition](shelf.blood). A bounded stream owns the books. [The renderer](page.blood) reuses unchanged book markup when its complete input matches, then compares the old and new frames. The browser applies only changed regions and moves existing nodes. Filter links update history. Back and Forward load the matching view through the same handler.
4. Each accepted transition increments the revision. A stale tab or a client reconnecting after a lost reply receives the latest snapshot. The server skips the stale action. The browser asks the reader to review the shelf before resubmitting. Other tabs are refreshed on their next event or reconnect. There is no automatic retry of a write.

The [socket listener](../../pkg/channels/socket/README.md) runs ordinary HTTP on a bounded worker pool with up to 32 requests in flight. Excess HTTP requests receive 503. Channel callbacks run on the event loop, so the demo keeps them short. The [registry](../../pkg/pulse/registry.blood) gives a callback exclusive use of one shelf while allowing unrelated shelves to proceed. It admits up to eight sockets per shelf. A concurrent HTTP request on a busy shelf receives 503 and a retry hint. A busy socket reconnects to synchronize. It never replays the write.

## Navigate while keeping a reading note

Open **Progress** to see completion counts, the next unread book and links to the two filtered lists. The same progress report has a [direct URL](http://127.0.0.1:4100/progress). At the bottom of either page, **Reading note** accepts up to 160 characters on one line. Save an empty field to clear it.

- [The HTTP routes](http.blood) render complete pages for `/`, the filter URLs and `/progress`. The note form posts to `/note` with its own revision, a form token and an allowlisted return path. A saved note survives a reload or an ordinary link traversal for the lifetime of the in-memory reader.
- [The Pulse route handler](navigation.blood) resolves the same destinations. Filter changes send a keyed patch. A visit to another page sends the new contents of `#screen` and commands for the URL and title. The browser remounts that section and leaves the note input in place. Back and Forward use the browser's chosen URL without appending a new history entry. The editor and search page load as separate documents.
- The client keeps one detached list while the progress report is open. A return visit includes the list's outlet, path and revision. A match restores its nodes, open controls and input state. If another tab changed a book, the server instead returns a complete fresh list. A reload discards this in-memory browser cache.
- [The reader](memo.blood) owns a shelf session and an independent note root. Saving a note checks the note's revision and never renders books, even when an upload is waiting on a chunk. The client tracks two outstanding request references and deadlines. An acknowledgement for one cannot finish the other. A stale note reply contains the saved note and preserves newer input for review.
- A rejected note leaves the last saved text intact. Its field and error message stay in the rendered HTML, so a reload can still display the form. [Post-render cleanup](../../pkg/pulse/README.md#temporary-render-inputs) drops the separate draft and feedback strings from the model. The validation result stays available for the HTTP 422 response. Clearing those fields does not erase their rendered copy.
- On reconnect, [the channel](channel.blood) compares both revisions. A stale progress report gets a fresh report. The shelf and note recover independently. The client can re-request a read-only visit interrupted during history traversal. It never replays a submission or upload. If the socket closes before the server receives a write, the client warns the reader even when the revision still matches. Replies preserve edits typed after submission. Unsaved drafts survive Pulse visits in the same document. A full reload recovers saved server state.

Each reader has one authorization and expiry boundary. The registry serializes short callbacks for that reader. The note and shelf do not require separate threads or separate WebSockets. The selected shelf filter is currently part of the shared shelf state, so another tab's filter change can invalidate a stale shelf revision.

## Edit the entire shelf

Open **Edit books** or visit [the editor](http://127.0.0.1:4100/edit). This page always uses ordinary HTML. Change titles, authors and completion status. Use the arrows to move a book while keeping unsaved text attached to it. Only **Save changes** writes to the shelf. **Cancel** discards the draft.

1. [The editor](editor.blood) declares typed column slots. Its grid renders a label, field, stable ID and optional validation message for each editable value. Every book includes one hidden order marker.
2. A POST to `/edit` carries the complete draft. The handler checks the session, form token and revision. The [nested field decoder](../../pkg/views/nested.blood) compares the order markers with the shelf's known IDs and rejects unexpected fields inside the books namespace. Title and author appear once per book. A checked box submits its hidden fallback followed by the checked value.
3. Moving a row returns a reordered draft without touching the list or its revision. A URL fragment keeps the moved row in view. A validation failure returns 422 with the edited values and focuses the first invalid field. A stale save returns 409 with the current shelf, so the user can review concurrent changes.
4. A valid save replaces the stream in one transition. The same keyed renderer can move existing rows and reuse unmodified book markup. A redirect returns to the previously selected filter. Another open Pulse tab synchronizes on its next interaction.

The listener accepts up to 128 KiB per request body so all 40 rows can contain the maximum number of four-byte characters after URL encoding. The editor permits 203 pairs, covering five pairs per book and three form fields. The event route still limits its body to 4 KiB, and the multipart parser allows 6 KiB including file headers. The [browser suite](../../tests/pulse/browser.test.mjs) submits a full shelf with 120-character titles and 80-character authors.

| Interaction | Stream operation | State retained |
| --- | --- | --- |
| Add a book | `put` | Appends with a new key |
| Mark finished | `update` | Replaces one existing value at its position |
| Pin a book | `move_to` | Reorders the existing key |
| Remove a book | `remove` | Discards only that value |
| Save batch edits | `reset` | Keeps the submitted order and existing keys |
| Replace from a file | `reset` | Issues fresh IDs after the full file passes validation |

## Import a file

Open **Import a text file** below the list. Choose up to 4,096 bytes of UTF-8 text with one title on each line. Empty lines are skipped. Each title may have up to 120 Unicode scalar values. An invalid title or insufficient shelf space rejects the whole batch. The server treats titles as plain text.

Imports append by default. Check **Replace all existing books** to discard the shelf and insert the new batch with fresh IDs. The server remembers this choice at the start of the transfer and checks the file and revision before changing any book. Validation failure, cancellation or a concurrent edit leaves the old books intact.

- A browser using ordinary HTML posts one multipart form to `/import`. The HTTP worker checks the cookie, form token, revision and limits, validates the file and redirects to the current list.
- With the socket connected, the browser sends `upload:start`, then waits for an acknowledgement after each 512-byte chunk. Each `upload:chunk` carries its byte offset and Base64 data. The server owns a separate transfer for each authorized connection. Only a complete transfer goes to the bounded [validation worker](imports.blood). The worker receives file bytes and returns a value. It has no page state.
- The browser polls `upload:status` while validation runs. The socket owner takes the result, checks the revision and commits one change through the same renderer as the native form. The page shows an explicit cancellation control. Disconnection drops the partial file and cancels unclaimed work. A stale revision returns a fresh snapshot and the import is discarded.
- Up to 32 files may be in flight. A transfer expires after 30 seconds without a chunk. Unclaimed job results expire 30 seconds after submission. Idle records are reclaimed on the next start. The server closes the queue and joins its worker on shutdown.

The [startup code](main.blood) installs the signal watcher before starting the validation worker. Starting a worker first let SIGTERM kill the process before it could drain. The browser fixture checks for a clean exit after every run.

Only the application supplies the JavaScript, endpoint names and chunk encoding. [Pulse uploads](../../pkg/pulse/uploads.blood) accept byte slices on any transport. [Jobs](../../pkg/pulse/jobs.blood) also support application-specific inputs and results.

## Why cache complete book regions

A baseline run with Blood 0.0.23, seven samples per variant and a full 40-book shelf reported 286 allocations per toggle for the fresh render and 83 with reuse. After sharing the artwork and native button intents, the same run reported 125 allocations with a fresh render and 79 with reuse. Each note save used 19 allocations on both three-book and 40-book shelves. These counts include the transition, rendering, diff and serialization. They exclude transport and the owner lookup. The example now checks the complete previous book before copying its sealed markup. The [equivalence tests](shelf_tests.blood) compare this output against fresh rendering when rows are added, removed, filtered, updated or moved. Rerun the benchmark when the row markup changes. Shared build traffic made wall-clock timings too noisy for a stable latency claim.

## What travels over the wire

Each book row originally repeated its title in three button labels, embedded three drawings and repeated its native button action in Pulse attributes. The measured cost was highest on cold visits to a full list. The document now defines shared vector artwork and accessible label text once. Each button references its title with `aria-labelledby`. The client combines the native action with the containing region key and the server still checks that the submitted ID and target agree.

In a ten-pair comparison with Blood 0.0.23 and a 40-book shelf, the two browser benchmarks below reported these mean UTF-8 response sizes, rounded to bytes. The measurement excludes headers, protocol framing, assets and DOM updates.

| Interaction | Previous bytes | Shared artwork and native intents |
| --- | ---: | ---: |
| Toggle one book over the socket | 2,100 | 1,632 |
| Toggle with POST and redirect | 54,914 | 39,796 |
| Visit the whole list over the socket | 58,264 | 41,336 |
| Restore the unchanged list over the socket | 258 | 258 |
| Save a note over the socket | 615 | 615 |
| Load the progress report directly | 2,159 | 2,726 |

A cold socket visit still needs to escape the list HTML inside JSON. Returning to an unchanged list avoids sending it altogether. A direct report load now includes 567 extra bytes so the next Pulse list can use its artwork. The same benchmarks reported 615 bytes for a note save on a three-book shelf.

## Verify

```sh
blood test pkg/views pkg/pulse examples/pulse
blood bench examples/pulse -k shelf --json
blood bench examples/pulse -k card --json
npm --prefix examples/client ci
node tests/pulse/browser.test.mjs build/reading
node tests/pulse/bench.mjs build/reading 100 > build/reading.json
node tests/pulse/bench.mjs build/reading 100 screens > build/screens.json
node tests/pulse/bench.mjs build/reading 100 search > build/search.json
```

The browser suite and benchmark use the existing Playwright dependency. Set `CHROMIUM_PATH` to a Chromium executable if it is outside `/usr/bin/chromium`. Both start their own listener on a free port and check graceful shutdown.

- [Blood tests](shelf_tests.blood) compare incremental output against a fresh render. [HTTP tests](http_tests.blood) cover cookies, token enforcement, stale actions, duplicate fields and form redirects.
- [Browser tests](../../tests/pulse/browser.test.mjs) exercise native submission, history, row identity, mobile layout, validation, session isolation, stale tabs, reconnect after a lost acknowledgement, replacement imports, a full 40-row editor submission, independent search tabs, debounced requests and native retries.
- [Microbenchmarks](bench.blood) toggle one row on a full shelf and encode its patch, comparing fresh rendering against region reuse. The same command measures note saves on three-book and 40-book shelves. Run `blood bench examples/pulse -k card` to compare a targeted detail toggle on three or 40 books with rebuilding the whole 40-book result set. [The wire benchmark](../../tests/pulse/bench.mjs) alternates pairs of equivalent form and socket actions in Chromium with 3 and 40 books. It includes the form's redirect and final document. It excludes connection setup, DOM updates and external assets. Byte counts are UTF-8 response text, excluding transport headers and framing. Output includes raw samples, median and p95 latency. The `search` suite compares two POST responses for the same details action, a complete document or one changed card. The optional `screens` suite measures note saves and visits to the report and list. It compares WebSocket replies with a native form and direct GETs respectively. The `restore` rows model a return to an unchanged list held by the browser.

### Cost of opening a result

One local run of the code in `32fe04f` on Blood 0.0.23 and Chromium 156 alternated 100 POST pairs after 10 warmups. Both requests changed the same card. The transfer counts include response text only. The server benchmark ran seven samples with a 25 ms target and included rendering the change and encoding the patch.

| Books | Mean patch bytes | Mean full-page bytes | Allocations per child update | Heap bytes per child update |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 660.7 | 2,767.7 | 7.5 | 3,123.5 |
| 40 | 661.7 | 19,098.7 | 7.5 | 3,124.5 |

Rebuilding all 40 result components for the same toggle used 106.5 allocations and 60,336.5 heap bytes per iteration. The fractional counts reflect alternating expansion and collapse. This difference motivated the dedicated child update when the query and shelf revision still match. The server still holds the other cards in memory. Timing varied substantially while other builds shared the CPUs, so these results describe allocation and transfer costs only.

### Updating all visible details

Run `blood bench examples/pulse -k card_batch --samples 7 --min-ms 25 --json`. Each iteration expands or collapses the 40 visible results, then encodes the JSON reply or replies. Mounting the shelf, filtering, networking and browser rendering are outside the loop. Seven samples on Blood 0.0.24 gave the following averages.

| Update for 40 cards | Revisions | Allocations | Heap bytes |
| --- | ---: | ---: | ---: |
| One batch | 1 | 199 | 107,934 |
| Rebuild the search | 1 | 252 | 139,502 |
| Dispatch each card independently | 40 | 300 | 125,042 |

To time the same batch when the encoder is allowed to reject it, include `card_batch_encoded`. It uses the same card renderer and command list, then encodes the reply before committing. A failed encoder leaves all cards at their prior state and revision. On Blood 0.0.25, both the ordinary and rollback-capable batches used 199 allocations and about 109 kB of cumulative heap traffic, with no buffer copies. The full rebuild used 252 allocations and about 140 kB. This comparison used `-k batch --samples 12 --min-ms 80 --json` on a busy host and excludes browser latency.

The [search tests](search_tests.blood) compare the batch with a full rebuild after each action, including the exact changed bodies, commands and final snapshot. Independent clicks also send per-card focus and status commands. They illustrate the cost of repeated user actions. The server still renders every card whose visibility changes. Shared CPU load made elapsed times too variable for a latency comparison.
