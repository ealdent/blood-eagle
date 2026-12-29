# Test LiveView handlers in Blood

Use `phxview.TestClient` to inspect what a Blood LiveView handler sends. It reads component keys and IDs from the actual response. A test can keep addressing `"review"` when an optional panel changes all the later component IDs.

The [executable Field log case](../../../examples/pulse/phoenix/client_tests.blood) goes through an authorized join, a temporary hide, a saved star, a queued count, an unsolicited push and a live redirect. It needs no HTTP listener, browser packages or JavaScript.

## Choose where to start

To exercise one component and its descendants without mounting the rest of the application, [start with `TestComponent`](#test-one-component-outside-its-page). It supplies the client, projection and component session.

For a projection with editable JSON, feed the client the rendered value on each join and the diff on each update.

```blood
let client = phxview.TestClient.new("shelf")?
let wire = phxview.Projection.mount("shelf", session)?
let join = wire.join(session, "Books")?
client.mount(join.get("rendered")?)?
let response = wire.reply(session, patch)?
client.apply(response.get("diff")?)?
```

Here `patch` must be the next session change after the join. A new mount replaces the old order, components, stream rows and title. Applying a diff stages changes first. A rejected update leaves the prior client state intact.

Use `client.markup(key)` to check the complete region after a [keyed list edit](../KEYED.md). The [replay code](test_repeated.blood) resolves moves and changed fields against the old row order. A missing prior row or out-of-range position rejects the entire update. The [native tests](repeated_tests.blood) also check the sparse wire data.

### Compare the received markup

[LiveViewTest.render](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1167-L1186) lets a test inspect the current view or one selected element. In Blood, use [`client.render()`](test_snapshot.blood) to reconstruct the document from received components. Comparing it with a fresh server render catches stale fields, misplaced children and dropped rows, even when the reply contains only a few changed values.

```blood
assert client.render()? == wire.document(session)?.as_str()
let first = client.render("first")?
assert first.contains("data-live-key=\"first\"")
let query = phxview.ElementQuery { tag: "p", component: "first" }
assert first.contains(client.render_element(query)?)
```

- `render()` includes the root wrapper. `render(key)` includes that component's wrapper, its own body and all of its current descendants in display order. It excludes siblings. Both return owned strings. A missing key fails with `.UnknownTarget`.
- For a button or hook sending a [row ID](STREAMS.md#delete-a-row-by-its-browser-id), `client.row_by_dom_id("review", "queue-bird-2")` borrows the current row body. It returns `.None` for another stream's ID, a pruned row or a missing region. Use `client.row("review", "bird-2")` for a logical key.
- For a stream, the snapshot includes the current container and row wrappers after inserts, moves, deletions and pruning. Compare it with `wire.document_with_streams(session, batches)` using the **currently visible** rows. A server-side placeholder alone describes an empty list.
- `client.markup(key)` borrows a regular component's own body. `client.row(key, row)` borrows one stream row's body. Both omit wrappers and return `.None` for an absent body. These are useful for narrow assertions without building a combined string.
- [`client.render_element(query)`](test_elements.blood) selects one element of a connected component body or stream row. It returns the original opening tag, child markup and closing tag, preserving escaping and whitespace. Use `phxview.read_element_source(document, query)` for a regular HTML document. A missing element gives `.UnknownTarget`, and multiple matches give `.DuplicateItem`. The [Field log tests](../../../examples/pulse/phoenix/client_tests.blood) compare the same form on the script-free page and in received replies.

These are plain strings for assertions. The wrapper follows `wire.document`, which omits connection attributes and the session ticket on the root. No page layout, hook changes or browser-only input state are added. Child LiveViews have their own clients. Before a first accepted join, `render` fails with `.NotJoined`. A disconnect preserves the last root, component and row for inspection. Element queries require a connected client.

The [native benchmark](../../../bench/replay/SNAPSHOTS.md) compared borrowing a row, selecting a form and rendering the whole forty-row stream. The combined string took one allocation. The existing form and stream workloads retained their original allocation counts.

### Start with the HTTP document

To exercise the transition from an ordinary page to a connected view, use [`open_page`](test_page.blood). Pass the response body as text or use `as_str()` on a rendered document. Supply the final absolute URL after any HTTP redirects. In this fixture the application issued `"ticket"` for the `shelf` root. Application connect parameters, such as a form token, come from the caller.

```blood
let origin = "https://books.test"
let params = std.json.Value.parse(r#"{"_csrf_token":"issued"}"#)?
let (client, join) = phxview.open_page(document.as_str(), "$origin/shelf", params)?
let request = phxview.join_request(join, origin)?
assert request.token == "ticket" && request.root == "shelf"
assert request.params.get("_csrf_token")?.as_str() == .Some("issued")
assert !client.connected()
```

The helper reads the main element's ID and decoded session ticket, then constructs the first [LiveSocket join](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L192-L235). It sets both initial mount counters to zero, omits the previous view URL and collects [tracked assets](CONNECT.md#detect-an-older-document). The first `<base href>` controls relative asset paths. A document with tracked URLs replaces a caller-supplied list. Use `client.join` directly for rejoin attempts and deliberately malformed hints.

Pass the message through the application's authorization and join callbacks or the [channel hub](#read-packets-from-the-channel-hub). A client stays disconnected until an accepted render arrives. The [field log asset tests](../../../examples/pulse/phoenix/asset_tests.blood) issue two actual documents, check each join and verify that only the old release receives a reload notice.

Like [LiveViewTest.live(conn)](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L235-L274), the reader reports duplicate element IDs by default. It works on well-formed server HTML, ignores inert template contents and requires one `data-phx-main` with a session. Duplicate nonempty IDs fail with `.DuplicateItem`. A script-free page has no main marker and returns `.InvalidRoot`. Use `read_form` or `read_link` for its ordinary actions. Test nested and sticky joins separately after mounting the main client.

The reader does not run scripts, load assets, repair broken HTML or apply browser policy. It supports HTTP and HTTPS URLs without embedded credentials and the adapter's empty or absent `data-phx-static` marker.

## Test one component outside its page

Use [`TestComponent.one`](test_isolation.blood) for a stateful control. The loader receives the component key and its application input. It returns the same `pulse.Component` that the parent would render. The test mounts it under a real LiveView projection, sends a join through the in-memory client and compares the result with the ordinary server render.

```blood
let input = pulse.Assign<str> { key: "meter", value: "Bay & quay" }
let part = phxview.TestComponent.one<str, u64>("weather", input, { key, label =>
    meter_card(key, label, 7)?
})?
let initial = part.check()?
assert initial.as_str().contains("Bay &amp; quay 7")

let click = part.client.trigger("increment", .Click)?
let reply = part.wire.handle_leaf(mut part.session, click, "", { message, label, count =>
    phxview.component_reply(meter_card(message.target, label, count + 1)?)
})?
let _ = part.client.reply(reply)?
assert part.check()?.as_str().contains("Bay &amp; quay 8")
```

The [meter fixture](test_isolation_tests.blood) binds the button to `#weather-meter`. The root ID is `weather` and the component key is `meter`. The client resolves the target from the original button. The projection routes the click to that component. The handler reads its previous state and returns an updated card. The test applies the response before checking again.

- `part.client.markup("meter")` borrows the component's own received body. `part.client.render("meter")` adds its wrapper and any descendants.
- `part.check()` compares the assembled client HTML with the current server document. It returns the server's sealed HTML for form and element assertions. It fails with `.OutOfSync` if the visible state diverges, for example after a reply was dropped. A change to private state alone need not change the document.
- `part.session`, `part.wire` and `part.client` are the real session, tree projection and test client. Test events, delayed pushes, failures and lifecycle reports using their usual APIs. Checks observe the state after delivery. They never roll back application mutations.

Use `TestComponent.mount(root, input, load, expand)` when the loader handles a whole level or the component owns descendants. The isolated root receives depth one. Supply the same depth mapping as its parent if a loader chooses a component kind by depth. A single initial assign can expand into multiple levels. Optional `pulse.Limits` and a depth bound limit the resulting tree. The [Field log fixture](../../../examples/pulse/phoenix/outline_isolation_tests.blood) loads just one group, reads its external submitter from the script-free document, follows the connected form and verifies both child updates without opening the enclosing index.

For components with streams, pass the complete stream seeds as the last argument to `one` or `mount`. A [stream fixture](test_isolation_tests.blood) joins with `TestComponent.one(root, input, prepare, pulse.Limits {}, [seed.clone()])`. Apply incremental changes with the usual stream replies. Pass a fresh complete seed to `part.check([seed])` when comparing with an HTTP render. The projection keeps placeholders and the application supplies current rows. A stale or missing seed that changes the visible result gives `.OutOfSync`.

This covers stateful [component rendering](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L497-L561) and a [route-free mount](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L278-L327). Both views of the markup come from one component state. No page mount, controller, router, authentication, task scheduler or browser runs. Use the application's actual page handlers to test differences between disconnected and connected mount, authorization or navigation. For plain function components, call the function and inspect the returned HTML directly.

### Find duplicate element IDs

A component mount and `part.check()` check nonempty IDs across the entire displayed tree, including generated wrappers. Call `client.checked_render()?` after applying a reply or push on any native client to opt into the same check. The operation returns the ordinary snapshot, failing with `.DuplicateItem` for a repeated ID. It adds a full markup scan only when requested.

For a diagnostic, `phxview.duplicate_id(client.render()?)?` returns the first repeated ID in document order. Pass `document.as_str()` to check an ordinary HTML page. Values are decoded before comparison. The scanner skips comments, raw text and the inert contents of templates. It expects a well-formed render and reports `.InvalidMessage` on a parser failure. It sees received HTML only. A browser test is needed for changes introduced by scripts, hooks or portals.

## Check a handler's complete response

Call `client.joined(join)?` with an accepted `channels.Join`, including any private pushes. Pass a `channels.Action` from an event or inbox handler to `client.action(action)?`. Both helpers read the same packets as a channel peer, apply them in order and return [TestEffects](test_effects.blood). For example, after an authorized join, a save handler can update the page, reply to a hook and push an event in a single response.

```blood
let result = client.action(action)?
assert result.reply is .Ok(_)
let answer = result.hook ?? fail phxview.Error.InvalidMessage
assert answer.get("saved")?.as_bool() == .Some(true)
let count = result.event("count") ?? fail phxview.Error.InvalidMessage
assert count.as_u64() == .Some(2)
```

| Field | What the client saw |
| --- | --- |
| `reply` | `.None` for a server message with no reply, `.Ok(body)` or `.Error(body)`. An error body never changes markup. Private pushes that follow it still apply. |
| `hook` | Optional raw JSON value in the reply’s `r` field. `hook_result()` borrows the value a stock client hook receives, or returns `.None` for a JavaScript `null`. |
| `events` | Every named event in wire order, including repeated names and each dispatch `phase`. `event(name)` borrows the first matching value. `event(name, .Some(.Before))` restricts the lookup to pre-patch events. |
| `visit` | A [history patch, live navigation or document redirect](NAVIGATION.md), including its local path and any flash receipt. |
| `link_redirect` | The server asked the client to rejoin at the URL from its original patch request. |
| `page_fallback` | On `client.denied(join)?`, the server returned an unauthorized or stale join. Test the normal HTTP request separately. |
| `closed` | The channel ended normally or with an error. |
| `channel_error` | The owner ended the membership with `phx_error`. LiveSocket normally retries the join. |

Use `client.denied(join)?` to inspect a rejected join and any redirect without replacing the existing page. Its `events` list contains [pending notifications](NAVIGATION.md#stop-a-mount) in wire order. The client retains any phase marker for assertions even though the browser dispatches these events in one pass. Calling `joined` with that rejection fails with `.NotJoined`.

### Follow a live redirect

```blood
let destination = result.visit ?? fail phxview.Error.InvalidRoute
assert destination.kind == .Navigate(.Push)
let message = client.follow(destination, "ticket", "https://books.test")?
let request = phxview.join_request(message, "https://books.test", true)?
```

The [Field log test](../../../examples/pulse/phoenix/client_tests.blood) includes the original connection parameters as a fourth argument to `follow`. It authorizes this request and calls the application's join handler again. A history patch keeps the client mounted. A live navigation, document redirect, link redirect or explicit close retains the last render for assertions and blocks input, including active uploads, until a fresh join. Only a live navigation can use `follow`. It copies a one-use flash receipt when present.

A malformed reply or late push leaves the entire previous client state intact. This is a test convenience. Real clients can receive packets separately and application callbacks have already run. Use [the channel hub](#read-packets-from-the-channel-hub) for broadcasts, intercepted events, presence, group subscriptions, private state and membership assignments. The direct helpers reject presence, intercepted events, broadcasts and mutations to membership settings. `joined` still accepts initial private state and subscriptions so tests can inspect the join and simulate their own callbacks. It does not install those settings.

For finer control, `client.accept(join)?` handles just the successful join reply, `client.reply(payload)?` handles one successful response and `client.push(push)?` handles one private diff. These lower-level helpers return decoded JSON. `client.pushes(packets)?` applies a sequence of private pushes and returns its one optional navigation instruction. Each lower-level call leaves channel lifecycle decisions to the test.

## Render a set of async results

[LiveViewTest.render_async](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1046-L1094) waits for work already started by a view or component. Pulse applications own their queues, tasks and delivery handlers. [`client.render_async`](test_async.blood) accepts a snapshot of tickets, a queue step budget, the real worker function and a callback that returns a `channels.Action` for one completion. This uses [deterministic job steps](../README.md#settle-selected-jobs-in-tests) with no active worker, scheduler or sleeps.

The [field log search](../../../examples/pulse/phoenix/guide_tests.blood) replaces a query while its result is waiting, then runs the second query. Here `prior` is the old ticket and `wanted` belongs to the new query. Only the new result updates the connected child.

```blood
let report = client.render_async(jobs, [prior, wanted], 1, { _, input => survey_run(input) }, { task =>
    assert task == wanted
    guide_ready(mut board, 7, jobs, result_notice(2), 5)?
})?
assert report.steps == 1 && report.delivered.len() == 1
let rows = client.stream("matches") ?? fail pulse.Error.MissingKey
assert rows.len() == 1 && rows.keys()[0] == "bird-3"
```

The [summary count](../../../examples/pulse/phoenix/client_tests.blood) uses the same helper to consume an async assign and apply a private push to a root view. For component jobs, bind `let selected = tasks.tickets(.Some("book"))` and pass `selected.view_of()`. Each ticket must belong to the supplied queue. A disconnected client rejects the call before executing work. All selected tasks must settle before any notification. A short budget returns `pulse.StepError.Limit` and leaves completed results in the queue.

The callback runs in snapshot order for tickets still ready. It owns membership checks, expiry and consuming the result. It can cancel another job or schedule fresh work. Only selected tickets get notifications. A patch keeps delivery active. Departure or a channel close stops delivery, leaving later results with the queue. The report pairs each delivered ticket with its [effects](#check-a-handlers-complete-response). Inspect the updated client for the final markup, stream or title.

Each action is applied separately. A failed callback or malformed response leaves earlier successful actions visible. The helper cannot undo application side effects or restore previously consumed jobs. Use a test with actual workers for scheduling races and real deadlines.

## Read packets from the channel hub

For membership state, private inbox groups, interceptors, deferred operations or a real channel error, send the request through the hub. Feed the [decoded packets](test_channel.blood) to the test client in delivery order. This tests what a channel peer actually receives. It needs no listener or server task.

Here the application provides its `channels.SocketHandler`. The `shelf` view shows `first`. Clicking **Open** returns a component change followed by a private announcement. Include the separate [channeltest package](../../channeltest/) in the test application for the probe.

```blood
let client = phxview.TestClient.new("shelf")?
let hub = channels.Hub.new(channels.Limits {})
let peer = channeltest.Probe.connect(mut hub, channels.Connect { target: "reader" })?
let join = client.join("ticket", "https://books.test/shelf")?
let tag = peer.join<std.json.Value>(mut hub, join.topic, join.payload)?
let mounted = client.channel_join(peer.next(mut hub)?, tag)?
assert mounted.reply is .Ok(_) && client.connected()

let click = client.event("click", "open", "first")?
let change_tag = peer.push<std.json.Value>(mut hub, click.topic, click.event, click.payload)?
let changed = client.channel_reply(peer.next(mut hub)?, change_tag)?
assert changed.reply is .Ok(_) && client.markup("first") == .Some("Opened")
let pushed = client.channel_push(peer.next(mut hub)?)?
assert pushed.event("eagle:announce").is_some()

let leaving = peer.leave(mut hub, join.topic)?
let _ = client.channel_reply(peer.next(mut hub)?, leaving)?
let end = client.channel_push(peer.next(mut hub)?)?
assert end.closed && !end.channel_error && !client.connected()
assert peer.empty(hub) && peer.close(mut hub)
```

The three readers consume one `channels.Message` at a time and return the same `TestEffects` as a direct callback. Other transports can provide the output of `channels.decode`.

- `channel_join(packet, tag)` accepts a mount or returns the rejection as `.Error`, including any redirect, recovery hint or pending events. Supply a fresh tag for each join. Process the previous membership’s terminal packet or call `client.disconnect()` before replacing it.
- `channel_reply(packet, tag)` matches one request and interprets a successful diff, hook reply or navigation. A departing view still accepts its empty leave acknowledgement. Keep the expected references in the test or transport. The client does not retain a history of consumed tags.
- `channel_push(packet)` accepts a private diff, navigation or channel end. An ordinary close sets `closed`. A channel error sets both `closed` and `channel_error`. A test can then rejoin on the same socket. Use the probe itself for other events such as presence snapshots.
- `client.disconnect()` simulates loss of the transport. Like a terminal packet, it keeps the last markup available to assertions and blocks further input until a new mount.

All readers check the topic and reject binary data. The default Phoenix V2 serializer includes the join reference in every private packet. After a rejoin, an old packet fails with `.OutOfSync`. For a legacy V1 probe, pass `.V1` as the third argument to `channel_join`. This format omits the join reference. Reply tags and terminal references can still be checked, but a private V1 push does not identify a generation. Drain earlier deliveries before rejoining.

A malformed packet leaves the client's preceding render intact. Earlier valid deliveries have already applied. The [hub tests](test_channel_tests.blood) cover a denied join, an inbox group notification, a reply followed by `phx_error`, rejoin, late packets and normal leave.

### Replay one edit

Run `blood bench examples/pulse/phoenix -k client_ --samples 7 --min-ms 25 --json`. The [fixture](../../../examples/pulse/phoenix/client_replay_bench.blood) replays a star and unstar on the same sighting. Both readers go through the Phoenix text codec and check the announcement and resulting body. The measurements exclude server-side rendering, hub dispatch and network transport.

On Blood 0.0.25 the initial callback reader used 198 allocations for a three-row page and 1,234 allocations for forty rows. The channel reader used 121 and 639, respectively. Both readers copied unchanged client state for each edit. The direct callback reader also staged the entire action so it could undo any late failure in a sequence of pushes.

The reader now keeps the component ID index built for the last full layout. For a component edit it checks and stages only the new bodies, then swaps them in together. A malformed later body still leaves the old page intact. Layout and wrapper changes still rebuild the page, and an action with extra pushes still stages the full client. The index costs one entry per mounted component.

| Reader | Rows | Allocations before → after | Allocated bytes before → after | Copies before → after |
| --- | ---: | ---: | ---: | ---: |
| Callback | 3 | 198 → 86 | 49,744 → 16,088 | 59 → 34 |
| Callback | 40 | 1,234 → 86 | 309,024 → 16,088 | 207 → 34 |
| Channel | 3 | 121 → 69 | 29,720 → 14,320 | 30 → 18 |
| Channel | 40 | 639 → 69 | 160,160 → 14,320 | 104 → 18 |

These are per-iteration test client counters. They do not measure browser or server latency. The host had other builds running during the comparison.

## Send events

The join builders work before mounting. Use the other helpers after a successful mount. `link` reads a visit for your test to follow. The other calls return a `channels.Message` to pass through your application handler or projection decoder.

| Helper | Input |
| --- | --- |
| `join(token, url, params, navigating, flash)` | The application's ticket, absolute URL and optional connection parameters. Enable `navigating` for live redirects. |
| `child_join(token, params, mode)` | An explicit child ticket and optional parameters. Defaults to an ordinary nested child. For a [rendered child](#join-a-rendered-child), read the current parent instead. |
| `link(id)` | Read the [rendered local destination](#follow-a-rendered-link) and its history mode. This returns a `TestVisit` for the test to follow. |
| `patch(url)` | Absolute URL for an in-place history change. |
| `trigger(id, trigger, input)` | Read the [current element](#drive-a-rendered-control). Defaults to a click. |
| `scroll(key, direction)` | Trigger one [InfiniteScroll callback](#scroll-a-paged-stream) using the relevant displayed row. |
| `hook(id, name, value)` | Resolve the current hook element and its optional target, then send the supplied event. |
| `event(kind, name, key, value)` | Click, key, focus, blur, hook, `js`, `exec` or `remove` event. Omit the region key for a root event. A hook accepts any JSON value. Other controls expect an object. |
| `bound_control(control, key, value)` | A [control declaration](README.md#match-a-non-form-control) and optional target region. Omitting the JSON object supplies the declared key press. An explicit object must match the key filter. |
| `form(name, fields, key, changed, uploads)` | Ordered successful controls, optional region key, changed field and upload metadata. |

```blood
let save = client.form("save", [
    ("_csrf_token", "token"), ("book[title]", "Home & away"),
    ("tags[]", "travel"), ("tags[]", "memoir"), ("action", "publish"),
], "editor")?
```

For a [hook event](hook_value_tests.blood), `client.event("hook", "inspect", "first", data)?` models the stock browser’s `pushEventTo` after it resolves a single target. Omit the target with an empty string to model `pushEvent`. The client sends an empty object for a missing payload, `null`, `false`, numeric zero or an empty string. Responses preserve those original values in `effects.hook`. Check `effects.reply is .Ok(_)` before using `effects.hook_result()` to inspect the successful callback. An error reply rejects the request. The test client preserves the exact digits of JSON numbers. Use strings for IDs outside JavaScript’s safe integer range.

Use `client.event("exec", "ready", "first")?` for a [lifecycle push](command_event_tests.blood). The helper writes a JSON `null` as the event type. A `remove` event writes the literal string. Both use the usual current component lookup. Keep using `"js"` for an explicit `liveSocket.js().push`.

The [event helpers](test_events.blood) keep repeated names and encode spaces, punctuation and Unicode as HTML form fields. Include the submitter when a form has multiple actions. A changed field sets `meta._target`. The helper resolves the region key to its current numeric ID and rejects targets the client no longer owns.

When using [form bindings](README.md#read-the-same-bindings), `client.bound_form` takes a declaration and phase followed by the same fields, component key, changed field and optional uploads. It selects the declared event name. The test and application can share the declaration.

```blood
let events = phxview.FormEvents {
    submit: "save", change: "check", recovery: .Event("restore"), target_id: "edit-panel",
}
let edit = client.bound_form(events, .Change, [("book[title]", "Home")], "editor", "book[title]")?
```

After `wire.read` resolves the message to an event, the [nested reader](FORM_PATHS.md) gives `events.read_path(event, "editor")?.path == ["book", "title"]`. The flat reader gives `events.read(event, "editor")?.field == .Some("book[title]")`. A rendered command with a literal array in `value._target` requires the nested reader. Both keep the same encoded body.

For `.Recover`, an automatic binding emits a change, an ignored binding rejects the request, and a named recovery emits that event. The helper rejects a missing submit or change binding and inconsistent target declarations. Keep `client.form` for deliberately unknown events or incorrect destinations. See the [executable cases](form_tests.blood).

## Join a rendered child

A browser locates nested roots by `data-phx-parent-id` and sticky roots by `data-phx-sticky`. A native test can [read those mounts](test_children.blood) from the latest parent render, including current stream rows. The [weather test](../../../examples/pulse/phoenix/weather_tests.blood) checks that the child records a change without advancing the parent.

```blood
let children = parent.children()?
assert children.len() == 1 && children[0].mode == .Nested
let (station, join) = parent.open_child(children[0].id, params)?
let reply = bind_weather(mut board, 1, "private", join)?
let _ = station.joined(reply)?
let rain = station.submit_form("weather", phxview.FormFill { submitter: .Some(("sky", "Rain")) })?
let _ = station.action(weather_event(mut board, 1, "private", rain)?)?
```

- `children` returns the direct mount IDs and modes in display order. It describes the roots offered by the parent. Each child still needs its own authorization and join. Read grandchildren on the corresponding child client.
- `open_child(id, params)` also works without listing mounts first. It rereads the ticket and sticky flag at the time of the call and returns a disconnected client plus a `channels.Message`. Apply an accepted reply with `joined`. Ambiguous IDs, removed children and invalid tickets fail. An older captured request can still reach the server, so always recheck the [child gate](CHILDREN.md).
- Drive controls and forms on their own client. A parent cannot send events to a child by naming its root or the ID of an inner control. The ordinary `read_form` can still read the whole script-free document.
- A child client has its own render, component IDs and channel lifetime. Explicitly disconnect it when its channel ends. Keep an authorized sticky client through a compatible main navigation. A parent disconnect does not locate and disconnect separate client values for you.

See the [native cases](test_children_tests.blood), LiveView 1.2's [test child lookups](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1116-L1134), [mount discovery](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom.ts#L228-L234) and [join payload](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L192-L205). These helpers recognize this adapter's `div` roots. Keep a browser test for connection timing and actual DOM identity.

## Follow a rendered link

A URL written directly into a test can keep working when the page points somewhere else. Read the anchor by its HTML ID first. [Field log](../../../examples/pulse/phoenix/client_tests.blood) checks that both modes visit the same summary.

```blood
let plain = phxview.read_link(document, "summary-link")?
assert plain.kind == .Redirect
let link = client.link("summary-link")?
assert link.kind == .Navigate(.Push) && link.path == plain.path
let join = client.follow(link, "ticket", origin, params)?
let request = phxview.join_request(join, origin, true)?
```

The [link reader](test_links.blood) decodes the local `href`, including escaped query separators. An ordinary document uses that path even when the anchor includes optional LiveView attributes. On a connected page the [stock listener](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts#L1394-L1443) also reads `data-phx-link` and `data-phx-link-state`. The helper returns a `TestVisit` without moving the client.

- For `.Patch(.Push)` or `.Patch(.Replace)`, call `client.patch("$origin${link.path}")?` and pass the packet to your handler. Check the requested history mode separately.
- A `.Navigate` visit starts a replacement join with `client.follow`. Authorize that join before attaching the replacement view.
- For `.Redirect`, visit the normal HTTP handler using the path. It can return a script-free document.

The [native cases](test_links_tests.blood) check a current anchor after edits and remove its old destination with the stream row. The helpers cover local paths beginning with a single slash and the current browsing context. Use a browser for relative links, new tabs, downloads, competing click actions and actual history traversal.

## Find controls without HTML IDs

Use [`ElementQuery`](test_elements.blood) when a page repeats controls or a component deliberately omits IDs. As in [LiveViewTest.element](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1235-L1268), a text filter can match part of an element's text. Inspecting one element or sending an event requires one match.

The [field log review test](../../../examples/pulse/phoenix/client_tests.blood) starts with three **Hide** buttons. It identifies the button by stream row and sends the event encoded on the current element. The target comes from the button's actual `JS.push` command.

```blood
let control = phxview.ElementQuery { tag: "button", component: "review", text: .Some("Hide"), exact: true }
assert client.count_elements(control)? == 3
control.row = "bird-2"
let hide = client.trigger_element(control)?
assert hide.payload.get("cid")?.as_u64() == client.id("review")
let _ = client.reply(summary_event(mut board, hide, origin)?)?
assert !client.has_element(control)?
```

A query requires a lowercase HTML tag. Each optional filter must match.

| Filter | Meaning |
| --- | --- |
| `class_name` | One complete token from the class list |
| `present` | Lowercase attribute names that must exist, including empty values |
| `attrs` | Pairs of a lowercase attribute name and an exact decoded value |
| `text` | Case-sensitive substring of decoded descendant text with HTML whitespace collapsed |
| `exact` | Require the complete normalized text |
| `component`, `row` | Keys of the current component and stream row, independent of the event's target |

`client.has_element(query)?` accepts any number of matches greater than zero. `client.element(query)?` returns a snapshot with `tag`, `text`, `component`, `row`, `disabled` and decoded `attributes`. Use `attr("name")` to distinguish a missing attribute from an empty one. `trigger_element` and `link_element` resolve the query again on the latest render. Missing and ambiguous matches give `.UnknownTarget` and `.DuplicateItem`. A component or row filter lets a count or inspection skip unrelated fragments. Dispatch also scans the other fragments for event targets and duplicate IDs. A disabled control can be inspected but cannot be activated. A disconnected client requires a fresh join.

Use the same query to check progressive navigation with the script-free document.

```blood
let link = phxview.ElementQuery { tag: "a", class_name: "nav", text: .Some("books") }
let label = phxview.read_element(body, link)?
assert label.text == "View books"
assert phxview.read_link_element(body, link)?.kind == .Redirect
assert client.link_element(link)?.kind == .Navigate(.Push)
```

The [native tests](test_elements_tests.blood) cover text split across nested elements, escaped values, disabled fieldsets and changes to a row's binding. The reader handles well-formed, explicitly closed HTML. It searches the rendered bodies and rows of this view, excluding synthetic wrappers, inactive templates, scripts and independently joined children. The ordinary document has no component or row lookup. For CSS selectors, computed visibility, accessible names and client-side mutations, use a browser.

## Drive a rendered control

Use [the control helpers](test_controls.blood) when a test should fail if the app removes a button, changes its binding or dispatches to a different component. Pass the HTML ID without a leading `#`. Each call reads the latest applied render, including nested components and current stream rows. The result is a single message you can send to the usual handler.

The [review notice](../../../examples/pulse/phoenix/finish_tests.blood) offers two ways to dismiss the same message. A click clears the named flash. Pressing Escape sends a separate keyboard event. A different key fails locally. After applying the dismissal reply, the client can no longer find the button.

```blood
let click = client.trigger("review-dismiss")?
assert click.payload.get("event")?.as_str() == .Some("lv:clear-flash")
let shortcut = phxview.ControlInput { key: "Escape" }
let escape = client.trigger("review-dismiss", .Keydown, shortcut)?
assert escape.payload.get("event")?.as_str() == .Some("dismiss-review")
```

Use any [control trigger](README.md#match-a-non-form-control), including focus, blur and click-away. For keyboard events, supply the pressed key. Like [LiveViewTest](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/client_proxy.ex#L1154-L1288), a local key binding takes priority over a window binding. Specify `.WindowKeydown` or `.WindowKeyup` to read the latter directly.

- `phx-target="#id"` selects the component that currently owns the element. An explicit [push destination](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/js.js#L88-L155) takes precedence. Without either, the view handles the event. Missing or duplicate IDs produce `.UnknownTarget`. Disabled controls and missing bindings produce `.InvalidCommand`.
- A numeric `phx-target` addresses an active component in this view. Resolve its current key with `client.key(cid)` or look up the number with `client.id(key)`. A [direct push](ACTIONS.md#target-a-component-directly) uses the same ID. The [reader](test_targets.blood) accepts positive integers through 9,007,199,254,740,991. A decimal string must use ordinary digits without a sign or leading zeroes. A retired number raises `.UnknownTarget`, even if the same key returned in a later diff. See the [retirement tests](test_component_target_tests.blood) and [LiveView's target lookup](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L337-L368).
- Supply `ControlInput.metadata` for a browser callback’s JSON object. The [keyboard listener](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts#L1012-L1042) checks `phx-key` against the pressed key before applying metadata. [LiveSocket](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1635-L1669) then overlays `phx-value-*`, the current control value and any explicit push values, in that order.
- A button with no value contributes an empty string. Text inputs, textareas and selects use the rendered value. To include a local edit, set `value: .Some("draft")`. Clicking checks a radio or toggles a checkbox. Unchecked fields omit the value. To model a previous local change, supply `checked: .Some(false)` or `.Some(true)` for the state **at dispatch**. The client never retains unsent edits.
- A [hook test](../../../examples/pulse/phoenix/client_tests.blood) can call `client.hook("review-first", "review-first", marks)?`. The first argument locates an element with `phx-hook`. The second is the event the hook sends. Only the supplied payload is sent. This models hooks that use a declared `phx-target` for `pushEventTo` or use `pushEvent` when it is absent. Use `client.event` if the hook chooses its destination some other way.

The [native cases](test_controls_tests.blood) cover plain bindings and command lists containing one push. Visual commands are skipped. Multiple pushes, application dispatches, navigation or indirect execution require another test. Use a browser to verify effects, keyboard focus, hidden elements, bubbling, browser-specific input normalization, timing and JavaScript. Use `client.submit_form` to exercise a form submission. A click helper only checks the binding on the selected element.

### Dispatch to several targets

A [target list](ACTIONS.md#send-one-event-to-several-components) can generate multiple independent requests. The native helpers return a `Vec<channels.Message>`. Resolve the entire list first. Then deliver each message to the handler separately and apply its reply. This preserves the IDs at click time, including when the first reply moves or removes a later target.

```blood
let messages = client.trigger_targets("refresh")?
assert messages.len() == 2
for message in messages {
    let .Event(event) = wire.read(message, "")? else { fail phxview.Error.InvalidMessage }
    assert event.name == "refresh"
}
```

- `trigger_targets(id, trigger, input)` and `trigger_element_targets(query, trigger, input)` select **one** control and use its current [click or keyboard binding](#drive-a-rendered-control). `trigger` defaults to `.Click`. An explicit push target replaces the control target.
- `hook_targets(id, name, value)` uses the hook's target with a caller-supplied payload. An untargeted hook sends one root message. Only the payload goes to the handler.
- Like [LiveViewTest.with_target](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1188-L1204), `event_targets("click", "refresh", ["panel-a", "panel-b"])` addresses current elements directly without locating a control. Its optional fourth argument is the event value. The [Field log case](../../../examples/pulse/phoenix/client_tests.blood) delivers two saved-star requests to the current sighting components and checks their script-free forms.

The [reader](test_many.blood) supports a comma-separated list of at most 32 ID selectors within one view. It follows the current document order, including stream moves, and skips missing IDs when other elements still match. An entirely missing selection, an ambiguous document ID or a selected child view fails with `.UnknownTarget` before returning any messages. The single-message helpers reject a list. Use a browser for arbitrary CSS or targeting different LiveViews. [Native tests](test_many_tests.blood) cover partial matches, removed components, stale requests and two matches owned by one component.

## Drive the rendered form

Use [form helpers](test_forms.blood) to test what the server actually renders. Identify one form by its HTML ID, without a leading `#`. Supply just the changes a user could make. A renamed input, stale submitter or missing component will fail the test without calling a handler.

In [Field log](../../../examples/pulse/phoenix/client_tests.blood) the same editor renders on an ordinary page and in a connected view. On the page, read the method, action and ordered fields before calling the normal HTTP handler.

```blood
let edits = phxview.FormFill { values: [("species", "Héron & tern")] }
let post = phxview.read_form(page(native, .Native)?, "entry", edits)?
assert post.method == "POST" && post.action == "/log/private"
let params = controller.parse(post.encoded()?, text_limits())?
assert visit(mut native, 4, params, .Native).status == 303
```

For a connected form, `client.change_form("entry", "species", edits)?` extracts the rendered `phx-change` name. It sets `meta._target` to the field name. `client.submit_form("entry", edits)?` reads `phx-submit`. Both return a `channels.Message` to deliver to your handler. A form can add metadata with `phx-value-*` attributes, kept separate from the submitted fields. An ordinary form sends to the view. A `phx-target="#id"` resolves to the component containing that element, using its current numeric ID. Each call reads the last applied server render, so supply any unsent edits again or apply the preceding reply. A form can bind both actions to one read-only [search](../../../examples/pulse/phoenix/guide_tests.blood). The server’s stricter `FormEvents.read` contract still requires separate names when it infers the phase.

To choose a submit button, supply its name and value. Use `submitter_id` instead to select an unnamed button or distinguish two identical actions. Only a named submitter adds a field. The button can be outside the form, including in a stream row associated through `form="summary-mark"`. Removing that row also removes the choice. Likewise, collapsing a [nested group](../../../examples/pulse/phoenix/outline_tests.blood) removes its forms. Reopening it can allocate new component IDs.

The [field log review](../../../examples/pulse/phoenix/client_tests.blood) locates the **Star** submitter in a stream row by its label. The server can change the generated value without requiring the test to duplicate it.

```blood
let add_star = phxview.ElementQuery { tag: "button", component: "review", row: "bird-1",
    text: .Some("Star"), exact: true }
let edit = phxview.FormFill { submitter_query: .Some(add_star) }
let star = client.submit_form("summary-mark", edit)?
let _ = client.reply(summary_event(mut board, star, origin)?)?
```

Like [LiveViewTest.put_submitter](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L646-L675), `submitter_query` requires a named enabled submit button or submit input. It [searches the form's own controls](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/client_proxy.ex#L1303-L1316), including associated buttons elsewhere in the document. It preserves the selected button's position, name, value and HTTP overrides even when two choices submit the same pair. `read_form` also accepts a query without component or row selectors on ordinary HTML.

Choose just one of `submitter`, `submitter_id` and `submitter_query`. Queries that find zero or multiple controls, a disabled field or the wrong type produce `TestFormError.InvalidSubmitter`. Change events, file selection and form recovery never take a submitter. See [tests of duplicate actions and form association](test_submitter_tests.blood).

Use `client.native_form(id, edits)?` to simulate ordinary HTTP submission from a connected view. A selected button can override the method, action and encoding. The `triggered` flag records whether a marker is present. `encoded()` accepts URL-encoded forms and normalizes line breaks to CRLF. The live event keeps LF.

### Follow a validated form to HTTP

Apply the [one-component handoff reply](README.md#submit-an-existing-form-to-http), then call `client.follow_trigger_action(id, edits)?`. The form must have a `phx-trigger-action` attribute. A missing marker gives `.InvalidCommand`. As in the [1.2 client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom.ts#L710-L715), even `phx-trigger-action="false"` counts. Omit the attribute to stay connected.

```blood
let choice = phxview.FormFill { submitter: .Some(("sheet", "print")) }
let _ = client.reply(validated)?
let post = client.follow_trigger_action("survey-notes", choice)?
assert post.method == "POST" && post.action == "/log/private/weather"
let fields = controller.parse(post.encoded()?)?
assert fields.require("sheet")? == "print"
```

Pass the original button if it survived validation. The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom_patch.ts#L607-L630) inserts its name and value in order only if the button is inside the patched component. A toolbar elsewhere can supply ordinary associated inputs, but its submit button is omitted from this handoff. The form itself determines method, action and encoding. An empty action denotes the current URL. Use `follow_trigger_action_element(query, edits)` to select a form without an ID.

Like [LiveViewTest.follow_trigger_action](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1978-L2067), this checks the marker on the current form. Pulse returns a `FormSubmission` for your test to dispatch to its chosen HTTP handler. It does not send a request, attach files, consume the marker or disconnect the test client. Check both halves in the [survey print test](../../../examples/pulse/phoenix/notes_tests.blood). After rejoining, the form must have lost its trigger. [Control tests](test_trigger_action_tests.blood) cover repeated fields, external submitters, missing markers and disabled controls.

### Submit a form without an ID

Like [LiveViewTest.form](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1271-L1293), the [form query helpers](test_form_query.blood) can find a form by its rendered attributes or text. For example, the [field log](../../../examples/pulse/phoenix/summary.blood) has a form with two destinations and a hidden token. Its [navigation test](../../../examples/pulse/phoenix/client_tests.blood) presses **Back to sightings** and uses the actual hidden fields.

```blood
let finish = phxview.ElementQuery { tag: "form", component: "report", attrs: [("phx-submit", "summary-return")] }
let button = phxview.ElementQuery { tag: "button", text: .Some("Back to sightings"), exact: true }
let edits = phxview.FormFill { submitter_query: .Some(button) }
let post = client.native_form_element(finish, edits)?
let event = client.submit_form_element(finish, edits)?
assert event.payload.get("value")?.as_str() == .Some(post.encoded()?)
```

Use `change_form_element(query, name, edits)` to change a named input. Use `phxview.read_form_element(document, query, edits)` with a query that omits component and row filters to inspect a script-free page. These helpers check the same fields and submitters as the ID helpers. A missing form returns `.UnknownTarget`, multiple matches give `.DuplicateItem` and a query for another tag gives `.InvalidCommand`.

Each call finds the form, then collects associated controls in document order from the same render. A query scoped to a stream row can look it up directly during the first pass. The second pass still checks the full view for targets and associated controls. A form with an ID can have external controls preceding it. A form without one can use only its own controls. Use an ID when available for a single pass. Automatic draft recovery still needs a stable ID that survives reconnection. The [tests](test_form_query_tests.blood) replace a row's command and hidden values between submissions and reject it once removed.

### Choose the input that changed

Use `client.change_input(form_id, field, edits)` when several controls share a name or the control is in a separate component. The [input reader](test_input.blood) selects a single editable input, select or textarea associated with this form. A query for a stream row uses that row's current position, owner and binding. The remaining fields still come from the whole form.

For example, a toolbar can offer another radio option for the editor. Only the radio uses `phx-change="choose"`. The editor has `id="book"`, `phx-target="#log-editor"` and a hidden token for ordinary HTTP submission.

```blood
let toolbar = html.strict"""
    <input type="radio" form="book" name="section" value="photos" phx-change="choose">
    """?
let option = phxview.ElementQuery { tag: "input", attrs: [("value", "photos")] }
let request = client.change_input("book", option)?
let .Event(event) = wire.read(request, "")? else { fail phxview.Error.InvalidMessage }
assert event.name == "choose" && event.target == .Some("drawer")
assert event.value.as_str() == .Some("section=photos")
```

Here `drawer` is the component rendering the toolbar. The field's own handler receives all successful controls named `section`, in document order. The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1825-L1873) keeps the form's metadata and omits unrelated fields such as the hidden token. Without a field handler, the form handler receives the whole form. Check both with the application's own validation rules.

- `change_input_element(form_query, field, edits)` also works on a form without an ID. External controls need an explicit `form` association. A missing or ambiguous field fails before dispatch. File inputs use [`select_files`](test_picker.blood).
- Selecting a radio by query checks that option. A conflicting edit returns `InvalidChoice`. The name-based `change_form` uses the checked radio after edits and rejects an empty radio group. For other repeated controls it uses the first editable source. Use an exact query when their handlers differ.
- For text, selections and checkboxes, supply the resulting values in `edits`. Values for repeated inputs follow document order. This helper builds one message, leaving the client's render unchanged until you apply a reply.

The [native cases](test_input_tests.blood) cover identical radio values, a file picker owned by another component and a stream row that moves, changes its command and disappears. The [paired measurements](../../../bench/replay/INPUTS.md) compare named and exact sources on one and forty rows. The [Chromium cases](../../../tests/pulse/phoenix.test.mjs) check an accepted field-log change and inspect the scoped messages for deliberately unregistered handlers.

### Reset to the rendered defaults

A stock [form reset](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts#L1724-L1741) clears prior focus and submit markers and dispatches a change on the first reset control associated with the form. With `phx-change="check"` on the form and `<button type="reset" name="undo" value="yes">Undo edits</button>`, test this through the same event reader as any other change.

```blood
let request = client.reset_form("entry")?
let .Event(event) = wire.read(request, "")? else { fail phxview.Error.InvalidMessage }
let post = route.read(event, "editor")?
assert post.phase == .Change && post.field == .Some("undo")
assert post.body == "token=original&_unused_title=&title=Guide&undo=yes"
```

This example assumes a hidden token, a title input whose current rendered value is **Guide**, and a binding targeting the editor. `reset_form_element(form_query)` also supports anonymous forms. Both [helpers](test_reset.blood) use current server-rendered defaults. They take no pending edits and return one message for your handler.

- LiveSocket chooses the first reset input or button in document order, including associated controls outside the form. This still holds when the first button is disabled and the user pressed another one. A disabled fieldset suppresses the [injected hidden value](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1677-L1696). A form with no reset control emits no message. The helper returns `UnknownTarget` in that case.
- A [button](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1844-L1876) contributes its name and value at that position. An `input type="reset"` supplies the target name only. LiveSocket sends the string `"undefined"` for an unnamed source. When the source has its own change handler, the form data includes only that name.
- The browser's default value may differ from the current render after a local edit or client-side mutation. Use a real browser to check focus, defaults and animation-frame timing. For a server-side discard, validate the token, revision and explicit intent, then restore the last committed fields independently of the untrusted reset values. The [survey example](../../../examples/pulse/phoenix/README.md#edit-survey-details) includes an ordinary HTTP fallback.

### Test a form that uses JS.push

A form can provide a [push command](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/js.ex#L342-L383) for `phx-change` or `phx-submit`. Use the event name in the server's `FormEvents` declaration and render the encoded command in the form.

```blood
let routes = phxview.FormEvents { submit: "save", target_id: "editor" }
let actions = phxview.Actions.new()
actions.push(routes.submit, routes.target_id, std.json.Value.parse(r#"{"source":"review","version":2}"#)?)?
let command = actions.encode()
let body = html.strict"""
    <form method="post" action="/books" phx-target="#editor" phx-submit="$command" phx-value-source="form">
      <input type="hidden" name="isbn" value="1">
      <button type="submit" name="save" value="yes">Save</button>
    </form>
    """?
```

In this example, the `result` component contains the element with ID `editor`. After mounting the form and component, compare the event and the plain HTTP submission.

```blood
let query = phxview.ElementQuery { tag: "form", attrs: [("action", "/books")] }
let edits = phxview.FormFill { submitter: .Some(("save", "yes")) }
let plain = phxview.read_form_element(body, query, edits)?
let message = client.submit_form_element(query, edits)?
let .Event(event) = wire.read(message, "")? else { fail phxview.Error.InvalidMessage }
let post = routes.read(event, "result")?
assert post.body == plain.encoded()? && post.body == "isbn=1&save=yes"
assert event.meta.get("source")?.as_str() == .Some("review")
assert event.meta.get("version")?.as_u64() == .Some(2)
```

- **Fields and metadata.** LiveView [merges command values](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1635-L1668) over `phx-value-*` metadata, preserving JSON types. The successful controls remain in the URL-encoded body. All these values are client input.
- **Changes.** The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/js.js#L88-L158) resolves an explicit command target before the form's `phx-target`. The same rule applies to [file selection](test_picker.blood) and a field's own change command. The latter sends only the changed name. An input's own change binding [sets the source context](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts#L1670-L1728). A numeric input target wins. Otherwise, absent an explicit command target, [LiveSocket checks the form](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1556-L1572). An untargeted form sends to the root, a numeric form target sends to that component, and a form selector uses the component containing the input's selected element or the input itself. This also applies to external inputs with `form="..."`.
- **Submission.** A numeric command target [reaches the component directly](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1556-L1570). A selector in a command requires `phx-target` on the form for component delivery. A numeric form binding wins over that selector. Without a form binding, LiveView 1.2 [finds the view by selector](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L337-L368) but [omits the component ID](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1998-L2010).
- **Recovery.** A replay uses saved form values and metadata with the [command from the new render](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L2173-L2245). Both `phx-change` strings must match. The client resolves the incoming form before the command runs. Its `phx-target` determines the owner. Without `phx-target`, a direct push can supply the component number. A selector in a recovery command uses the incoming form's own component. If neither supplies a target, LiveSocket also checks the [saved form](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L2276-L2348). An old numeric binding keeps its number. An old selector uses the new form's owner. Always check the current region key when accepting a draft. See the [form and picker tests](test_component_files_tests.blood).

The [native tests](test_form_push_tests.blood) and [Chromium check](../../../tests/pulse/phoenix.test.mjs) exercise overlapping metadata and conflicting targets. These helpers support a single server push and the same optional visual commands as `trigger`. Use a browser to verify client-side effects and commands with several server pushes.

### Fill in successful controls

- **Defaults**. Hidden tokens, read-only values, checked boxes and radio buttons, selected options, input values and textarea text come from the render. Duplicate names keep document order. Disabled controls, unnamed controls and unselected submitters contribute no fields. An input inside the first legend of a disabled fieldset remains eligible.
- **Edits**. Use exact HTML names, including brackets. For repeated text inputs, supply one value per editable control, in order. For checkboxes or multiple options, list the selected values. Use `clear: ["tags[]"]` to select none. Unchecking a box preserves a same-name hidden fallback. Unknown controls and attempts to write hidden or read-only fields return `TestFormError.Unavailable`. Missing choices return `InvalidChoice`.
- **Change events**. A field's own `phx-change` sends just that name. An ordinary change sends the whole form, including `_unused_` markers for untouched fields. By default edited and changed names count as touched. Supply `touched: .Some(names)` to specify the previous focus history instead. The current changed input still counts as touched. A form or field can opt out with `phx-no-unused-field`.

### Reconnect with a draft

Capture before the disconnect. Rejoin the same client, then create the message. This example simulates a value set by script before focus.

```blood
let local = phxview.FormFill { values: [("species", "House sparrow")], touched: .Some([]) }
let draft = client.capture_form("entry", local)?
client.mount(board.wire.join(board.log)?.get("rendered")?)?
let recovery = client.recover_form(draft)?
```

The draft carries the **old** field values, including hidden revisions and form metadata. Recovery reads the **new** component ID and `phx-auto-recover` event. It requires the next mount of the same root, the same form ID and unchanged `phx-change`. By default the change binding handles recovery. An ignored form cannot recover. File references are omitted. Associated external controls follow the form's own controls on replay.

The [Field log test](../../../examples/pulse/phoenix/client_tests.blood) drops a successful save reply and reconnects. The posted revision is stale. The handler rejects the old draft and keeps the saved row. This check belongs to the server. Treat every message as untrusted even if a browser normally hides a field.

### Boundaries of these helpers

The [executable cases](test_forms_tests.blood) follow LiveView 1.2's [form validation](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1271-L1293), [submitter selection](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/client_proxy.ex#L1294-L1324), [browser serialization](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1671-L1774) and [recovery](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L2173-L2238). They read well-formed, complete server fragments. They do not repair malformed HTML, run CSS or JavaScript, validate browser constraints, or model custom elements. Use `client.form` for deliberately forged fields or an individually targeted input. Use a `channels.Message` for custom wire data. Check command execution in a browser. Use upload helpers for file bytes. Keep browser tests for focus, debounce timing, native validation and actual reconnects.

## Scroll a paged stream

Use `client.scroll` with the stream’s component key. The helper reads the latest published [viewport bindings](STREAMS.md#page-a-large-snapshot) and the first or last displayed row, including after a move, retention limit, reset or reconnect. It sends the same `js` request as the stock [InfiniteScroll hook](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/hooks.ts#L78-L186). No server cursor enters the client.

```blood
let scroll = client.scroll("groups", .Later)?
let _ = client.reply(summary_event(mut board, scroll, "")?)?
let _ = client.reply(summary_event(mut board, scroll, "")?)?
```

The [Field log test](../../../examples/pulse/phoenix/window_tests.blood) replays one delayed request. Since the server has already advanced the edge, the second reply leaves the displayed rows unchanged. Calling `scroll` afresh uses the new edge.

- `.Later` sends the last row's ID with the bottom binding. `.Earlier` sends the first row's ID with the top binding. `.First` uses that same top binding and adds `_overran: true`.
- A missing component, ordinary stream, empty viewport or disconnected client cannot produce a valid message. An earlier or later edge may still have no more records. The server decides that from its own snapshot.
- Each call simulates a single callback. Test scroll positions, throttle timing and the actual overrun target in a browser. The [browser suite](../../../tests/pulse/phoenix.test.mjs) exercises ordinary Previous and Next forms with JavaScript disabled and checks scrolling over WebSocket and long polling.

## Exercise file uploads

Name the form and file input by HTML ID. Supply the file metadata and a unique browser entry number for each file in this batch. The [Field log test](../../../examples/pulse/phoenix/external_tests.blood) accepts a join before calling this code. Its `file_packet_test` helper passes the message to the application on the same peer and applies the reply to the client.

```blood
let file = pulse.File { name: "birds.txt", media: "text/plain", size: 5 }
let (upload, selection) = client.select_files("import", "sightings", [(11, file)])?
let _ = file_packet_test(mut board, mut client, selection, 1)?
let request = upload.preflight(client)?
let response = file_packet_test(mut board, mut client, request, 2, ["permit"])?
upload.accept(client, response)?
```

The [rendered picker](test_picker.blood) reads the current `phx-change`, `phx-target` and `data-phx-upload-ref`. The input’s `name` becomes the changed field and each file’s `path`. Hidden fields, metadata and unchanged text inputs travel with a form-level change. Supply `FormFill` as a fourth argument for unsent text edits. A connected form removes every text value with the same name as a file field, including hidden values. An ordinary multipart submission keeps those text values.

The [photo test](../../../examples/pulse/phoenix/photos_tests.blood) selects an image, applies the change reply and checks the preview with `client.has_element`. A native test can observe the [preview attributes](FILE_INPUT.md#preview-a-selected-image) and their removal. The [Chromium cases](../../../tests/pulse/phoenix.test.mjs) exercise image decoding and object URL cleanup in the stock hook.

To test a [drop area](FILE_SET.md#offer-a-file-drop-area), use `client.drop_files("import", "sightings-drop", [(11, file)])?`. Name the element declaring `phx-drop-target`. The reader resolves the current file input ID and applies the same form edits, file checks and details as `select_files`. It does not simulate dragging across descendants or applying CSS. The [Chromium test](../../../tests/pulse/phoenix.test.mjs) covers those client behaviors.

To test a [file admission policy](FILE_SET.md#validate-each-new-file), supply one `TestFileDetails` per file as the fifth argument to `select_files` or the fourth to `files`. Pass them in selection order. The same hints accompany the change and the [preflight](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js#L120-L130). Only the rendered change also supplies the input name as `path`.

```blood
let hints = phxview.TestFileDetails {
    relative_path: .Some("field/birds.txt"),
    last_modified: .Some(1741234567000),
    meta: .Some(std.json.Value.parse(r#"{"station":"coast"}"#)?),
}
let (upload, request) = client.select_files("import", "sightings", [(11, file)], phxview.FormFill {}, [hints])?
```

The [native tests](file_validation_tests.blood) check application errors, active entries and malformed or omitted metadata.

Apply the change reply **before** calling `preflight`. The picker must still belong to the form, refer to the same upload, and list every requested number as active and awaiting authorization. This catches a removed picker, a rejected batch and a duplicate preflight. Pass the currently pending entries together for a multiple input. `select_files` rejects empty files, multiple entries for a single input, disabled or ambiguous controls and submit buttons. The application still decides which file names, types, sizes and contents it accepts.

For a component upload, keep the form inside that component and point its change and submit bindings at the same owner. LiveView 1.2 resolves the destination more than once.

- [Selection](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1822-L1877) follows the current change command. A selector in the command can name a component even on a form without `phx-target`.
- [Authorization](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L2063-L2092) uses the change context for automatic uploads and the submit context for manual ones. A numeric context addresses the component directly. An element context needs a targeted form to include a component ID. A test that requests authorization before any submit binding exists uses the change context.
- [Progress](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L1806-L1819) checks the current form. A numeric `phx-target` sends progress to that component. A selector sends it to the form's enclosing component. Removing `phx-target` sends progress to the view. An absent or replaced picker raises `.OutOfSync`.

The [native checks](test_picker_owner_tests.blood) move the form after authorization. The [browser checks](../../../tests/pulse/phoenix.test.mjs) remove its target before authorization or before the provider confirms a PUT. The field log rejects both stale requests and keeps the previous list.

A complete preflight contains an entry for every selected file. A rejected preflight leaves the selection available for another attempt. Rejoining the client invalidates existing selections even if a component keeps its numeric ID. Removing the original change owner also invalidates the selection. The application must still authenticate the connection and enforce upload limits.

Choose the delivery path that the application granted.

- **File channel**. Pass `upload.join(client, 11)?` to the upload channel handler. Use `upload.send_chunks(client, 11, b"Finch", deliver)?` to send a complete file in the negotiated chunk size. The callback receives one binary `channels.Message` at a time. The helper returns the number sent and stops on a callback error. Earlier deliveries remain with the server. Use `upload.chunk(client, 11, bytes)?` for a single chunk or a partial upload.
- **Application uploader**. Read `let (name, data) = upload.provider(client, 11)?`. Complete and verify the upload through the application's own destination. The named uploader has no binary upload channel.

In both cases, deliver `upload.progress(client, 11)?` on the parent channel after completion and submit with `client.submit_form("import")?`. Pass a percentage as the third argument to report intermediate progress. Only the server can verify that the bytes arrived.

Use `client.files("sightings", [(11, file)], "upload")?` and `upload.change(...)` to name the upload and target explicitly in lower-level tests. Supply browser timestamps, directory paths and custom metadata with `TestFileDetails`. Use explicit `channels.Message` values for malformed requests.

The [rendered selection tests](test_picker_tests.blood) and [low-level upload cases](test_upload_tests.blood) exercise [LiveView 1.2's form selection](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L1323-L1370), [file metadata](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_uploader.js#L46-L66), [active references](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js#L9-L29) and [preflight](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/upload_entry.js#L120-L130).

To simulate an uploader failure, send `upload.client_error(client, 11, "rejected")?` on the parent. The default reason is `"failed"`. The test helper validates the grant and resolves the current form target. The server's [progress event](FILE_SET.md#handle-one-progress-event) identifies the failed file without returning arbitrary browser text. The client report itself leaves the grants in place. Deliver it to the application and check cancellation and resource cleanup, as in the [external upload test](../../../examples/pulse/phoenix/external_tests.blood).

### Upload a file in steps

After applying the preflight reply, accepting the grant and joining the file channel, use `upload.transfer` to exercise [LiveViewTest.render_upload](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/live_view_test.ex#L2086-L2130) style percentage steps with real bytes. The cursor borrows the selection and one complete body. Identify the file by its browser number, so identical filenames stay distinct. Each step sends one or more binary chunks through your callback and returns a progress message for the parent. Apply the parent's reply before checking the markup.

```blood
let file = upload.transfer(11, b"Finch")?
let partial = file.advance(client, 25, { message =>
    let _ = input.chunk(wire, 9, message, 4)?
})?
assert file.sent() == 2 && file.percent() == 40
input.progress(wire, 9, partial, 5)?
let done = file.finish(client, { message =>
    let _ = input.chunk(wire, 9, message, 6)?
})?
input.progress(wire, 9, done, 7)?
assert file.sent() == 5 && file.percent() == 100
```

A step adds to the last completed percentage. For a 100-byte file, advance by 49 and then by 51 to finish. As in [LiveView's byte boundaries](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/test/upload_client.ex#L153-L202), the requested endpoint rounds up to a whole byte. Progress reports the percentage those bytes cover, rounded down. Use `finish` for the remaining bytes after rounding. Zero, a step past 100 or a second finish returns `.InvalidMessage`. External grants require the provider workflow.

Each successful send advances the byte offset. Return an error only for a chunk you know the receiver refused. Retry the same step on the same cursor to skip all previously accepted chunks. The reported percentage stays at the previous completed step until the retry succeeds. A nested attempt to advance the same cursor from inside its callback returns `.Occupied`. If the receiver might have stored the failed chunk, stop and reconcile with the server. Retrying an unconfirmed delivery can duplicate data. A progress reply failure happens after chunk delivery and requires separate handling.

Each step checks the selection's generation and component. For a rendered picker it also checks that this exact entry is active, preflighted and unfinished. A removed or cancelled entry returns `.OutOfSync` before the callback runs. With low-level `client.files` the server must enforce cancellation. The [cursor tests](test_transfer_tests.blood) cover re-entry after a refused chunk, tiny files and cancelling one of two entries. The [field log tests](../../../examples/pulse/phoenix/import_transfer_tests.blood) drive progress through the parent, cancel a partial import and submit both an in-memory and a streaming transfer.

## Check the result

- [`render()`](#compare-the-received-markup) returns a complete snapshot. Pass a key for one subtree, or use `render_element(query)` to copy a single matched element.
- `keys()` lists active regions in display order. `id(key)` returns a component ID, and `title()` returns the current page title.
- `parent(key)` returns the direct parent in a [nested component tree](TREE.md). It returns `.None` for top-level or missing keys. Check `id(key)` to distinguish them. For these trees `keys()` lists parents before descendants and `markup(key)` excludes child components.
- `markup(key)` borrows the text of an ordinary region. It excludes the outer wrapper. Received markup always stays plain text.
- `row(key, row_key)` borrows the body of one displayed row. `stream(key)` returns an independent `pulse.Stream<str>` snapshot. Use `keys()`, `len()` and `get(row_key)` to check the current rows. The [stream model](test_rows.blood) handles insertion, replacement, update-only edits, moves, deletion, both retention directions and reset.
- Inspect [response effects](test_effects_tests.blood) across joins, replies and private pushes, or inspect the individual packets as JSON.

This helper models messages emitted by this adapter. It does not run application callbacks for you, invent an authenticated identity, schedule work, assign channel generations, evaluate JavaScript or parse application markup into a DOM. Use the [browser suite](../../../tests/pulse/phoenix.test.mjs) for focus, history, forms in a real browser, upload channels and reconnect timing. See the [adapter tests](test_client_tests.blood) for small isolated examples.
