# Nested LiveView components

A [Pulse component tree](../TREES.md) can render each node as a separate top-level region, or place each child inside its parent in the DOM. Choose `phxview.TreeProjection` for the nested layout. A group and its children then share a wrapper subtree in both the HTTP document and the connected page. Each visible node still has its own component ID and independent event target.

A tree shares one owner, one revision and one LiveView channel. Use [nested LiveViews](CHILDREN.md) for a separate channel, lifetime or authorization decision. Use [`Projection`](README.md) for adjacent regions. Both layouts support one-shot streams and several collections on the same page.

## Open the page

The renderer must call `tree.render` into an empty frame. Each component supplies its own sealed body. Its children's wrappers follow that body, beneath the same element. The body should contain complete elements. A form around one component's controls closes before any child components begin.

```blood
let page = pulse.Session.mount<pulse.ComponentTree<str, u64>>(move model, { current =>
    let frame = pulse.Frame.new()
    current.render(mut frame)?
    frame
})?
let wire = phxview.TreeProjection.mount("survey", page)?
let html = wire.document(page, token)?
```

Use `wire.fragment(page, token)?` in an enclosing strict HTML layout. Omit the opaque application token for a script-free document. A connected join still has to authenticate the request and authorize the destination. Use `wire.join_payload(page, title)?` for an accepted channel reply or `wire.join(page, title)?` for an editable JSON value. The optional replacement path and fresh hook events follow the same contract as [ordinary joins](README.md#connecting-a-page).

## Route and update

`wire.read(message, origin)?` resolves an active component ID to the current region key. For the [field index](../../../examples/pulse/phoenix/outline_view.blood), the form must target that same key and include the current record revision and request-forgery token. The server looks up any children itself.

```blood
let reply = page.dispatch_leaf_with(page.version(), key, { name, old =>
    pulse.Component.rendered<u64>(old + 1, { count =>
        pulse.rendered"<output>$name $count</output>"?
    })?
}, { proposed, patch => wire.reply_payload(proposed, patch)? })?
```

Use `dispatch_leaves_with` for a group of independent changes, or `dispatch_with` and [`plan_event`](../TREES.md#route-an-event) for a move, expansion or collapse. Keep the same state lease across dispatch and encoding. `wire.push` supplies an unsolicited same-view diff for a private server event. `wire.advance_detached` updates an inactive owner when the following response will be a complete document or join.

For direct [component actions](../COMPONENTS.md), call `wire.handle_leaf`. A timer or private inbox can address currently mounted IDs with `wire.send_leaf_update` or `wire.send_leaf_updates`. These three operations restrict the change to existing leaves. They skip scanning the rest of the tree when the body stays plain or keeps tracked fields. No application callback runs for a removed ID. See the [event tests](tree_event_tests.blood).

A failed event handler or encoder in the staged operation leaves both the session and projection unchanged. A removed and later remounted key receives a fresh ID. A move between parents keeps the ID and local state even when the order of the rendered regions stays the same.

## Route events that can change the hierarchy

Use `wire.handle_node` for an event that can create or remove descendants. It accepts a channel message, origin, component handler, level loader and expansion callback. The handler returns `component_reply` with a sealed component and optional JSON answer, just as for `handle_leaf`. An administrative client acknowledgement runs no component code. A root-level event or navigation belongs in the page handler.

```blood
let result = wire.handle_node(mut page, packet, origin, { input, label, count =>
    if input.name != "toggle" { fail phxview.Error.InvalidMessage }
    phxview.component_reply(tree_item(label, 1 - count)?)
}, tree_items, tree_rows)?
let response = move result.output
let removed = move result.lifecycle.removed
```

The [channel example](tree_action_tests.blood) shows how to use the [cleanup report](../TREES.md#receive-a-reply-and-a-cleanup-report) after a successful event. A delayed server result uses `wire.push_node(mut page, cid, input, handle, load, expand)`. The callback returns a component with `.answer(())` and any commands. The output is a `channels.Push`. If a component disappeared and returned under the same key, the original ID fails before any component callback. Verify the membership generation, task identity and authorization in the receiving owner before calling this method.

### Change a branch from a server message

Call `tree.send_node_assign(mut page, cid, move input, load, expand)?` when a new input can change the descendants of a mounted component. It resolves the captured component ID, calls [the loader for that branch](../TREES.md#supply-a-new-input-to-one-branch) and encodes the resulting push. Send `result.output` to the same authorized membership and apply cleanup using `result.lifecycle`. An obsolete ID fails before loading. The same method works with `Projection` for adjacent regions.

For a batch of inputs that keep every addressed leaf terminal, use [`send_leaf_assigns`](PUSH.md#send-new-assigns). The [native client cases](branch_assign_tests.blood) cover a changed subtree, rejected navigation, the retirement of a child ID and a later remount.

### Hand one component form to HTTP

A nested form can use the [same HTTP handoff](README.md#submit-an-existing-form-to-http) as adjacent regions. Validate the submitted form, its current component and the caller first. Pass the component key containing the form itself, including when an associated button lives in a separate toolbar.

```blood
let events = phxview.FormEvents { submit: "confirm", target_id: "desk-order" }
let reply = tree.trigger_action(page, "order", events, { binding =>
    let attrs = binding.attributes()?
    order_form(order, attrs)?
})?
```

Return the reply directly. The callback renders the same component body with the trigger set. The projection checks the current revision, hierarchy and body budget. It sends a single body change and keeps the component wrapper and its child references. The authoritative page and its revision stay unchanged, so the next join has no trigger. Do not follow this reply with another partial update on that connection.

If your template already declares the submit event and the target, interpolate `binding.trigger_attributes()?` on the form to add only the one-time marker. Keep those static attributes consistent with the events you supply here. An ordinary binding returns no marker. Use `binding.attributes()?` to generate the entire set of attributes.

The [LiveSocket client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom_patch.ts#L607-L630) forwards the named submitter only inside the patched subtree. Place an external button inside the form's component or one of its descendants. Unrelated branches can supply ordinary associated fields. The HTTP handler must verify the fields again. Use [`follow_trigger_action`](TESTING.md#follow-a-validated-form-to-http) to inspect the request before sending it to your handler in a native test.

See the [nested handoff tests](tree_trigger_action_tests.blood) and [group sheet](../../../examples/pulse/phoenix/outline_sheet.blood) for a printable group with a script-free path. The [toolbar comparison](../../../bench/replay/SHEET.md) shows the cost of the additional action and when tracking individual buttons saves bytes.

## What travels

The projection retains one depth byte per component in display order in addition to the ordinary ID and field indexes. The ordered keys and depths describe the entire forest. The browser receives a keyed list of root IDs. Each component carries its body and a separate list of immediate child IDs. Body-only replies use the same sparse format as a flat page.

What travels on a structural edit depends on the roots.

- If the same component remains the sole root, a change confined to one subtree sends just the edited components and child lists. For example, reversing the field index’s other sightings sends just their group. When two branches change, the reply also includes their shared root. LiveSocket [patches the existing parent](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L882-L912) and [renders its subtree](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L369-L378) from the merged component table. A child with the same body and immediate children can move to a different parent with only a reference from the destination.
- For a different top-level order, multiple roots or an empty tree, the response supplies the complete current ID relationships. Each moving component is present so LiveSocket can [render it in its new location](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L531-L574) during a full view patch.

Only edited or newly mounted nodes need their body data. For a channel, `reply_payload` and `push` use a [direct writer](tree_delta.blood) that reads those bodies from the sealed frame. The editable `reply` builds a JSON value with the same content. Both paths validate the batch before changing the active projection. Changing between a plain body and tracked fields also replaces the wrapper because the child slot moves.

On a join or structural edit, a complete component can supply its exact static fragments to later matching components. A [positive component reference](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L216-L243) points into the same reply. The other groups specify their own keys, changed field values and complete child lists. The comparison checks all literal text at matching field boundaries. References point only to complete entries, so nesting cannot create a reference chain.

The projection remembers one complete component at each depth while building the message. It compares a new component with the most recent complete one at the same depth, then the most recent complete one at any depth when different. The search costs at most two comparisons, including when a whole subtree appears between siblings. This temporary table holds only indexes and uses the tree's existing 64-level bound. [Native tests](tree_sources_tests.blood) repeat an expansion after the original sources have retired. The [join comparison](../../../bench/replay/SHARING.md) measures the cost of alternating group and child templates with three and forty sightings.

A new group can borrow the enclosing template even when its neighbor has an ordinary field where this group has a [keyed list](../KEYED.md). For example, grouping by star recreates one group with a single sighting and one group with several. Both use the same form. Only the larger group needs a toolbar. Its reply includes the full button list and a reference to the first group's template. Reversing the group then uses the larger group's own row history. [Native tests](shared_repeated_tests.blood) cover equal text with different keys, matched lists and empty groups.

The adapter checks display order and limits the browser tree to 64 levels. Its component table stays shallow on the wire. The application controls node, body and field limits through the tree and frame. Keep unrelated scripts, application IDs and nested LiveView roots outside these wrappers.

In [native tests](tree_projection_tests.blood), `client.keys()` follows display order, `client.parent(key)` reports the direct parent, and `client.markup(key)` returns just the component body. The [structural tests](tree_scope_tests.blood) check reordered leaves, moves between parents, subtree removal and the rejection of unresolved, repeated and unreachable IDs without publishing a partial update. A [permutation test](tree_move_tests.blood) compares every move between thirty four-node layouts to the authoritative tree while keeping all four bodies constant. The [Chromium tests](../../../tests/pulse/phoenix-outline.mjs) also inspect the actual DOM after regrouping, reload and reconnect.

## Put a collection inside a branch

A [LiveView stream](STREAMS.md) occupies the plain body of one node. The component ID still identifies the whole node. Stream rows have a separate, document-wide ID prefix. The rows travel only in a seed or update batch. Keep the authorized source data in the application so every HTTP request and rejoin can reconstruct the list.

```blood
let feed = phxview.Stream.new("survey", "records", "results")?
// In the level loader for the "records" node
let node = pulse.Component.render<u64>(0, { _ => feed.placeholder() })
let seed = feed.batch()
seed.insert("gull", html.strict"<span>Gull</span>"?)?
let document = wire.document_with_streams(page, [seed.clone()], ticket)?
let joined = wire.join_stream_payload(page, [seed], "Survey")?
```

- For a separate LiveView child in a different part of the same tree, supply its [child seed](CHILDREN.md) to `document_seeded(page, streams, children, ticket)` or `fragment_seeded`. The HTTP page includes the child content. The connected parent join includes only its placeholder.
- For one-shot row operations, `stream_payload` returns an event reply and `stream_push` returns a private diff. Neither changes the tree or its revision. `stream_reply` and `join_with_streams` return editable JSON values.
- To change components and rows together, call `reply_stream_payload(page, patch, batches)`, `reply_with_streams` or `push_with_streams` from the transaction encoder. `pushes(page, patch, batches)` can also deliver a history change. All component bodies and stream placeholders must match the proposed page before it commits.
- Supply append-only seed rows when introducing or replacing a placeholder. A row operation on the previous list cannot initialize a fresh component. LiveView [discards a stream's rendered rows after applying a batch](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L499-L512). When moving a list between parents, send a reset batch with its current rows so reconstruction does not depend on the old DOM element.

The [nested stream tests](tree_stream_tests.blood) cover the HTTP layout, child placeholders, missing targets, a combined move and reset, history, pruning and retry after an invalid seed.

## Measure the layout

Run `blood bench examples/pulse/phoenix -k forest_ --samples 7 --min-ms 25 --json` for the [45-component fixture](../../../examples/pulse/phoenix/layout_bench.blood). It uses four branches with ten buttons each and one heading. The structural case alternately removes and restores ten children. The other layout cases keep all 45 visible. The separate assign benchmark changes forty labels beneath one parent. Mounting the page and both projections is outside each loop.

A local Blood 0.0.25 run measured these allocations per operation. Heap bytes are rounded where the changing counter or component IDs change the encoded size.

| Operation | Adjacent allocations | Adjacent bytes | Nested allocations | Nested bytes |
|---|---:|---:|---:|---:|
| Render HTTP document | 1 | 4,104 | 1 | 4,104 |
| Render HTTP document with a long root ID | 3 | 5,929 | 3 | 5,929 |
| Encode join | 1 | 5,746 | 1 | 6,284 |
| Edit and reply for one leaf | 5 | ≈464 | 5 | ≈458 |
| Push to one active leaf ID | 5 | 456 | 5 | 456 |
| Collapse or restore one branch | 128.5 | ≈42,675 | 76.5 | ≈32,776 |

Building an editable JSON object for every nested structural response initially took 335 allocations and 97,712 bytes. Writing the checked components directly to the channel buffer brought it to 99 allocations and about 44,244 bytes. Reserving the known number of rows per level and frame, then moving updated assigns from the loader batch, reduced it further. The fractional counts average two different edits, removing and restoring the same ten members.

Long IDs expose a different cost. With a root ID longer than the inline string storage, copying the ID for every nested wrapper used 48 allocations and 9,169 bytes. Reusing two attribute buffers for the entire traversal brought that down to the three allocations in the table. The [identity test](tree_identity_tests.blood) checks an exact document with long and short keys in the same subtree.

A generic tree reply still compares the current order and depths. An addressed leaf update can skip that walk. Shared host load prevents a reliable timing comparison.
