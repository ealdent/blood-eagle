# Nested and sticky LiveViews

Use a component when it shares its parent's lifetime and revision. A nested LiveView owns a separate channel, a fresh component ID space and its own session. Its events can update a control while the parent changes list order, filters results or holds an unrelated draft.

[Field conditions](../../../examples/pulse/phoenix/weather.blood) is a working application. Open `/survey` in [Field log](../../../examples/pulse/phoenix/README.md) to attach the panel. The stock client finds the child through `data-phx-parent-id` and joins its `lv:<child-id>` channel on the parent's transport.

## Keep two renders

Mount a `pulse.Session` for the child and give it a separate projection. Use unique DOM IDs throughout the page, including region wrappers. Issue an opaque ticket specifically for the child. Keep it distinct from the parent's ticket and the request-forgery token.

```blood
let gate = phxview.Child.new(parent_id, child_id, ticket)?
let state = pulse.Session.mount<Weather>(move data, { weather => weather_frame(weather)? })?
let wire = phxview.Projection.mount(child_id, state)?
parent_frame.add("station", gate.placeholder(connected)?)?
```

Use the same `connected` setting for the placeholder and the [HTTP seed](child_seed.blood). With `false`, the placeholder and seed omit the child ticket. With `true`, pass the parent ticket to the document renderer. Include a real submission route if the form should work without scripting.

```blood
let panel = gate.seed("station", wire, state, connected)?
let token = if connected { parent_ticket.clone() } else { "" }
let document = parent_wire.document_seeded(parent_session, [], [panel], token)?
```

The second argument contains any [stream batches](STREAMS.md). The third contains the current child seeds. Each seed must name its own region in the same parent and match its exact placeholder. The renderer checks the parent and child revisions at their respective render steps. Generate the seeds and render the parent during the same owner visit. The renderer rejects duplicate seeded regions, duplicate child roots and conflicts with parent wrappers and supplied stream row prefixes. Keep all other page IDs unique, including IDs inside application HTML.

A connected parent sends just the empty mount point. The child sends its own current form on its channel. A full page includes the current form without advancing the parent revision. The [browser cases](../../../tests/pulse/phoenix.test.mjs) check both paths against the stock client, including a page deployed with JavaScript when the browser has scripting disabled.

For simple cases, `gate.document(wire, state, connected)?` returns the full panel directly. Storing that markup in the parent also sends it with parent joins. Refresh it before each full page response if the child changed independently.

## Keep generated IDs distinct

A region named `book` in a root named `catalog-shelf` renders the wrapper ID `catalog-shelf-book`. A parent named `catalog` with a region named `shelf-book` would produce that exact same ID. The [seed checks](identity.blood) reject this document before it reaches a browser. They also compare siblings, in either order. Related names with distinct generated IDs remain valid.

A seed keeps the current region keys long enough to compare the wrappers. The owner’s session and projection need no additional index. A stream reserves its container ID and its hyphenated row prefix, including for later insertions. Keep those names separate from child root and region IDs.

The checks apply to the generated wrappers and stream namespaces in the supplied seeds. Applications still own IDs inside their component markup. Reserve disjoint root prefixes in designs where a connected child or parent may add arbitrary regions after the document is rendered. See the [parent and sibling tests](identity_tests.blood).

## Stream rows owned by a child

Pass an optional final slice of `StreamBatch` seeds to `child.document` or `child.seed` for the initial HTTP response. Match each stream's root to the child's ID. Parent and sibling streams must use distinct container and row ID prefixes. Use a fresh seed when a child joins or reconnects.

```blood
let list = stream.seed(rows, draw)?
let payload = child.join_stream_payload(peer, parent, message, wire, session, [list], authorize)?
channels.Join { accept: true, response: move payload }
```

`child.join_with_streams` returns the editable JSON equivalent. Append an optional slice of [hook events](PUSH.md#initialize-hooks-in-the-join) after `authorize` to initialize this child. Rejected credentials, an invalid seed or invalid event data leave the previous membership unchanged. A later `wire.push_with_streams` to that child updates only its own rows and revision. See the [child stream tests](child_stream_tests.blood) and [typed row adapter](STREAMS.md#from-typed-rows).

## Route the ordinary nested view

1. Authenticate the parent first. Keep the child gate, session and projection inside the parent owner. The [application handler](../../../examples/pulse/phoenix/channel.blood) enters this owner with `Owners.handle`, which verifies the connection still has the parent membership. A topic name or ticket alone cannot establish that membership.
2. Route a nested `phx_join` to `gate.join_payload(peer, parent_id, message, wire, state, authorize)`. The server supplies the verified parent ID. Validate the child connect parameters in `authorize`. The gate verifies the exact topic and ticket and returns the encoded join response. Use `gate.join` for editable JSON. A child cannot supply its own navigation URL. The gate accepts one connected peer at a time.
3. For subsequent messages on that membership call `gate.read(peer, parent_id, message, wire)`. It decodes events and component retirement acknowledgements using the child's IDs. Validate application input and authorize each action, dispatch through the child session and return `wire.reply(state, patch)`. Child dispatch leaves the parent revision alone.
4. On either parent or child leave, call `gate.leave(peer, topic)` before releasing the parent membership. Late leaves from a previous connection cannot release a replacement. If the parent stops rendering the child, remove its gate and session from the active owner.

A leave that races a busy HTTP visit may detach the peer before application cleanup can run. A replacement on a single-peer owner can call `gate.reset()` in the authorized preparation stage of `Owners.join_with`. This clears any stale membership before rendering the reconnect response. The child session keeps its committed data.

## Keep a panel across live navigation

Pass `.Sticky` to `phxview.Child.new(parent_id, child_id, ticket, .Sticky)`. Render the same child ID and ticket on each destination under the same authorized root. This sets `data-phx-sticky` instead of `data-phx-parent-id`. LiveSocket keeps the existing element and channel when the main view is replaced. The child still owns its own revision. Navigation stays with the main view.

A sticky channel can reconnect **before** the main channel. We observed this after going to Summary and dropping the WebSocket. The earlier socket channel rejoined first. Assuming a main membership was already present rejected a legitimate join and forced a retry.

The [survey](../../../examples/pulse/phoenix/weather.blood) handles that ordering explicitly.

1. Authenticate the socket and locate the owner's private log using the server's connection identity. Only a view configured as sticky can use independent admission. The gate checks the topic, server-supplied root ID, exact sticky flag, ticket and application parameter policy. Validate the request-forgery token there.
2. A committed child can hold a return address before the main channel rejoins. Require an active main membership for every edit and delivered message. The example checks `Owners.handle` before `gate.read` or the private update handler. Rejoining a panel alone gives no write access.
3. Call `gate.leave(peer, topic)` for each channel leave. A sticky gate ignores the main leave. Its own leave may arrive after the main membership has gone, so look it up by the authenticated owner and check the bound peer. Release any associated subscriptions then.
4. Preserve the sticky binding when the same peer replaces its main view. Before accepting a different peer on a single-peer owner, clear the previous gate with `gate.reset()` and release old subscriptions.

The sticky panel cannot migrate across owners or different root identities. Complete document navigation creates a new DOM and fresh memberships.

## Test a child mount

After joining a parent, `parent.children()?` lists the direct nested and sticky mount points. Use `parent.open_child(id, params)?` to read the latest ticket, build a request and create an independent native client. Pass that request to the same gate used in the channel handler. The [child testing guide](TESTING.md#join-a-rendered-child) follows a form submission using the real weather panel.

## File events

Pass `true` as the final argument to `gate.read` to opt into file metadata for a child. The gate checks the membership and resolves a target using the child's projection. A [FileSet](FILE_SET.md) can bind the resulting selection to a component in that child. The application must still route the separate upload channels to the right child, authorize each request, and cancel unfinished transfers on leave. The [native test](sticky_tests.blood) covers child selection and cancellation. The [end-to-end upload example](../../../examples/pulse/phoenix/file_events.blood) lives in a main view.

## References

The wire and lifecycle rules follow [LiveView 1.2.0 view](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts), [LiveSocket](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/live_socket.ts) and [DOM patcher](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom_patch.ts). The [browser tests](../../../tests/pulse/phoenix.test.mjs) exercise native submission, filtering, DOM identity, channel reuse, observer updates, history, reconnect and reload.
