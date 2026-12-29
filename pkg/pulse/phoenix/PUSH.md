# Server-initiated diffs

Use `Projection.push(session, patch)?` when a server event changes a connected LiveView without a matching browser request. It checks the revision and reads the same sealed frame as `Projection.reply`. It returns a private `channels.Push` whose event is `diff`. LiveSocket consumes that message directly.

```blood
let patch = session.dispatch(version, handler)?
let update = projection.push(session, patch)?
channels.Action { pushes: [move update] }
```

A push advances the same projection revision as a reply. Use the patch exactly once. The single-packet `push` and `push_with_streams` reject history and redirect commands before altering the projection. Use `pushes` for a navigation batch. If an application commits an update but cannot deliver it, recover from authoritative state on the next full join.

## Initialize hooks in the join

When the server already knows what an application hook needs, it can include that value in the accepted join. A hook that registers a listener for `"field:count"` in `mounted()` receives the count after the initial DOM patch. The browser does not need to send a follow-up event.

```blood
let events = [pulse.Command.event("field:count", session.state().items.len())]
let response = projection.join_payload(session, title, "", events)?
channels.Join { accept: true, response: move response }
```

The final argument of `join`, `encode_join`, `join_payload` and their stream variants accepts a slice of event, announcement and focus commands. Use the existing title and local replacement URL arguments for those values. A misplaced title, navigation command or invalid event value fails with `.InvalidCommand`. [Child joins](CHILDREN.md#stream-rows-owned-by-a-child) take the same argument after the authorization callback.

The [stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L563-L589) mounts hooks before dispatching ordinary join events. A `.Before` event can reach a previously installed window listener, but a new hook has yet to mount. Scope shared event names with an application identifier if several hooks could receive them.

Each call builds a fresh response. The session remembers no events between joins. Send current data again during reconnect when the client needs it. Use the authorized application state to decide which initial effects should run only once. A lost acknowledgement never proves the original event was delivered.

## Notify hooks before and after a patch

Use a pair of events when an interaction depends on both versions of the page. For example a persistent hook can record a nearby keyboard target before a row leaves and focus that target after the change. The same commands work in replies and unsolicited diffs.

```blood
let patch = session.dispatch(version, remove_row)?
patch.commands.push(pulse.Command.event("field:removing", "bird-2", .Before))
patch.commands.push(pulse.Command.event("field:removed", "bird-2"))
let reply = projection.reply(session, patch)?
```

LiveView 1.2 [marks early events](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/utils.ex#L265-L285) with a third item set to `true`. The stock [browser client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts#L370-L403) splits events into two groups. Events flagged `.Before` reach the existing hooks first. Ordinary events reach hooks after the patch. Order is stable inside each group. A removed hook cannot receive the second event, so attach both handlers to an element that stays mounted. Rejoining the page rebuilds the current frame without replaying either event.

The [field log hook](../../../examples/pulse/phoenix/log.js) uses the browser's next animation frame for focus changes to let LiveSocket finish restoring the form's submitter.

## Navigate from a server event

The main view can change browser history from a timer, worker completion or private inbox with no pending browser request. Authorize the destination and build the new page state first. The stock client applies the history command directly, so there is no second `live_patch` request to update the model.

```blood
let target = pulse.Command.navigate("/orders/paid", .Replace)?
let patch = session.dispatch(version, show_paid)?
patch.commands.push(move target)
let packets = projection.pushes(session, patch)?
channels.Action { pushes: move packets }
```

Use a fresh revision when adding commands. The optional fourth argument accepts a slice of stream batches. Deliver every packet in order to the same main membership. `pushes` validates the entire change before advancing the projection and rejects multiple navigation commands. It emits a bare `live_patch` before the diff, skipping an empty diff. A `.Redirect` command flushes pending client events before `redirect`. The departing view's HTML is discarded, so rejoin before sending any further changes.

A [nested component tree](TREE.md) can change its visible branch and URL in the same revision. Use `tree.pushes` as the encoder for a session transition. The application has already authorized the new route and resolved the branch's key from its current membership.

```blood
let commands: Vec<pulse.Command> = [pulse.Command.navigate("/survey?west=closed", .Replace)?]
let update = page.assign_node(page.version(), closed, load, expand,
    { next, patch => tree.pushes(next, patch)? }, move commands)?
let action = channels.Action { pushes: move update.output }
```

[The native tests](tree_push_tests.blood) check branch removal, a later remount, leaf-only updates, rejection of a second navigation and event delivery before a document redirect. After a redirect, discard the departing membership and let any future join request the current tree.

For a standalone command, return one private push. All destinations must be local paths. Every destination still needs its normal route and authorization checks.

| Command | Browser behavior |
| --- | --- |
| `push_patch(path, .Push)?` | Keep the active view and add a history entry |
| `push_patch(path, .Replace)?` | Keep the active view and correct the current entry |
| `push_navigate(path, .Push)?` | Replace the main view and join the destination in the same live session |
| `push_redirect(path)?` | Request an HTTP document |
| `flash.push(ticket, notice, path, now_ms, .Replace)?` | Navigate with a one-use receipt. Pass `.Redirect` for HTTP |

`TestClient.pushes(packets.view_of())?` applies each diff through the channel codec and returns the optional destination, history mode and flash receipt. The [survey example](../../../examples/pulse/phoenix/survey_control.blood) and [browser tests](../../../tests/pulse/phoenix.test.mjs) exercise real history traversal, view replacement, reconnect and HTTP navigation over both transports. Packet order follows the [LiveView 1.2.0 channel](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/channel.ex) and [browser handlers](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/view.ts).

## Send from another worker

The optional [publisher](../../channels/publisher/README.md) accepts private messages from HTTP handlers or other application tasks. The [observer example](../../../examples/pulse/phoenix/observer.blood) uses an ordinary form to update a nested LiveView in another tab.

1. Capture `bus.target(peer, message)` in an authorized callback on the destination channel. The target identifies the particular local membership generation. Retain it in the owning application state. Never accept a serialized target from a browser.
2. Verify the HTTP caller's identity and application permissions. Check the requested revision. Copy the target, release the state lease, then call `bus.info(target, event)`. The publisher bounds both message count and bytes. An accepted submission only confirms admission to this queue.
3. The socket owner rechecks the destination before calling `channels.Inbox.handle_info`. Recheck the application's own membership, event type, payload and expected revision in that callback. Dispatch against the current state and return a private action with `projection.push` or `projection.send_update`. Do not expose the inbox entry point as a browser event.
4. Clear the old address on leave. Capture a new one after a reconnect. Closing or replacing the connection can invalidate an enqueued event. For durable workflows, persist the intent independently and reconcile the view with the authoritative result.

The [stock browser tests](../../../tests/pulse/phoenix.test.mjs) cover WebSocket and long polling. They also verify that a rejected submission cannot overwrite a later revision.

### Answer a worker or accept a cast

Use the [private adapter](inbox.blood) only inside server callbacks. Resolve the owner from the authorized identity and use `Owners.handle` with the delivering peer. The hub checks the membership generation. The owner checks revocation, expiry and the peer. The projection checks the topic, revision and message shape. Still validate the application event, inputs and preconditions. An event name alone cannot prove that it came from another server task.

For a question, call [`bus.call`](../../channels/publisher/README.md#request-a-channel-result) from an **independent worker**. Release the session lease first. The worker waits for the owner to answer, so calling it on the socket owner would block delivery. In the `channels.Calls.handle_call` callback, pass the publisher's configured `response_bytes` and return the successful answer. This example uses a counter with a numeric state and a `render_count` function that renders its frame.

```blood
let answer = owners.handle(identity, peer, now, { mut state =>
    state.wire.handle_call(mut state.page, packet, response_bytes, { input, n, _ =>
        if input.event == "read" {
            return phxview.Call<u64>.Reply(std.json.Value.from_u64(n))
        }
        if input.event != "increment" { fail phxview.Error.InvalidMessage }
        let change = pulse.Transition.render<u64>(n + 1, render_count)?
        phxview.Call<u64>.Update { value: std.json.Value.from_u64(n), change }
    })?
}) ?? return .None
.Some(move answer)
```

A read returns privately to the worker and leaves both revisions unchanged. A successful update sends the prior count to the worker and only the new render and its commands to the browser. The helper counts the serialized answer, including JSON escaping, before installing a change. An oversized answer fails with `channels.CallError.TooLarge`. Mapping a failure to `.None` in the service tells the publisher that the call was unhandled. Never set a browser reply on the returned action.

For one-way work use `bus.cast` and `channels.Inbox.handle_cast`, or `bus.info` and `channels.Inbox.handle_info`. The same `wire.notify(mut page, packet, handler)` accepts either private callback. Return `.None` to ignore it or `.Some(change)` to send a batch of private pushes. A history command precedes its diff. A failed encoding leaves both revisions unchanged.

A successful checkout protects a running callback through an idle sweep. Revocation during that checkout returns `Busy`. A concurrent leave detaches the peer immediately, but the running edit can still finish. A worker timeout or failed network delivery cannot undo that edit. Rejoin from authoritative state. A failure returned through the owner callback does not renew the idle deadline. Collect expired values once for cleanup, and never use a retired target for a replacement session.

See the [channel round trip](inbox_hub_tests.blood) for read, update, cast, rejoin and revocation. The [owner tests](inbox_owner_tests.blood) also cover concurrent leave, failed replies and idle collection. Run `blood test pkg/pulse -k "private actions" --engine native --all-errors`.

## Update one component

Use `Projection.send_update` when a private message should change one mounted component and its part of the model. This is the Blood path for [addressing a LiveComponent](https://hexdocs.pm/phoenix_live_view/1.2.0/Phoenix.LiveView.html#send_update/3). The owner receives the message and calls the helper under its existing state lease.

```blood
let cid = projection.id("conditions") ?? fail pulse.Error.MissingKey
let update = projection.send_update(mut session, cid, { key, current =>
    if key != "conditions" { fail pulse.Error.InvalidPatch }
    weather_cell(current, expected, sky)?
})?
channels.Action { pushes: [move update] }
```

The [example renderer](../../../examples/pulse/phoenix/weather.blood) validates the value and expected weather revision. It returns a `pulse.Component<Weather>` containing the proposed state and one sealed body. The helper checks the current projection revision and active component ID before calling it. The [session preview](../prepared.blood) temporarily installs those values while encoding the diff. If preparation or encoding fails, the prior state, body and projection revision survive. Successful encoding commits once and returns a `channels.Push`. An optional fourth argument accepts a vector of one-shot commands. Use the navigation APIs separately.

This helper requires a component whose entire output is one existing keyed region. Updates to other bodies or key order need a normal session transition. Avoid irreversible operations in the renderer. A successful call has committed before the transport attempts to deliver anything.

### Address a stateful child

For a [component page](../README.md#dispatching-one-independent-child), use `send_child_update`. It passes the resolved key, the value assigned by the parent and this child's current state. For example, a station can keep its own count while its name comes from the surrounding survey.

```blood
let cid = projection.id("north") ?? fail pulse.Error.MissingKey
let packet = projection.send_child_update(mut session, cid, { key, site, count =>
    if key != "north" { fail pulse.Error.InvalidPatch }
    pulse.Component.rendered<u64>(count + 1, { n => pulse.rendered"<p>$site $n</p>"? })?
}, [pulse.Command.announce("North count updated")])?
```

The projection verifies the numeric ID and the session checks that this region belongs to a mounted stateful child. A plain heading or another page-owned region cannot receive this update. Failure to build the diff rolls the change back. The parent, other children and their renders stay in place. Reconcile through the parent when the assign itself must change.

### Refresh one leaf

Use `projection.send_leaf_update(mut session, cid, update, commands)?` when the session holds a [recursive component tree](../TREES.md). The callback receives the resolved key, assign and local state. It may update one visible leaf that remains a leaf. A stale component ID fails before the callback runs. A failed push encoder restores the previous leaf and frame. Use a full tree plan when children can appear or disappear.

The [wire test](tree_tests.blood) hides a branch, mounts it again and checks that a delayed event for the former child cannot reach its replacement.

For several distinct leaves under any parents, use `projection.send_leaf_updates(mut session, cids, update, commands)?`. The helper checks every component ID against this projection. Its loader receives one ordered [batch](../TREES.md#update-more-than-one-leaf) of terminal nodes. All replacements and their one private push succeed or fail together. The [batch wire test](tree_batch_tests.blood) covers a nonterminal target, an unknown ID, an unsupported command and a successful delivery across branches.

### Refresh several children

Use `projection.send_child_updates(mut session, cids, update, commands)?` for a set of station IDs belonging to the same membership. Supply a nonempty list of distinct, current IDs. Requests larger than the mounted collection fail before allocating keys, and an unknown ID or page-owned region fails before loading data. The callback receives the [ordered batch](../README.md#loading-and-updating-several-components-together) once. Return a replacement for every ID, in the same order.

```blood
let packet = projection.send_child_updates(mut session, cids, { batch =>
    let edits: Vec<pulse.Replacement<u64>> = Vec.with_capacity(batch.len())
    for i in 0..batch.len() {
        let site = batch.assign(i).to_owned()
        let previous = batch.prior(i) ?? fail phxview.Error.UnknownTarget
        let value = pulse.Component.rendered<u64>(previous.state() + 1, { count =>
            pulse.rendered"<p>$site $count</p>"?
        })?
        edits.push(batch.replace(i, move value))
    }
    edits
}, [pulse.Command.announce("Refreshed")])?
channels.Action { pushes: [move packet] }
```

The browser gets one diff. A rejected update or unsupported command leaves both revisions untouched. The caller still owns endpoint authorization and delivery. The [native client test](push_tests.blood) rejects a redirect, retries in reverse ID order and checks the resulting HTML and announcement.

### Send new assigns

`projection.send_child_assigns` accepts a vector of current component IDs paired with new typed inputs. Use `send_leaf_assigns` for the terminal nodes of an adjacent or nested component tree. Each method resolves every ID against the current projection and passes those keys and values to [the assignment loader](../COMPONENTS.md#change-the-inputs-of-existing-components).

```blood
let rows: Vec<(u64, str)> = [(first, "Creek"), (second, "Reef")]
let packet = projection.send_child_assigns(mut session, move rows, load_sites)?
channels.Action { pushes: [move packet] }
```

The callback receives the new assign and prior instance for each active child. As with [LiveView component updates](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L1447-L1474), the server decides which IDs to address. Blood supplies whole typed inputs. The operation returns the prepared push to the owner, which is responsible for delivering it to the authorized membership. The [native client cases](component_assign_tests.blood) replay a successful update, a change of field boundaries and a rejected delivery to a remounted key.

### Cost of the update

Run `blood bench examples/pulse/phoenix -k observer_ --samples 15 --min-ms 100 --json` for the [field-conditions benchmark](../../../examples/pulse/phoenix/observer_bench.blood). It alternates two reports, renders the existing form and encodes a private diff. On Blood 0.0.25 both the committed patch and the atomic update used 10 allocations, about 4,137 heap bytes and zero counted buffer copies per operation. These measurements exclude timer admission and delivery. Other builds shared the machine, so they do not establish a latency difference.

For [stateful children](../../../examples/pulse/phoenix/child_update_bench.blood), run the same command with `-k child_`. Updating a single count among one, 100 or 500 mounted children required seven allocations, 520 heap bytes and one counted buffer copy per edit in every case. These totals also matched the ordinary `dispatch_child` followed by `push` with 100 children. Setup and delivery are excluded. The fixed allocation counts cover this workload. They do not imply constant latency for every page.

The [group fixture](../../../examples/pulse/phoenix/child_update_bench.blood) updates two or forty of 100 stateful counters. It includes ID resolution for the push, application rendering and channel JSON encoding. The two reply controls start with known keys. On Blood 0.0.25 using the general JSON encoder, a forty-counter push used 394 allocations and 68,165 heap bytes. The editable and encoded replies both passed through the same object builder and used 393 allocations and 67,142 bytes. A two-counter reply used 39 allocations and 5,208 bytes. Run `blood bench examples/pulse -k batch --samples 12 --min-ms 80 --json` to include these cases alongside the card refresh.

The [direct writer](reply_json.blood) now encodes existing bodies from the frame. With the same release of Blood, the forty-counter push used 221 allocations and 28,125 heap bytes. The reply controls ran together. To isolate those cases use `blood bench examples/pulse/phoenix -k child_ --samples 7 --min-ms 25 --json`.

| Counters updated | Editable reply | Direct reply | Counted buffer copies, either reply |
| ---: | ---: | ---: | ---: |
| 2 | 39 allocations, 5,208 B | 26 allocations, 1,960 B | 2 |
| 40 | 393 allocations, 67,142 B | 220 allocations, 27,102 B | 40 |

The [equivalence tests](reply_json_tests.blood) compare the complete JSON bytes. These costs measure heap traffic during a change. Concurrent builds and browser tests preclude a timing conclusion.

## Delay a component update

Capture the numeric ID **when scheduling**, together with the private membership address. On delivery, use that original ID in `send_update`. Removing a component retires its ID, even if another component later uses the same key. IDs are local to one projection. A replacement view can allocate the same numbers, so bind the work to its authorized membership and recheck the specific update against current state.

Use [publisher timers](../../channels/publisher/README.md) for local scheduling. Enable an explicit timer budget and pass an interval from 1 to 86,400,000 milliseconds to `bus.info_after`. A successful `.Armed(timer)` returns a handle for `bus.cancel_timer(timer)`. The publisher uses one timer heap and wakes the owner when the next deadline arrives. It does not launch one task per alarm.

[Field log](../../../examples/pulse/phoenix/schedule.blood) uses [a one-slot task table](../COMPONENTS.md#keep-delayed-work-with-its-component) per survey. It issues a fresh generation for each scheduling attempt. A fresh reservation replaces the older one only after admission. Cancelling a timer already claimed by the owner can be too late. A new immediate report frees the previous timer slot. The private handler also compares the generation at delivery to prevent a superseded callback from applying. As with immediate messages, delivery can be delayed or lost.

## Notify independent views

A subscription is useful when a publication affects multiple visitors with different roots, drafts or permissions. The optional [publisher](../../channels/publisher/README.md) supports a local group of private inboxes. The server chooses group names while accepting the join. Authorize membership there and recheck access to the data while handling the notification.

```blood
let join = channels.Join {
    accept: true, response: move payload, info_groups: ["survey:swifts"],
}
```

After a successful application write, notify the group. The event can be an empty hint.

```blood
let accepted = bus.notify("survey:swifts", channels.Push { event: "swifts-published" })
```

Each current member receives the event through its own `channels.Inbox.handle_info` with its actual topic and connection ID. A member can return a `diff` push, different markup or no action. No browser receives the original event. The [team survey](../../../examples/pulse/phoenix/README.md#share-a-team-count) reads one bounded record per recipient and compares its revision. Only the published region changes. Pending local edits retain their original base until the user explicitly reviews a newer value.

Treat `.Queued` as local admission. Reconcile on join and reconnect, tolerate duplicates and offer a way to read the source of truth again. Include the application scope and tenant when choosing a group for restricted data. An inbox group does not confer permission to view a record. Local notifications do not replicate database state or cross server boundaries.

## Wake a view from a worker

The [species count](../../../examples/pulse/phoenix/README.md#count-species) shows how to publish [asynchronous assigns](../README.md#asynchronous-assigns) without polling the server.

1. At the original browser event, verify the owner and component. Capture a publisher target for this membership with `bus.target(peer, message)`. Put only that return address, a snapshot of the data to process and an application attempt number into the job. Keep the job ticket with the view.
2. Call `pulse.run_worker_ready(handles, run, notify)` in an application-owned fork. The worker has no need to borrow the view or its owner. The completion callback receives the ticket and original input only after the queue has saved the result and released the lock.
3. Send `bus.info(target, event)` with a short JSON **object** such as `{"attempt": 4}`. Publisher admission rejects scalar JSON. Never put a job ticket or the full result into a browser event.
4. In `channels.Inbox.handle_info`, check the current owner, membership, event, topic and attempt. Use only the ticket held in server state to consume the result. Recheck relevant input versions before dispatching a change. Return a `channels.Action` containing the projection's `diff` push. A delayed browser event cannot invoke the private inbox.
5. Handle recovery explicitly. If the publisher is full or the owner is busy, the result can still be collected from the job queue until it expires. The survey offers a manual check in that case. Cancel the old ticket when a membership leaves or a new view replaces it.

The [browser tests](../../../tests/pulse/phoenix.test.mjs) verify a normal submit reply for the pending state, then an unsolicited diff for the count panel. They check that the user's review stream and later star edits survive both messages.
