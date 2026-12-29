# Field log

An ordinary server-rendered birdwatching log with an optional, unmodified [Phoenix LiveView 1.2.0](https://github.com/phoenixframework/phoenix_live_view/tree/v1.2.0) browser client. The server is Blood. The [phxview adapter](../../../pkg/pulse/phoenix/README.md) translates the same keyed frames used by [Folio](../README.md) into LiveView joins and replies.

## Run it

Start in the repository root after fetching the workspace's Blood packages.

```sh
mkdir -p build
blood build phxboard.main -o build/phxboard
build/phxboard
```

Visit [the log](http://127.0.0.1:4200/). Set `BLOOD_PORT` before startup for another local port. This mode reads the stylesheet and observer layout. It does not read, serve or load any JavaScript. Record a species, star a sighting, move one to the top, remove a row and follow the **Starred** link. The form and links work without scripts in all modes.

To opt this specific application into JavaScript, stop the server, install its pinned browser packages and choose one startup flag.

```sh
npm ci --prefix examples/pulse/phoenix --ignore-scripts
build/phxboard --javascript
```

`--javascript` uses WebSocket. The separate `--auto-upload` mode uses WebSocket and transfers a selected file immediately, before the user chooses **Import**. `--external-upload` starts a separate HTTP upload on selection through a named LiveSocket uploader. `--long-poll` runs the same application with the official Phoenix long-poll transport. The [application module](log.js) selects the transport and installs status and observer hooks. It loads the released Phoenix 1.8.19 and LiveView 1.2.0 modules from the same origin. The npm lock belongs to this optional example. Neither the framework nor application compilation needs npm.

### Group sightings in the index

Open **Index** in the navigation. Show **Details** for Brown pelican, choose **Group by species**, then collapse and expand Brown pelican's group. Moving the sighting preserves its open detail. Collapsing the group unmounts the sighting, so expanding it starts with the detail closed. **Back to sightings** returns to the log and its previous filter.

The [component loader](outline.blood) asks for one [tree level](../../../pkg/pulse/TREES.md) at a time. A heading chooses the grouping, each group owns its expanded state and each sighting owns its detail. The index covers the whole log, including unstarred sightings. The largest possible tree has 81 nodes at three levels, with one group per distinct species and forty sightings. A detail action updates one leaf. Changing the grouping or collapsing a group recalculates the visible tree.

Choose **Show all details** on **Other sightings** to open Brown pelican and Snowy egret together. **Hide all details** reverses the change. These controls appear on expanded groups with two or more sightings. Each submits the group's existing form, including when JavaScript is disabled. The server resolves the current children from the tree and applies one [batch](../../../pkg/pulse/TREES.md#update-more-than-one-leaf). The browser never chooses a list of child keys. The connected version sends one reply containing only the changed leaves.

Choose **Reverse order** on the same group. The [branch update](../../../pkg/pulse/TREES.md#supply-a-new-input-to-one-branch) reverses the group's list of log positions. Each sighting moves with its own open detail, ID and original position. **Restore log order** changes only this group. Reloading the index keeps that order. A different grouping starts in log order. Neither action changes the underlying log.

The [nested projection](../../../pkg/pulse/phoenix/TREE.md) places each sighting inside its group's wrapper. The markup has the same hierarchy before and after connecting. Regrouping moves the sighting between parents and keeps its component ID. A collapsed sighting that returns later gets a fresh ID.

For a group with at least two entries, choose **Print group**. The sheet shows only that group's sightings in their displayed order and lists their original log positions. **Back to index** returns to the interactive grouping. The sheet contains no scripts, edit tokens or forms.

The [group print handler](outline_sheet.blood) reads the current list of children from the server. The external print button belongs to the group form. It names the order the reader saw. LiveSocket sends one [nested form handoff](../../../pkg/pulse/phoenix/TREE.md#hand-one-component-form-to-http) to the group. The child components stay in place until HTTP takes over. With JavaScript disabled the same form goes directly to HTTP.

Both paths verify the form token, source revision, expanded group and expected order. A changed order or closed group returns 409 from HTTP. The printable page is a read-only POST result. Refreshing it can ask the browser to resubmit, and the server rechecks the same conditions. No printable copy is retained.

The [index owner](outline_view.blood) keeps at most one tree per log. Its form carries the log revision, node key, intended action and token. A connected form must also target that same component. Reloading or reconnecting to the index restores the open details. An edit to the underlying log invalidates the index. A stale native submission receives HTTP 409 and leaves the log alone.

Ordinary forms and redirects work with JavaScript off. With LiveSocket, the log and index exchange their main views without reloading the document. Leaving a survey for the index uses a document link so its separate weather view can disconnect.

In JavaScript modes each [sealed form](../../../pkg/pulse/README.md#preserve-fields-inside-a-layout) contributes its inner fields to the surrounding card. A detail update sends its changed fields and leaves the species and hidden inputs in place. Script-free mode discards those offsets and keeps the same complete HTML.

For [measured update sizes and retained state](../../../bench/results/3a1abfa/), compare the two index renderers. To measure **Details** with three and forty sightings, run `node tests/pulse/phoenix-bench.mjs build/phxboard 20 --index` after installing the browser packages. The driver warms each page and verifies that each reply targets a single sighting. Use `--regroup` in place of `--index` to alternate between grouping by species and by star. The driver checks each group's presence and every sighting's component ID after each click. Use `--reorder` to reverse and restore only **Other sightings**. The driver checks their full order on each turn and verifies every retained ID. Verification runs outside the click-to-update measurement.

Before the group ordering controls, a local Blood 0.0.25 and Chromium 156 trial used ten warmups and ten measured actions per page. The following sizes are bytes in the WebSocket reply text for forty sightings. The two regroup columns alternate on successive clicks. The benchmark checks all sighting IDs outside the timing interval.

| Layout | Join | One detail, mean | Group by species | Group by star |
|---|---:|---:|---:|---:|
| Adjacent components | 16,829 | 252 | 46,272 | 3,098 |
| Nested components with complete new groups | 17,213 | 252 | 48,447 | 4,015 |
| Nested components sharing new group markup | 17,213 | 252 | 15,999 | 3,199 |

The first nested version repeated the full form and button markup when forty species groups appeared together. [Sharing identical fragments](../../../pkg/pulse/phoenix/TREE.md#what-travels) lets each additional group send its own labels, form values and child references. A move still includes the current relationships. Use the adjacent layout when no descendant styling or parent lookup is needed and the added join bytes matter. Shared host load made timing comparisons inconclusive.

### Offer a reload after a release

Set `PHXBOARD_RELEASE=blue-2` before starting any JavaScript mode. Use 1–64 ASCII letters, digits, underscores or hyphens. The [asset loader](main.blood) still reads only `log.js` for the bootstrap module. It now serves it at `/assets/log-blue-2.js` and [marks that script](render.blood) with `phx-track-static`. The normal module URL stays `/log.js` if the variable is empty. The native mode ignores the variable.

On a root join, the [handler](channel.blood) compares the [browser's reported path](../../../pkg/pulse/phoenix/CONNECT.md) with the expected module path. A mismatch sends a `field:assets` event. The [application](log.js) reveals a **Reload field log** button above the log or summary. Save changes first. Opening the notice leaves the draft in place. Only activating the button reloads the document.

This example keeps sessions in memory. Restarting the server also clears its sessions. The Chromium test simulates an older document on the existing server by changing the previously loaded script's path before a reconnect. It verifies draft recovery, the manual reload and native submission with scripts disabled.

The [wire benchmark](../../../tests/pulse/phoenix-bench.mjs) measured the optional `blue-2` label on Blood 0.0.25 with a five-digit loopback port. The versioned script and hidden notice added 208 bytes to the initial HTML. LiveSocket's tracked URL added 64 bytes to each main join request. The current-version replies were unchanged for both three and forty sightings. The update check needs no extra request.

### Keep Back and Forward inside a bookmarked view

Opening a bookmarked anchor on a slow connection can save a scroll position before the first join. LiveView 1.2.0 [initializes only empty history](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L418-L425). An entry with just a scroll position then [rejoins on Back](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts#L1339-L1388). At the initial page-loading stop, the app fills in the missing root, patch type and current position for that one case. It preserves the scroll offset and URL. The position comes from the pinned client's internal `currentHistoryPosition`. Check the [delayed join test](../../../tests/pulse/phoenix-location.mjs) when upgrading.

### Keep keyboard focus after removal

Remove a row or unstar a sighting on the **Starred** page. The [server](model.blood) sends the row key in a [pair of hook events](../../../pkg/pulse/phoenix/PUSH.md#notify-hooks-before-and-after-a-patch). Before the patch, the [status hook](log.js) remembers the next star button or the previous one for the last row. After the patch, it focuses that button if the removed form lost focus. The species input is the fallback. A newer focus choice takes precedence. With scripts disabled, the browser performs its usual full form navigation.

In three fresh Chromium sessions per build, removing **Black oystercatcher** over WebSocket changed the uncompressed JSON reply from 192 to 252 bytes on Blood 0.0.25. Those 60 bytes cover just the two event tuples. The example's uncompressed `log.js` grew from 3,663 to 4,765 bytes. Unrelated actions send neither tuple.

### Installing the binary separately

By default the application loads assets from `examples/pulse/phoenix` relative to its working directory. Set `PHXBOARD_ASSETS` to a deployed copy for other working directories. The server reads these files at startup. It never serves arbitrary files from this directory.

- Native mode requires `log.css` and the trusted `observer.html` layout.
- The JavaScript modes also require `log.js`, `node_modules/phoenix/priv/static/phoenix.mjs` and `node_modules/phoenix_live_view/priv/static/phoenix_live_view.esm.js` under that directory. Copy these files from the pinned installation without changing their paths.
- Only `--external-upload` also reads `external.js`.

```sh
PHXBOARD_ASSETS=/opt/field-log/assets /opt/field-log/bin/phxboard
```

## Follow a request

- [HTTP](http.blood) opens a bounded, in-memory log on `GET /`, sets an HTTP-only cookie and redirects to `/log/<root>`. Each new log gets a new root, join ticket and form token. Reloading the redirected URL recovers the saved data in this browser. Another browser cannot use that URL without the visitor cookie.
- The [renderer](render.blood) turns a typed state into an introductory region, an entry form, navigation, one region per visible sighting and a file control. The same controls submit ordinary form data or use the client's `phx-click`, `phx-change` and `phx-submit` bindings. The change handler waits 180 milliseconds after typing. The **Record** button submits immediately.
- The [socket handler](channel.blood) checks the origin, cookie, ticket, form token and allowed path before acknowledging a join. The accepted join carries the latest count in a [hook event](../../../pkg/pulse/phoenix/PUSH.md#initialize-hooks-in-the-join). A targeted click carries the client component ID. The adapter resolves it to an active region key. A targeted form also has to name that same key in its own fields.
- The [state transition](model.blood) checks the intent, renders the proposed state and runs the chosen reply encoder before committing. Connected edits produce a channel reply. A native submission prepares the projection for the next full page. A rejected projection leaves the previous log, next-entry sequence and search revision available for retry. Starring one sighting in the full list changes only that component. [StreamPage](../../../pkg/pulse/README.md#updating-a-single-stream-region) lets the handler replace just that typed value and region. Validation and file progress update only the page model and the corresponding control. Changing a filter renders the next page while borrowing all saved rows in place. Editing a row and its visibility together, or changing the stored order, uses a complete transition. Moving an item changes keyed positions. Removing or filtering an item retires its component ID. Returning to the full list gives remounted rows fresh IDs.
- Each next-entry number can commit a single record. Recording from **Starred** returns to the full list via a server-initiated history patch. Following a filter link, pressing Back or moving Forward sends a client-initiated patch. The hook handles one-shot announcements and focus. Rejoining after a disconnect sends the latest complete render.

Logs live in one process, expire after 20 idle minutes and have room for 40 sightings. The server has 128 slots and allows one active connection per log. Use **New log** for another independent page. The example uses plain HTTP and local origins only. There is no durable store, distributed ownership or Elixir session compatibility.

The row controls take their accessible names from shared action labels and the visible species heading. Repeating a long, escaped species in each label could exceed the 192 KiB frame budget before reaching forty sightings. Referencing the heading once per control keeps the complete name available to assistive technology and preserves the frame limit.

### Preview a link without changing the visible filter

A browser or link previewer can fetch **Starred** while someone is reading **All sightings**. The [HTTP handler](http.blood) checks how many peers are attached to the log under the same [owner lease](../../../pkg/pulse/registry.blood) used for rendering. A disconnected visit can update the saved filter directly. With an active peer, the [preview](render.blood) borrows the current sightings and renders the requested URL independently. A request for the currently visible page can reuse the existing frame.

The [join handler](channel.blood) applies the requested filter on a fresh authorized mount. A reconnect following an interrupted navigation still restores the committed filter. If an HTTP visit changes the review banner, the owner keeps at most one pending notice for the matching filter. An ordinary preview keeps the connected component IDs, item revision, drafts and nested survey intact.

Previously a GET silently advanced the connected projection. The next click could change the URL while leaving the old rows visible. [Two browser cases](../../../tests/pulse/phoenix.test.mjs) fetch each filter before following it and check both the visible rows and the retained heading element over WebSocket and long polling.

Run `blood bench examples/pulse/phoenix -k preview_ --samples 7 --min-ms 25 --json` to render the same forty-sighting document in three ways. The [fixture](preview_bench.blood) checks byte equality and an unchanged owner revision. Blood 0.0.25 reported the following per-iteration costs. These exclude the registry, response headers and network.

| Source of the document | Allocations | Allocated bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| Current complete frame | 12 | 92,038 | 0 |
| Starred page with independent preview | 136 | 186,846 | 2 |
| Starred page with throwaway session and projection | 238 | 253,414 | 2 |

The independent preview still renders the hidden rows. It skips building a connected component and field index that this request would immediately discard. The current-frame case previously allocated 244,621 bytes with a separate root and intermediate layout. [Writing the fragment into the containing layout](render.blood) and reserving space for the wrappers saved 152,583 bytes for this document.

A second pair uses the same forty rows, a 36-character root ID, a 64-character ticket and a single outer `main` element. Both outputs are checked against the same escaped HTML. Reserving the enclosing buffer in both cases isolates the cost of also sealing a separate root.

| Outer layout | Allocations | Heap bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| Separate sealed root | 5 | 96,395 | 0 |
| Borrowed fragment | 4 | 48,304 | 0 |

### Validate nested component IDs

The [nested document benchmark](identity_bench.blood) renders a complete child into one parent slot, including the child's shell, body and current region keys. It reuses the mounted sessions and projections. The related case adds forty parent regions under `sample-bird` and uses `sample` for the child with forty `bird-*` keys. Their prefixes overlap but their actual IDs are distinct.

Run `blood bench examples/pulse/phoenix -k preview_ --samples 7 --min-ms 25 --json`. On Blood 0.0.25, retaining the keys and [checking the generated wrappers](../../../pkg/pulse/phoenix/CHILDREN.md) had these per-render costs.

| Current child | Allocations | Heap bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| Three rows, before | 14 | 22,197 | 0 |
| Three rows, checked | 10 | 22,229 | 0 |
| Forty rows, before | 14 | 147,136 | 0 |
| Forty rows, checked | 10 | 148,512 | 0 |
| Forty rows and related parent, before | 14 | 149,578 | 0 |
| Forty rows and related parent, checked | 15 | 152,850 | 0 |

The forty-row child with a distinct prefix cost 1,376 more bytes. With a related parent and many matching prefixes the increase was 3,272 bytes. The check retains only the extra keys while preparing the response. Short keys can fit inside Blood strings. Longer keys can require an allocation per key. Disjoint root names skip wrapper comparisons. A large group of related names builds a temporary lookup after eight matching prefixes.

The [renderer](../../../pkg/pulse/phoenix/projection.blood) and [stream renderer](../../../pkg/pulse/phoenix/stream_wire.blood) also reuse one string while writing generated IDs. Each tag receives the whole current ID through Blood's HTML attribute API. This avoids allocating a temporary string per row when an ID exceeds inline storage. The stream case renders forty initial rows under a long container ID. The fragment case uses the production-length root described above.

| Generated IDs | Allocations | Heap bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| Forty components, before | 48 | 51,120 | 0 |
| Forty components, reused | 4 | 48,304 | 0 |
| Forty stream rows, before | 60 | 11,544 | 0 |
| Forty stream rows, reused | 21 | 9,048 | 0 |

### Keep one writer for each log

A separate script-free tab with the same visitor cookie can preview a log while a live page owns it. An ordinary form edit, survey change, summary edit or import that would silently bypass the connected projection now receives HTTP 409. Close the connected page, reload and try again, allowing an abandoned long poll to expire if necessary. Other logs under the same cookie remain editable. For concurrent work use the separate [observer](observer.blood) or [team survey](#share-a-team-count), which deliver updates to the connected views.

The [form handoff](notes.blood) for **Save and print** is explicit. A live submission can authorize one matching HTTP submission even if the previous connection is still registered. The station keeps at most one revision and the two validated fields, each at most 192 bytes. A successful save or a new child join clears the pending submission. A stale revision, a different field value or a second action in the same request cannot use it.

Previously a second tab could submit **Star** before the first tab. Its server-side edit advanced the projection without updating the active button. The connected page then received an empty diff for its own **Star** click. [Browser tests](../../../tests/pulse/phoenix-posts.mjs) cover both transports, including a separate script-free log in the same browser.

### Open a bookmarked sighting

Try adding `?source=field%23book#name-bird-2` to a log URL. The browser keeps both the query and the anchor. The [LiveView route](model.blood) uses the same exact pathname as HTTP for **All sightings**, **Starred** and **Summary**. It ignores query values and anchors when selecting the page. Another log’s pathname still requires its own credentials.

Previously the HTTP page loaded but [the stock client](../../../pkg/pulse/phoenix/NAVIGATION.md#match-the-pathname-of-a-bookmark) presented a longer URL that the join handler rejected. A query, a fragment and a decorated summary URL each reproduced the failed join on both transports. The [bookmark tests](../../../tests/pulse/phoenix-location.mjs) check the URL, Back, reload, a live edit and the summary, including the script-free path.

The [location benchmark](location_bench.blood) splits the already validated local URL without allocating or copying. Blood 0.0.25 recorded 5 allocations and 312 bytes for the full join decoder and split using an already parsed channel message. Run `blood bench examples/pulse/phoenix -k location_ --samples 7 --min-ms 25 --json` to repeat the comparison. It excludes network, browser and application rendering work.

### Close a log

In **Summary**, choose **Close this log**. The script-free confirmation page lets you keep the log or permanently discard it. A same-visitor tab can also open that page and close a connected visit. Other logs in the browser and counts already published to a shared team survey stay available.

The [handler](close.blood) checks the form token and confirmation inside [the owner's retirement callback](../../../pkg/pulse/README.md#revoke-an-active-session). It receives the removed log with its outstanding count, search and timer handles. It cancels those tasks, drops temporary import data and sends a private redirect to the last connected channel generation. The connected tab loads an ordinary confirmation page. Reloading the old log returns HTTP 410.

A notification can arrive too late or encounter a full publisher queue. A disconnected tab might still display its last page. Its next live event or rejoin leads to the expired page. Authorization ends when the server removes the owner, independently of whether the browser receives a notification. A worker already running can finish its local calculation. Its result cannot restore the discarded log.

The [browser cases](../../../tests/pulse/phoenix-closed.mjs) cover cancellation, missing or mixed confirmation, closing an active tab over both transports and preserving a second log under the same cookie.

The [retirement benchmark](retire_bench.blood) opens a one-peer owner, connects one client and removes its state each iteration. The authorized path also checks the current state and peer count outside the directory lock, then reacquires that lock before returning the removed state. The trusted close only needs the token. These figures exclude HTTP, token parsing and application cleanup. Repeat with `blood bench examples/pulse/phoenix -k retire_ --samples 7 --min-ms 25 --json` on Blood 0.0.25.

| One visit | Allocations | Heap bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| Trusted close | 1 | 64 | 0 |
| Authorized retirement | 1 | 64 | 0 |

Field log keeps up to 128 private owners. It checks a 20-minute idle deadline on every visit. When a new log opens, [admission](http.blood) [collects idle owners](../../../pkg/pulse/README.md#collect-an-idle-session-for-cleanup), including those already expired by a late message. It cancels their work and sends a best-effort private redirect to the expired page. No background sweeper runs. Idle data can remain in memory until the next admission or process exit, within the same 128 slots.

Two additional `retire_idle_` cases open and attach 32 owners and then time out the entire group. The discard case only counts removals. Collection additionally returns owned state and peer IDs to the caller for cleanup.

| One group of 32 idle owners | Allocations | Heap bytes | Buffer copies |
| --- | ---: | ---: | ---: |
| Discard | 33 | 2,088 | 0 |
| Collect | 68 | 5,984 | 32 |

### Recover an expired log

A disconnected page can outlive its owner. When the channel can connect but the log is gone, the [handler](channel.blood) [declines the mount](../../../pkg/pulse/phoenix/NAVIGATION.md#stop-a-mount) with a short announcement and a redirect to `/expired`. The browser requests that page once. It returns HTTP 410 and a **Start a new log** link. Direct visits to unavailable logs return the same script-free page. Neither response contains data from the missing log.

### Long-poll reloads

The [Phoenix long-poll client](https://github.com/phoenixframework/phoenix/blob/v1.8.19/assets/js/phoenix/longpoll.js) aborts outstanding requests when the browser closes. On reload, the server can still be waiting for the old peer's idle deadline. The application opts into [single-peer resumption](../../../pkg/pulse/README.md#rejoining-before-a-transport-timeout) in long-poll mode. The new join needs the normal visitor cookie, join ticket, valid path and form token. While another peer is registered, the new join must also present the same random tab identifier. The application places this hint in `sessionStorage` and the root join payload. It never appears in a URL.

Storage is optional. When unavailable, a reload may have to wait for the previous poll to expire. A browser can copy tab storage when duplicating a tab, so the hint cannot establish identity by itself. A successfully resumed log accepts events from the new connection alone. The old transport still occupies a socket slot until it expires.

## Open a separate summary view

Follow **Starred**, then **Summary**. The [summary](summary.blood) shows totals for all records and any recorded conditions. Choose **Back to sightings** to return to the saved filter. Choose **Print view** for a script-free list of all sightings and their stars. An ordinary POST form serves both destinations when JavaScript is unavailable.

When connected, [LiveSocket navigation](../../../pkg/pulse/phoenix/NAVIGATION.md) replaces the main view on the existing connection. Each visit creates a fresh summary of the recorded data. Only its own events are available while it occupies the channel. The original list and conditions remain on the server. The browser can go Back or Forward without requesting a document. Returning reconnects an ordinary child. A sticky panel stays open on both pages.

An interrupted write can leave the browser at a stale URL with an old form. The [join handler](channel.blood) checks the client's mount count to distinguish a new navigation from a reconnect, then supplies the committed URL on recovery. LiveSocket waits for form recovery before installing the new render. A separate `recover-draft` event validates current unsent text and acknowledges already-consumed sequence numbers without another write. File controls opt out of automatic recovery because the old upload authorization has expired. Choose the file again after reconnecting.

The [layout](render.blood) stores the shared *Field log* suffix and fallback in `views.TitleFormat`. Only the heading travels in joins and patches. The title on the first response matches the result of navigating with LiveSocket. The **Starred** and **Summary** links use [local link attributes](../../../pkg/pulse/phoenix/NAVIGATION.md#link-and-title-helpers) for in-place filtering and a separate view respectively. Each also works as an ordinary HTTP link.

### Finish a review

The [review handler](finish.blood) checks the form token, resolves one of the two local destinations and records the summary under the private log. **Back to sightings** sends a [one-time flash receipt](../../../pkg/pulse/phoenix/FLASH.md) with the live redirect. **Print view** sends a document redirect and uses the stock browser’s short-lived cookie. A native form receives an HTTP 303 and the same cookie. The message stays on the server until the authorized destination collects it.

Choose **Dismiss** on the returned list to remove the notice. In a connected session you can also press Escape while the button has focus. Both connected actions restore focus to **Summary**. Without JavaScript, **Dismiss** remains an ordinary link. A reload clears the notice. The print page omits scripts, form tokens and join tickets. Print styles omit the acknowledgement and navigation link.

The [keyboard benchmark](controls_bench.blood) compares reading a targeted Escape event against a cached declaration with checking fixed literals. Run `blood bench examples/pulse/phoenix -k child_control_ --samples 7 --min-ms 25 --json`. Both successful reads used zero heap allocations on Blood 0.0.25. The shared reader also checks the declaration. This comparison excludes building it, decoding the event and rendering.

### Navigate long reviews

The [section picker's](sections.blood) open and close signals are [local custom events](../../../pkg/pulse/phoenix/ACTIONS.md#dispatch-to-a-local-handler). Their target is the dialog. They do not bubble to page-wide handlers, including when the trigger lives in the toolbar portal.

Connected summaries with more than eight sightings include **Jump to section**. It opens a [section picker](sections.blood) using a native dialog, the stock LiveView focus hook and an [application hook](log.js). Tab and Shift+Tab wrap through the destinations. Escape or **Cancel** returns to the opener. Choosing a section moves focus to its heading without a round trip. A disconnect closes the dialog. The entry animation respects reduced-motion settings. The ordinary page keeps the **Species counts** link and has no section-picker markup.

The connected review [places two shortcuts](../../../pkg/pulse/phoenix/PORTALS.md) in the [layout](render.blood) above the main view. **Jump to section** is a local action. **Show first sighting** still sends a targeted event to the same review component that owns the list. Returning to the main log removes the shortcuts. Reopening Summary creates one new toolbar.

With Blood 0.0.25 development builds and the released LiveView 1.2 client, adding the empty destination and survey search link cost 95 bytes in the first document. The 40-sighting join grew from 15,815 to 15,923 bytes. At three sightings there is no portal and the join shrank from 5,414 to 5,410 bytes. Both builds averaged 1,515 bytes per saved-star message at each size. Run `node tests/pulse/phoenix-bench.mjs build/phxboard 20 --summary` to repeat the ten warmups and twenty measured actions with Chromium. These are wire sizes excluding transport framing. Concurrent workloads made timing comparisons unreliable.

### Review individual sightings

The summary lists every species, including those outside the current filter. Choose **Star** or **Unstar** to update the saved log. Without scripts each button submits the same ordinary POST form, then returns to the summary. A connected [star event](review_mark.blood) changes the report total and the one affected row in a single [LiveView diff](../../../pkg/pulse/phoenix/STREAMS.md#combine-a-frame-change-and-a-stream-edit). It preserves the row's position and current review mark. Sending the same desired star twice has no extra effect on the log.

When connected, choose **Reviewed**, **Move to top** or **Hide** on a sighting. **Keep two** moves the selected sighting to the front and retains the first two rows. **Show first sighting** brings the log's first sighting to the top. It restores a hidden row or preserves a visible row's review mark. **Restore all** rebuilds the list in its original order. While that reply is pending, [LiveSocket's loading controls](../../../pkg/pulse/phoenix/ACTIONS.md#signal-pending-work) mark the heading as busy and disable the restore button. These choices are temporary. Returning to the summary, reconnecting or reloading restores the saved sightings.

The [review handler](review.blood) uses a [one-shot stream](../../../pkg/pulse/phoenix/STREAMS.md). It checks the component target and looks up the supplied key in the authorized log. **Hide** sends the full [row ID](../../../pkg/pulse/phoenix/STREAMS.md#delete-a-row-by-its-browser-id). The handler strips the queue prefix before checking that the sighting belongs to this log. Each edit sends only affected rows. A move keeps the current DOM node. The server retains the original sightings, summary counts and a single empty list placeholder. Review marks and ordering affect only this client. Saved stars persist in the log across review resets and reconnects.

After mounting the [summary projection](summary.blood), the [review actions](review.blood) look up the numeric ID for the list. Reviewed, Move to top and Keep two use this ID in `phx-target`. Hide focuses the reset button and sends a [direct component push](../../../pkg/pulse/phoenix/ACTIONS.md#target-a-component-directly). A reconnect rebuilds these bindings from its own projection. The ordinary star form works with JavaScript disabled. The [browser and allocation comparison](../../../bench/replay/TARGETS.md) found 184 fewer bytes per rendered row and per saved-star reply on average.

The [ShowFirst hook](log.js) waits for pending review edits before reading checked rows. It sends their IDs as a [JSON array](../../../pkg/pulse/phoenix/README.md#incoming-requests) to the review component. The [handler](review.blood) checks every ID against the current log, rejects duplicates and moves the first saved sighting. Only the displayed list changes. The log and saved stars stay intact.

## Count species

On **Summary**, follow **Species counts** and choose **Count species**. Entries with the same lowercased name share a row. The first spelling in the saved log is shown. Hiding a row in the temporary review list leaves the count alone. The count is a snapshot for this visit. A fresh summary starts with no result. A disconnected client can restore its last completed count and any visible range if the log still has the same entries.

A connected [request](count_events.blood) checks the component target, form token and attempt number before submitting the saved names to a bounded queue. A [scoped worker](main.blood) builds the [count result](count.blood) outside the log’s owner. A private completion event wakes the same membership and updates the count panel and any paged rows. Star edits during the count remain valid. A new or removed sighting invalidates the previous snapshot when it is collected. The form never receives the server's job ticket.

The queue accepts up to 32 tasks, including unread results. Results expire after 30 seconds. A full queue shows a retry message. Leaving cancels pending work. The example has at most forty sightings, so these buttons may appear only briefly.

- **Check result** collects a completed count if the publisher declined the wake-up.
- **Restart count** requests a new snapshot in the same queue slot. After a successful restart, a late result from the earlier attempt cannot change the page. If the queue closes to new work, the earlier result remains available.
- **Cancel count** drops the pending task.

Count again to refresh the result. The [asynchronous state](count_state.blood) displays the last completed count while the form is busy. Paging during refresh keeps the task alive. If admission fails, cancellation wins or a result expires, a status message explains why the previous count is still visible. A changed set of sightings invalidates the old result. Starting a fresh count after an edit drops the old result immediately.

The [queue-backed assign](../../../pkg/pulse/ASYNC.md) holds the private ticket in the summary’s loading state. A first attempt can schedule directly and retire its ticket if rendering fails. Restarts and cancellations prepare the reply before discarding the old job. Collection also prepares the private push or manual response first. A failed render leaves a ready job available until its existing deadline. **Check result** can retry without starting another worker. If delivery to the browser fails after commit, rejoining renders the committed count. [Native tests](async_tests.blood) exercise a mismatched projection, a refused restart, late replies, concurrent paging, cancellation and expiry.

With scripting disabled, the same button submits a normal POST and the response contains the counts. No worker is started in the default script-free server mode.

### Page through the species

Record or import at least four names beyond the original three, then count species. Up to six distinct species appear in a table. Larger counts show six names and a range announcement. **Previous species** and **Next species** work with or without JavaScript. Each native POST checks the current log revision before rebuilding the counts. If another request changed the log, count again.

With LiveSocket enabled, scroll to the bottom of the list to append the next six names. Keep scrolling to see older results leave the top. Scroll back up to recover them. The stock viewport hook keeps an anchor while the [page handler](count_pages.blood) checks the edge against the current attempt and changes the [window](../../../pkg/pulse/phoenix/STREAMS.md#page-a-large-snapshot). The browser keeps up to twelve rows. The server keeps the count snapshot and its position. Reconnecting restores those rows and resets temporary review edits. Counting again starts a new range. This example retains up to forty grouped results in memory and does not fetch records from storage as it scrolls.

## Preview a PNG before checking its dimensions

Open `/photos` for a separate log with a PNG picker in place of the text importer. Choose one or more small PNGs, up to three files and 8 KiB total. On a connected page the server first checks the file metadata. [LiveSocket previews](../../../pkg/pulse/phoenix/FILE_INPUT.md#preview-a-selected-image) then use the local file before any file bytes are sent. Cancel the first file and the next thumbnail keeps its image and cancel button. The example permits `blob:` for images in its Content Security Policy.

**Check** starts the transfer, including in the automatic and external demo modes. The [server](photos.blood) declines conflicting declared file types before showing previews. It reports each width and height from the PNG header and discards the bytes. An invalid header rejects the entire group. The server checks the signature and header dimensions only. A successful report says nothing about the rest of the image. Sightings remain unchanged.

Try adding a text file after selecting a valid PNG. The [selection diagnostics](../../../pkg/pulse/phoenix/FILE_SET.md#explain-an-invalid-addition) identify that file, while the original preview and selection remain available. An excessive count or aggregate size applies to the group. Rejected additions send no file bytes on the connected path.

With JavaScript disabled, **Check** submits the files through the ordinary multipart route. You get the same dimensions without a preview. The default log at `/` continues to read text files.

### Check each PNG as it arrives

Open `/photos/quick` to opt into immediate checks. With a connected client, choosing a file begins the transfer. A [completed entry](../../../pkg/pulse/phoenix/FILE_SET.md#process-files-as-they-finish) gets its own result, even while a different file is still uploading. The preview and server reservation for that entry then disappear. An unreadable header produces an individual result. The manual `/photos` form still waits for **Check** and validates the entire batch together.

The [quick checker](quick_photos.blood) reads [one verified progress event](../../../pkg/pulse/phoenix/FILE_SET.md#handle-one-progress-event) per message. A late report from an entry already retired cannot interrupt another upload. It keeps the three most recent labels, including the selected filenames, in the private log. It keeps no completed image bytes. Metadata limits still apply to the entire addition. With scripts disabled, **Check** sends the ordinary multipart form. The server checks its files in request order and shows the same kind of results. The browser and native tests cover releasing one completed entry while another remains active, later selections, escaping and reload.

## Import a list

Open **Example file** for a sample. This is a native disclosure. With LiveSocket connected, press Escape or activate **Close example** to close it and return focus locally. The [Blood command builder](../../../pkg/pulse/phoenix/ACTIONS.md#reuse-one-disclosure-in-different-rows) stores the dismissal on the nearest guide. Both controls share it, so another guide can reuse the same commands without redirecting focus to the wrong summary. The guide has its own reusable region so transfer progress sends only upload changes.

Choose up to three plain text files with one species per line, at most 8 KiB in total. When connected, later selections add to the current list. Each entry shows its name, byte count and **Cancel upload** button. **Import** validates every file and adds the entire selection at the top in selection order. An invalid row in any file leaves the saved sightings intact. The same 40-entry limit applies to typing and imports.

With LiveSocket connected, drop files onto the instructions or use the labelled picker. The same file control handles both actions. Its [drop target](../../../pkg/pulse/phoenix/FILE_SET.md#offer-a-file-drop-area) highlights during a drag. A script-free page keeps the ordinary picker and hides the drop instructions.

If the log has 39 entries, select a list and then add another before pressing **Import**. The [selection validator](../../../pkg/pulse/phoenix/FILE_SET.md#validate-each-new-file) declines the extra file because every valid list adds at least one sighting. The first file stays available. When both files arrive in a single selection, neither is reserved. The ordinary multipart route applies the same check after receiving the form. Both paths still count the actual lines before saving.

During a transfer the [form](imports.blood) binds its file list using [keyed rows](../../../pkg/pulse/KEYED.md). Each row uses the selection reference, so cancelling the first file can move the remaining controls by index. Progress sends the updated byte counts for each changed file. The picker also receives fresh active and completed references when needed. Finishing the final transfer and clearing the form releases the extra field layout.

The [native route](imports.blood) accepts ordinary multipart form data. A [connected selection](file_events.blood) reserves space using [FileSet](../../../pkg/pulse/phoenix/FILE_SET.md), bound to the upload component of this private log. Preflight issues a distinct one-use ticket for each file. The browser sends 1 KiB chunks over independent numbered upload channels on the same connection. The socket URL identifies the log with its public root. The owner checks the cookie, origin and active parent membership before accepting that channel. Transfer state expires after 30 seconds of inactivity and incomplete uploads are discarded on disconnect.

Both paths check the form token and next-entry number, then validate UTF-8 and every species before a single transition. Empty lines are skipped. The order in which files finish does not change their import order. Both file names and declared media types come from the browser. The application never uses a file name as a path or retains the submitted file.

### Read files incrementally

With `--auto-upload`, each confirmed binary chunk feeds an [application-owned reader](list_writer.blood) through the [live writer API](../../../pkg/pulse/README.md#write-chunks-as-they-arrive). It keeps a pending line of at most 240 bytes and up to 40 parsed names per file. A multibyte character may cross chunks. The reader validates complete lines, skips blank ones and retains an error for the final submit if a file is invalid. Only a valid, complete group fits into one log update. Cancellation removes the matching reader. Disconnect or expiry drops the affected state.

The WebSocket and long-poll modes that start uploads on submit keep using the buffered interface. Ordinary multipart submissions still validate the complete body in the HTTP handler. The 8 KiB selection limit applies in every mode.

### Upload through a separate HTTP request

Start `build/phxboard --external-upload` with the same pinned browser packages. Select plain text files and watch the progress controls, then choose **Import**. The ordinary multipart form still works with scripting disabled.

LiveSocket receives a [named application uploader](../../../pkg/pulse/phoenix/EXTERNAL.md) and a separate one-use permit for each file. The [application module](external.js) sends one same-origin PUT per selection entry, with the permit and form token in request headers. No file-channel frames carry the bytes. The [staging handler](external.blood) checks the authenticated log, selected file, permit, content type and actual byte count. It parses the request and retains only names or a validation issue. The browser acknowledges completion after a successful HTTP response. **Import** commits the group in selection order.

Only one handler can edit a given log at once. In a repeated Chromium run, concurrent requests for two files in one selection collided twice in 28 attempts. The second PUT returned 503 and the browser cleared the group. The example now stages the files in a selection in order, then sends progress on the LiveView channel. A slow file delays later files in that selection. Other logs retain independent HTTP handlers. A busy response with `Retry-After: 1` triggers one retry after a second. The application never retries a request whose outcome is unknown.

A failed or cancelled request cannot replace a previously staged file. Leaving the parent view drops its reservations. The [Chromium tests](../../../tests/pulse/phoenix.test.mjs) include cancellation during a held PUT, mismatched length, invalid tokens, repeated completion, group validation and script-free fallback.

This mode demonstrates the external uploader protocol locally. The HTTP server receives each complete body in memory under the existing 8 KiB file limit. A remote object store would require its own permissions, integrity checks, cleanup and authenticated completion path. No provider account or live external service is used here.

## Record conditions independently

Visit [the survey](http://127.0.0.1:4200/survey) or follow the survey link at the bottom of a log. The survey starts a new log with a [nested field conditions form](weather.blood). Pick **Clear**, **Cloudy** or **Rain**. The form posts normally without JavaScript. When connected, the [child channel](../../../pkg/pulse/phoenix/CHILDREN.md) uses its own ticket, form revision and render. Filtering the list preserves the form. A disconnect rejoins each view with its latest committed state. The owner renders the latest form into a full page response. The connected parent sends only the [mount point](../../../pkg/pulse/phoenix/child_seed.blood) and the weather channel sends the two forms.

For a panel that stays open on **Summary**, visit [the sticky survey](http://127.0.0.1:4200/survey/sticky) or follow **Keep field conditions open in Summary**. Record conditions on either page. The stock client keeps the same form and channel through Back and Forward. A reload or reconnect retrieves the current recording. With scripting disabled the browser submits a regular form and returns to the page that contained it.

The [channel handler](channel.blood) checks the owner before giving the sticky panel its own membership. The independent join can precede the main join after a disconnect. Its `field:station` event identifies the child that just joined. The station hook checks the nearest LiveView ID before updating its connection indicator. Edits and delivered messages still require the main membership. See [the child lifecycle](../../../pkg/pulse/phoenix/CHILDREN.md#keep-a-panel-across-live-navigation).

### Handle a simultaneous report

If an observer updates conditions while the form is submitting, the survey keeps the newer report. A late choice can still release the controls. The [handler](weather.blood) checks the current membership, token, choice and form revision. It returns the [current component](../../../pkg/pulse/phoenix/README.md#recover-a-stale-control) without saving the old revision again. A choice that disagreed with the current report also sends a one-time warning to the [station hook](log.js). Check the latest conditions and submit again if needed. The other form drafts stay in place. A stale script-free submission still receives HTTP 409.

The [browser case](../../../tests/pulse/phoenix.test.mjs) holds the serialized form while a second tab publishes a report. On both WebSocket and long polling the earlier implementation returned an error reply. The stock client kept the original form disabled. The test now waits for the warning, submits a fresh selection and confirms that the observer's report and the new choice each advanced the revision exactly once.

The [direct component reply](../../../pkg/pulse/phoenix/refresh.blood) serializes the saved conditions and warning without copying the markup into an editable JSON object. On Blood 0.0.25 it used 3 allocations and 1,184 bytes per iteration. The editable form used 12 allocations and 3,432 bytes. Serializing a full weather join with the same warning used 3 allocations and 2,576 bytes. The targeted response keeps the rest of the survey, its draft controls and active channel in place.

The same writer can accompany an edit with a before-patch hook event and a callback result. That [fixture](observer_bench.blood) used 15 allocations and about 5,021 bytes with the direct writer versus 26 allocations and about 7,564 bytes with the editable reply. Run `blood bench examples/pulse/phoenix -k observer_ --samples 7 --min-ms 25 --json` to repeat the server-side comparison. These counts exclude network and browser work. The application hook adds 386 uncompressed bytes to `log.js`.

### Edit survey details

In **Survey details**, type a site and the recorder’s name. Both are required to save the details. The [form](notes.blood) uses [views fields and change snapshots](../../../pkg/views/README.md#untouched-inputs-on-change). Live validation waits 180 milliseconds after typing. An untouched field stays quiet until you edit it or choose **Save details**. Without JavaScript the same button posts to the ordinary weather route and returns to the current page, including a sticky summary.

A regular survey child has two independently rendered regions. A draft refreshes only the details region. A saved report advances the weather revision. A saved site and recorder advance their own revision. Editing details cannot invalidate another tab’s unsubmitted report. An older recovery event after a lost acknowledgement cannot repeat the save. A [Blood client test](notes_tests.blood) checks the event sequence without a browser or network.

The [survey handler](weather.blood) uses the [nested reader](../../../pkg/pulse/phoenix/FORM_PATHS.md) to recognize `survey[site]` and `survey[recorder]`. A pushed command may supply the equivalent literal path. The event name chooses the action, and the handler checks the fields, token and revision before saving or discarding.

Choose **Discard changes** to recover the last saved site and recorder, or clear both fields before the first save. The [connected button](notes.blood) uses the browser's form reset. LiveSocket sends the named button and fresh unused-field markers through `check-notes`. The [script-free button](weather.blood) posts the same intent to the ordinary weather handler. Both paths check the token, action and current details revision. The server restores its saved pair of values, clears field errors, advances only the details revision and cancels any pending print handoff. The submitted values can already reflect a partially edited draft, so they cannot be used to reconstruct the saved details.

A delayed validation or recovery message with the previous revision cannot bring a discarded draft back. Replaying the HTTP request returns 409. [Native tests](notes_tests.blood) check stale, mixed and unauthorized requests. [Chromium checks](../../../tests/pulse/phoenix.test.mjs) use the same action with scripting disabled, WebSocket and long polling.

Choose **Save and print** for an ordinary print page with the saved survey details. The [Pulse handler](notes.blood) validates the fields and renders the same form with a [one-shot HTTP action](../../../pkg/pulse/phoenix/README.md#submit-an-existing-form-to-http). Invalid details stay in the editor. The [POST handler](weather.blood) verifies the token, revision, selected action and fields before saving. It then redirects to the print page. A second POST with the old revision returns 409. With JavaScript disabled, the submitter goes straight to the same handler. Returning to the survey or reloading the print page cannot submit another save.

### Find saved sightings

Open `/survey/guide` to attach a searchable list to the weather panel. Leave the name blank and choose **Search log** to search all saved sightings in the log’s current order. Select **Reverse order** or type a fragment of the species name. The results show up to eight matches and the total. A second search reflects later edits to the log. The current Starred filter never hides matching rows.

The ordinary form uses the same search and bounded result window without any scripts. With LiveSocket enabled the text input waits 180 ms after typing. On this route the child adds separate regions for the controls and results. It submits the search over its own channel. The main view's draft, focus and filter are independent of the result stream.

1. The [child handler](guide_events.blood) checks the membership, operation and form token before copying the search inputs. The [admission callback](../../../pkg/pulse/README.md#replace-work-in-a-full-queue) stages the loading controls and reply before a new search supersedes earlier work. A failed preview leaves the previous ticket deliverable. The [worker](survey_jobs.blood) serves counts and searches through the same 32-ticket mailbox. A full queue can refuse a new task. Replacing this child’s existing task reuses its slot. The native deployment starts no worker.
2. The worker receives at most forty saved sightings, a query and a private return address. It sends a short wake-up to the originating child when the result becomes available. **Check search** can collect a result if its wake-up was dropped. **Cancel search** retires the active attempt.
3. The owner verifies the search attempt and the saved row revision. Editing a draft or switching filters while a query runs keeps the result valid. A save, removal, star change or reorder invalidates the in-flight snapshot. The last completed search remains visible during a refresh or after a failure.
4. The [owner](guide_session.blood) stages an [asynchronous stream](../../../pkg/pulse/README.md#asynchronous-streams), renders the controls and computes [row changes](../../../pkg/pulse/phoenix/STREAMS.md#from-typed-rows). It publishes the new state only after encoding succeeds and the ticket can be consumed. A rejected render can be retried without repeating the search.
5. Leaving cancels an unfinished attempt. A reconnect joins the child with the last committed rows, even if the connection closed as the result was sent. The browser never sees worker tickets.

The [native tests](guide_tests.blood) exercise stale, busy, cancelled and expired jobs. With a one-slot mailbox, 22 consecutive submissions before worker pickup run the last search once. A second test starts a real worker, holds it at the first query and replaces that query ten times. Only the final attempt publishes a notification. The [browser suite](../../../tests/pulse/phoenix.test.mjs) covers ordinary forms, both transports, retained DOM nodes, reset on a reversed result window, reloads and an interrupted delivery.

## Share a team count

The optional team survey shares **one public swift count and note** across everyone who can reach this server. It uses an in-memory record and has no accounts or groups of users. Enable it for a local demonstration only. It starts empty after every restart. Private sightings, survey notes and unpublished drafts never enter that record.

```sh
PHXBOARD_TEAM=1 build/phxboard --javascript
```

Open `http://127.0.0.1:4200/survey/team` twice, starting at that URL in each tab to create two independent logs. The ordinary `/survey` still has no team controls. Try `--long-poll` or omit the flag for script-free forms.

1. In the first log, enter a count and a note. Leave them unpublished.
2. In the second log, publish a different count. Connected readers see the new number while their own form keeps its draft and revision. An ordinary HTML reader sees the new count on the next request.
3. Publish the first draft. The application shows the new count, keeps the proposed values and asks for a comparison. Choose **Use latest count** to discard the local draft or **Keep my draft** to base it on the reviewed revision. Keeping a draft makes no shared write. Choose **Publish count** again to commit it.
4. If someone else published during that comparison, review the newer count first. Script-free conflicts return HTTP 409. Invalid counts and oversized notes return 422 for correction.

The [application store](census.blood) compares and increments the revision under the same lock as the write. A database-backed application can use a conditional update with a revision in its predicate, then publish after the transaction commits. A failed notification never undoes an accepted record. Every form action reads the application record again, including recovery after a reconnect. Authorize both the read and the conditional write in the application when adopting this design.

The [child join](weather.blood) opts this survey into a private local inbox group. The [publisher handler](census_events.blood) posts an empty notification. Each receiver reads the record again, skips duplicate revisions and sends a diff for the public card only. The [form](census_form.blood) has an independent region, stable field names, change handling and explicit recovery. Reconnect restores the private editor and checks for publications missed while disconnected.

The authoritative record holds a single note of at most 192 bytes, a number from 0 through 9999 and a revision. Each bounded log owner keeps the last displayed record plus one proposed number of up to 16 bytes and a 384-byte draft note. Those caps allow invalid edits to survive a validation error. The listener's default private group limit is 64 connected team surveys. Choose **Use latest count** or reload if queue pressure or a busy owner prevented a notification.

## Report conditions from another tab

Ship [observer.html](observer.html) with the server's styles and other assets. The server reads and checks the [named template](../../../pkg/views/TEMPLATES.md) at startup. Changes to the layout take effect on the next start. The [observer handler](observer.blood) supplies the same title, a local stylesheet, checked attributes and a sealed form or confirmation. The confirmation contains no form token.

Open a connected survey, then choose **Open observer in a new tab**. This second page loads no scripts. Click **Rain** there and watch the survey's field conditions change without a refresh. Choose **Refresh conditions** before sending the next report. Both tabs must share the authorized visitor cookie.

The [HTTP handler](observer.blood) checks the form token, value and revision. It obtains a return address from the current child view and submits the report to a bounded [publisher](../../../pkg/channels/publisher/README.md) queue. A 202 response means the report was queued. On delivery the server verifies the connection again, checks for a newer revision, and pushes the updated child region through an ordinary [LiveSocket diff](../../../pkg/pulse/phoenix/PUSH.md).

Choose **In 5 seconds** or **In 1 minute** under **Delivery** before clicking a condition to [schedule a report](schedule.blood). Refresh the observer to see the pending condition. Choose **Cancel report** to stop it or schedule another condition to replace it. A more recent manual entry wins. The survey keeps its form and list active while waiting.

Each survey owns a [single pending task](../../../pkg/pulse/COMPONENTS.md#keep-delayed-work-with-its-component). The [delayed update](../../../pkg/pulse/phoenix/PUSH.md#delay-a-component-update) carries the child membership, component ID, weather revision and an application generation. Cancelling an old form cannot cancel its replacement. A disconnect invalidates the old private address. Timer admission has a separate budget of 128 timers and 64 KiB per listener. At capacity a replacement can fail with 503 while the previous report stays scheduled.

The observer can also send a [navigation request](survey_control.blood) to the main survey tab. Choose **Show starred sightings** and try Back and Forward on the survey. Refresh the observer and choose **Replace with all sightings** to correct the current history entry. **Open summary** joins another view in the same live session. **Open print view** loads a new HTTP document. The observer sends a fixed action name. The server chooses the destination.

The [channel handler](channel.blood) records a private return address for each view in `after_join`, once the hub has committed that membership. The child checks its own gate before retaining an address. A separate form carries its generation and the log revision. The server checks both on admission and again at delivery. Each successful navigation invalidates the form. A reconnect requires a new form even if the sightings are unchanged. The weather report still targets only the child view.

The queue holds up to 64 messages and 64 KiB, with at most eight taken at a time. A closed or full queue returns 503. A stale form or unavailable connected survey returns 409. A disconnect, newer change or busy owner can prevent an admitted report from reaching the view. Refresh conditions to verify recording. This is an in-memory example without durable delivery.

## Verify and measure

```sh
blood test pkg/pulse/phoenix examples/pulse/phoenix --engine native --all-errors
blood bench examples/pulse/phoenix --samples 7 --min-ms 25 --json
npm test --prefix examples/pulse/phoenix
node tests/pulse/phoenix-bench.mjs build/phxboard 100 > build/phxboard-browser.json
```

Browser tests and measurements need the opt-in npm install and Chromium. Set `CHROMIUM_PATH` if its executable is outside `/usr/bin/chromium`. Each run starts a server on a free port and checks graceful shutdown. The [browser suite](../../../tests/pulse/phoenix.test.mjs) compares served files with the published browser modules and exercises native fallback, keyed updates, hook events, navigation, reconnect, script-free imports, binary uploads, unsolicited child updates and long-poll reloads.

### Measure the shared census

Run `blood bench examples/pulse/phoenix -k census_ --samples 15 --min-ms 100 --json` to measure the [application's work](census_bench.blood) after a local publication reaches its readers. The trial updates the record once, reads it under a short lock for each recipient and encodes a private diff for the public card. A repeated notification checks the same revision without publishing or rendering again. Each recipient starts with its own mounted session, projection and draft.

| Operation | Allocations | Heap bytes | Counted buffer copies |
| --- | ---: | ---: | ---: |
| Publish and update one reader | 7 | 3,292 | 0 |
| Publish and update eight readers | 49 | 25,866 | 0 |
| Check eight readers at the current revision | 0 | 0 | 0 |

Blood 0.0.25 reported the totals per operation above. Each additional changed reader cost six allocations and approximately 3,225 heap bytes in these two samples. Checking a duplicate notification for eight readers required no heap allocations. Publisher admission, group lookup, channel delivery and browser work are outside this measurement. The host was busy with other builds, so use a quiet machine to compare latency.

### Count requests through mount

In the [browser benchmark](../../../tests/pulse/phoenix-bench.mjs), `mount` counts all LiveView requests and replies until the hooks have initialized. `join_bytes` includes only the initial render replies. The initial render grew slightly when the hooks began receiving data in their joins. Eliminating the extra request and reply per view reduced total traffic.

| Page with forty sightings | Requests before | Requests now | Join reply bytes before → now | Total request and reply bytes before → now |
| --- | ---: | ---: | ---: | ---: |
| Field log | 2 | 1 | 18,231 → 18,256 | 18,817 → 18,622 |
| Survey with search | 4 | 2 | 23,437 → 23,533 | 24,560 → 24,203 |

Measured with Chromium, WebSocket and Blood 0.0.25 in a reduced workspace. The baseline used the field log's `ready` and `listen` requests from `246a607`. The three-sighting runs saved the same 195 and 357 bytes respectively. The counts exclude HTTP, WebSocket framing and heartbeats. Add `--guide` after the sample count to run the survey.

For the server cost, run `blood bench examples/pulse/phoenix -k mount_ --samples 7 --min-ms 25 --json`. A forty-sighting plain join used 1 allocation and 15,181 cumulative heap bytes. Adding the count event used 3 and 15,534. This comparison covers join encoding only. It excludes the work saved by removing the second request. Shared CPU load made the timing difference inconclusive.

### Measure rendering work

The [native benchmark](bench.blood) times dispatch and JSON encoding. On Blood 0.0.25, encoding before committing retained the earlier allocation counts for this forty-sighting workload. A direct channel star change used 6 allocations and 3,632 heap bytes. Validation used 5 and 1,880. Changing a star in an inactive log used 5 and 3,368. All three recorded zero buffer copies. The native run used `--samples 7 --min-ms 25 --json` on a shared host.

Compare `mark_forty` and `validate_forty` with their `_rebuild` counterparts to see the cost of cloning the stream and the unaffected regions. Both use identical wire replies. The `mark_forty_payload` and `validate_forty_payload` benchmarks apply the same transition with the channel’s direct reply encoder. The example uses this path for ordinary connected events and keeps editable JSON when it needs a custom response. The `mark_forty_direct` case emits ordinary Blood patches without LiveView projection. The two 40-row join measurements encode the same frame. `join_forty` builds an editable JSON object and serializes it. `join_forty_direct` encodes directly from borrowed region bodies.

Run `blood bench examples/pulse/phoenix -k lookup --samples 15 --min-ms 90 --json` to isolate [component resolution](lookup_bench.blood). Single lookups rotate through all IDs. The retirement case submits 4,096 numbers at once after a reverse and removal of every fourth row. Reorder cases include cloning the original mapping and emitting the reply for a full reversal. Compare allocation counts alongside latency, since indexing changes the work at reorder time.

The [review benchmarks](review_bench.blood) start with the same full log. Compare marking one sighting, resetting all forty rows and joining the complete summary. Each case includes rendering the requested rows and serializing the reply. The reset restores all records and their original order. The `_payload` variants use the [direct stream encoder](../../../pkg/pulse/phoenix/stream_json.blood) selected by the connected summary.

The separate [saved star benchmark](review_mark_bench.blood) updates the log, report and a single streamed row on each iteration. It includes validation of the resulting star and final response encoding.

For the hidden list, the [detached benchmark](detached_bench.blood) compares advancing the inactive projection with constructing and discarding a full reply. Run `blood bench examples/pulse/phoenix -k detached_ --samples 15 --min-ms 100 --json`. On Blood 0.0.24 one star edit dropped from 21 allocations and 6,824 cumulative heap bytes to 5 and 3,368 bytes. Alternating between all forty sightings and the starred subset dropped from 770 and 353,658.5 bytes per iteration to 160 and 110,062.5 bytes. The saved-star benchmark, which also updates the visible report and row, dropped from 63 allocations and 19,935 bytes to 47 and 16,479 bytes. Concurrent work made the time comparisons inconclusive.

On Blood 0.0.25, `detached_filter_rebuild` still copied the underlying stream. Each filter change used 160 allocations, 110,062.5 cumulative heap bytes and eight counted buffer copies. Using [the same stored rows](../../../pkg/pulse/README.md#filter-or-reorder-an-unchanged-stream) in `detached_filter` reduced that to 154 allocations, 105,598.5 bytes and two counted copies in the same seven-sample run. Both cases still build the visible frame and the projection’s new component order.

The [combined reply benchmark](combo_bench.blood) changes one total and the matching review row in a forty-item summary. Both variants render both elements and encode the same diff. In `2231a6f`, before the row template change, the editable response on Blood 0.0.24 used 48 allocations and 13,454 cumulative heap bytes per iteration. Direct encoding used 11 allocations and 6,526 bytes. The [wire tests](../../../pkg/pulse/phoenix/combo_tests.blood) compare the encoded replies byte for byte. Run `blood bench examples/pulse/phoenix -k combined_ --samples 15 --min-ms 100 --json`. This excludes saving the log and transport. CPU contention makes the timing comparison inconclusive.

The summary reuses its numeric target and hide command across all rows in a projection. An earlier version used an element selector. With that selector and plain row bodies on Blood 0.0.24, `blood bench examples/pulse/phoenix -k review_ --samples 7 --min-ms 25 --json` recorded 42 allocations for an editable one-row update and 8 with direct encoding. A 40-row reset used 259 and 57 respectively. These counts cover rendering and encoding after mounting the summary. They exclude network and browser work.

The [review completion benchmark](finish_bench.blood) parses a submit, counts forty records, encodes the redirect and collects its notice on a predecoded join. It excludes randomness, authentication, page rendering and I/O.

The [upload benchmarks](upload_bench.blood) start with three predecoded files. They admit them together, encode one preflight reply and finish the three transfers in reverse order. The importer checks their contents and verifies the original order. Run `blood bench examples/pulse/phoenix -k upload_ --samples 15 --min-ms 100 --json`. The file-channel case consumed 49 allocations and 3,948 heap bytes per iteration on Blood 0.0.24. The first external case used 94 allocations and 9,694 bytes for its additional metadata and staged parser. Moving the final grant into the response and staging only the new file reduced that to 58 allocations and 6,278 bytes. The file-channel costs were unchanged. Both exclude transport, HTTP parsing, authentication, provider I/O and form rendering.

The [transfer benchmark](writer_bench.blood) counts newlines in 256 KiB, supplied as sixteen 16 KiB chunks. A warmed manager reuses admission capacity. The buffered case retains all 262,144 bytes until the callback. The writer counts each chunk directly and retains zero file bytes. On Blood 0.0.24, `blood bench examples/pulse/phoenix -k transfer_ --samples 7 --min-ms 25 --json` measured 5 allocations and 507,944 cumulative heap bytes for buffered growth versus zero allocations and zero heap bytes per iteration for the writer. Both check for 32,768 lines. The measurement excludes source creation, socket buffers, external I/O and parsing the Field log form. A real writer may allocate for its own work.

The [survey navigation benchmark](sticky_bench.blood) measures the server work of going to Summary and back with forty sightings. It encodes the two main joins and, for an ordinary panel, the child rejoin on return. The sticky panel stays editable on both pages. Run `blood bench examples/pulse/phoenix -k survey_ --samples 7 --min-ms 25 --json`. The setup, main authorization, transport and client work are outside the measurement. Before the species count panel was added, moving the complete fallback out of connected joins reduced heap use from 155,264 to 153,518 bytes for an ordinary child and from 157,576 to 153,188 bytes for a sticky panel on Blood 0.0.24. Allocation counts stayed at 92 and 94 respectively. Shared CPU load made latency comparisons inconclusive.

The [species window benchmark](window_bench.blood) moves a twelve-row range forward six positions in a forty-species snapshot. Run `blood bench examples/pulse/phoenix -k window_ --samples 15 --min-ms 100 --json`. In two Blood 0.0.24 runs the six incoming rows cost 13 allocations and 3,234 cumulative heap bytes. Reseeding all twelve rows cost 19 and 4,626. Both paths include rendering and direct stream encoding. Neither includes the form and range update, count preparation, client work or network traffic. Shared load reversed the relative timing across runs.

The [count benchmark](count_bench.blood) compares grouping a forty-name snapshot with a complete connected request, queue, ready handler and typed reply plus push. It runs the work on the benchmark thread. It excludes worker scheduling, publisher dispatch and transport. Run `blood bench examples/pulse/phoenix -k tally_ --samples 7 --min-ms 25 --json`.

On Blood 0.0.25, encoding a candidate count before committing the revision reduced the forty-sighting request and ready event from 133 allocations, 58,417 heap bytes and 54 buffer copies per iteration to 97, 44,896 and 29. Single-region replies swap just the updated state and body. A rejected reply restores the previous revision, including its field ranges. The summary job still prepares a separate candidate until the job queue confirms the result is still available. Grouping alone stayed at 8 allocations and 6,072 bytes. Both runs used `-k tally_ --samples 15 --min-ms 100 --json` on a shared host. The iteration counts differed, and service latency needs a separate measurement.

With six-row paging on Blood 0.0.24, retaining the previous successful count through refresh changed an entire round trip from 204 allocations and 58,372 heap bytes to 167 and 61,784. Keeping the list in place saves one structural render. Staging the next result alongside the previous snapshot increases cumulative heap use. Grouping alone remained at 8 allocations and 6,072 bytes. Both runs used `-k tally_ --samples 15 --min-ms 100 --json` on a shared machine. CPU scheduling made latency inconclusive.

Before large counts switched to paging, the Blood 0.0.24 forty-sighting count request and ready event initially used 127 allocations and 57,387 heap bytes per iteration. Writing the table into one HTML buffer and dispatching only the affected panel cut that to 71 allocations and 47,597 bytes. Table preparation alone changed from 50 allocations to 10. Updating only the totals panel and the affected row in a saved star edit reduced allocations from 90 to 81. These measurements exclude network I/O and browser work.

The [layout benchmark](template_bench.blood) uses four identical prepared values. Compare inline interpolation, a reusable named template, the same layout retaining live fields and parsing on each request with `blood bench examples/pulse/phoenix -k template_ --samples 15 --min-ms 100 --json`. Reading the source stays outside each case. On Blood 0.0.24 a reusable render fell from two allocations and 264 cumulative heap bytes to one allocation and 200 bytes. Preserving four dynamic ranges uses two allocations and 264 bytes. The new representation costs more if the application reparses on every request, rising from nine allocations and 1,184 bytes to ten and 1,248. Compile trusted templates once and reuse them. Shared CPU load makes the timing comparison inconclusive.

On Blood 0.0.24, inline interpolation used 2 allocations and 400 heap bytes per iteration. A cached template took 2 allocations and 264 bytes. Parsing on every request took 9 allocations and 1,184 bytes. The observer checks and caches its file at startup to keep that work out of the request. These counts include rendering from prepared bindings. They exclude preparing them and measuring the network.

The [change snapshot benchmark](notes_bench.blood) prepares two or 48 nested names and their form pairs. It reads the snapshot, checks the first and last fields and retrieves the last field’s values. Use `blood bench examples/pulse/phoenix -k note_fields_ --samples 7 --min-ms 25 --json`. URL decoding, rendering and network traffic stay outside the measurement.

On Blood 0.0.24, indexing the possible unused markers separately and collecting every value in a vector took 128 allocations and 27,008 heap bytes per 48-field change. Keeping single values inline, sizing the path map once and reusing a single scratch string for marked names reduced this to 7 allocations and 5,544 bytes with either one or all fields edited. The two-field example went from 16 allocations and 2,160 bytes to 7 allocations and 456 bytes. Concurrent builds made latency comparisons inconclusive.

The [browser measurement](../../../tests/pulse/phoenix-bench.mjs) times a synthetic click through the applied DOM update in Chromium, after ten warmups. It records the first HTML response, scripts, join and each incremental WebSocket response separately. All byte counts exclude transport framing.

Use `node tests/pulse/phoenix-bench.mjs build/phxboard 100 --summary` to measure a saved star inside a review. This mode waits for the row and its running total to change together. It checks that each response addresses exactly two components and measures the summary HTML, initial join and incremental replies separately.

### Searches in a nested LiveView

Run `node tests/pulse/phoenix-bench.mjs build/phxboard 100 --guide` to measure an empty query alternating between log order and reverse order. [The driver](../../../tests/pulse/phoenix-bench.mjs) checks every row ID, the order, a settled form, exactly one reply and one asynchronous diff per submit. It lists the pending reply and completion sizes separately. This intentionally omits the input debounce. The join size combines the main and child channels.

Run `blood bench examples/pulse/phoenix -k guide_ --samples 15 --min-ms 100 --json` for [server allocations](guide_bench.blood). On Blood 0.0.24 changing one star in eight results cost 10 allocations and 2,230 cumulative heap bytes for the stream edit and encoded push. Resetting all eight rows cost 16 allocations and 3,177 bytes. Identical results cost one allocation of 64 bytes and sent no stream update. The separate complete query fixture parses a test form event, stages the loading state, steps the worker on the calling thread and prepares the completion.

The [survey owner](guide_session.blood) now [prepares a single session region](../../../pkg/pulse/README.md#stage-a-region-and-its-response). It checks the form and revision, renders a candidate control panel and encodes its reply using a separate candidate projection. A failed projection restores the loading frame and leaves the completed job available. Committing the job releases the prepared reply. The application still copies the weather details and the previous projection, but skips unrelated HTML and the previous result rows when replacing a window.

The [search form](guide.blood) keeps its action controls in the initial render. During a search, structured fields update the pending state, attempt number, query and any changed status or selection. A `hidden` attribute controls whether **Check search** and **Cancel search** are available. Keeping these controls in the initial page increases the document and join sizes. A script-free server retains no field offsets.

Blood 0.0.25, Chromium 156 and the unmodified LiveView 1.2.0 client ran ten warmups and 100 measured searches per size. The table compares the original controls in `ca57a18` with prepared regions and structured controls in `e5cc224`. Sizes are mean UTF-8 bytes before WebSocket framing.

| Saved sightings | Pending before | Pending after | Result before | Result after |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 1,826.34 | 228.34 | 1,701 | 560 |
| 40 | 1,826.34 | 228.34 | 2,266 | 1,125 |

The new controls added 461 bytes to the initial HTML and 637 bytes to the two joins together. The projection retained another 1,598 escaped HTML bytes and 11 pairs of offsets. Each search saved 2,739 wire bytes. These are two local payload comparisons on a shared host. They do not establish a latency difference.

On the same toolchain, the complete forty-row query benchmark used 147 allocations and 51,303 cumulative heap bytes before this change. It used 120 allocations and 41,585 bytes afterward. Both measurements used 15 samples and a 100 ms minimum. They exclude the publisher, network and browser.

### Repeated review rows

The [review list](review.blood) marks interpolation boundaries with `pulse.rendered`. The [batch encoder](../../../pkg/pulse/phoenix/STREAMS.md#share-repeated-row-markup) sends one copy of its repeated markup and target commands. A one-row edit still contains the whole row because a stream has no retained row history. The [report](summary.blood) is an ordinary component with retained fields. Only the starred count changes in that component.

A local comparison with `2231a6f` used Blood 0.0.24 development builds, Chromium 156 and LiveView 1.2.0. Each `--summary` run included ten warmups and 100 measured events per size. The table gives uncompressed UTF-8 bytes before WebSocket framing. Initial HTML sizes were identical. Other tasks shared the machine, so these runs establish payload size only.

| Rows | HTML | Original join | Shared join | Original mean update | Shared mean update |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 7,085 | 7,214 | 5,414 | 2,402.18 | 1,515.18 |
| 40 | 49,391 | 55,170 | 15,815 | 2,403.18 | 1,515.18 |

The smaller messages cost additional server work. Running `blood bench examples/pulse/phoenix -k review_ --samples 15 --min-ms 100 --json` with the 40-row review fixture on Blood 0.0.24 measured cumulative allocations per iteration. Each pair shows **allocation count / heap bytes**. The benchmark renders fresh rows on each iteration and excludes network and browser work.

| Direct path | Plain rows at `2231a6f` | Shared rows at `4985ca2` | Bounded scratch at `f5ae5ea` |
| --- | ---: | ---: | ---: |
| Join forty rows | 67 / 104,364 | 187 / 119,825 | 107 / 80,785 |
| Reset forty rows | 57 / 99,510 | 177 / 114,883 | 97 / 75,843 |
| Mark one row | 8 / 3,710 | 11 / 5,142 | 9 / 4,166 |
| Save one star and refresh the total | 50 / 19,854 | 69 / 22,727 | 63 / 19,935 |

Each rendered row in the first shared version allocated space for literal text, cut positions and final offsets. These buffers outweighed the savings from sending a smaller join. Keeping up to 1,024 literal bytes and 64 cut positions [inline during interpolation](../../../pkg/pulse/interpolator.blood) removed two heap allocations per row. Only the final offsets travel with the sealed body until encoding. For strictly one-row edits, ordinary `html.strict` bodies still avoid that extra work.

### Structured field costs

On the main page, the [record form and sighting cards](render.blood) use `pulse.rendered`. A form edit sends its escaped input, validation state or hint when those fields change. A star action updates the two controls that expose the star state. The species label and hidden inputs stay in the client's earlier render. On join, siblings with identical literal text refer to the first matching card. Each still gets its own DOM key, component ID and subsequent edits.

A local comparison with the upload changes in `9dbee5d` used Blood 0.0.24, Chromium 156 and the unmodified LiveView 1.2.0 client. The [benchmark](../../../tests/pulse/phoenix-bench.mjs) sent 100 star actions after ten warmups. The initial HTML was identical in size at 8,186 and 48,588 bytes respectively. These figures cover UTF-8 payloads without WebSocket framing.

| Rows | Original join | Structured join | Original mean update | Structured mean update |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 8,421 | 7,023 | 1,270.19 | 288.19 |
| 40 | 53,482 | 18,231 | 1,270.19 | 288.19 |

A first attempt at field updates kept complete statics in every card on join. It cost 62,710 bytes for forty rows. The [shared wrapper](../../../pkg/pulse/phoenix/shared.blood) keeps the card key dynamic so the stock client can resolve an earlier sibling's template. Reconnecting starts with a new complete join. The script-free server sets `max_slots_per_region` to zero and retains no field history.

The trade-off is server memory. For forty rows the projection retains 41,054 bytes of escaped HTML plus 846 pairs of 32-bit offsets. The frame holds another copy of the offsets. This adds 54,590 bytes of content before map, vector and buffer overhead. Small edits reuse the projection buffers. A long value that shrinks releases its old reservation.

Run `blood bench examples/pulse/phoenix -k forty --samples 7 --min-ms 25 --json` for allocation counts. The direct forty-row join still used one allocation. Its encoded buffer fell from 45,791 to 15,181 bytes with the benchmark's shorter IDs and token. One star action moved from 5 allocations and 4,205 heap bytes to 8 and 4,608. The first structured implementation used 20 and 6,856. Keeping one scratch string for literal text, compacting offsets and reusing prior layout storage removed most of that cost. A validation update moved from 4 allocations and 2,586 bytes to 7 and 2,720. Shared CPU load made latency comparisons inconclusive.
