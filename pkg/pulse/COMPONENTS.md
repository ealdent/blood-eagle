# Component events

Give a single child ownership of an event when its parent and siblings stay unchanged. A callback can return a typed reply to the caller, change the rendered body and issue one-shot commands using the same proposed state. A rejected response cancels the edit. For a fixed list of commands or no reply, [ordinary child dispatch](README.md#dispatching-one-independent-child) needs less setup.

## Reply with application data

This example assumes a `Session<ComponentPage<Profile, str, u64>>` where each component has a title and a private count. The caller supplies a verified message, its intended target and the current revision. `handle_child` checks that the requested key still owns a complete visible region. It then calls the handler with that message, the current parent assign and the local state.

```blood
let click = pulse.Message<u64> { stage: .Event, target: "gull", name: "add", payload: 1 }
let (patch, answer) = page.handle_child(version, click, { input, name, count =>
    if input.name != "add" || input.payload != 1 { fail pulse.Error.InvalidPatch }
    let total = count + input.payload
    let card = pulse.Component.rendered<u64>(total, { n =>
        pulse.rendered"<output>$name $n</output>"?
    })?
    card.answer(total).send(pulse.Command.announce("$name now has $total"))
}, { _, patch, total =>
    (patch.clone(), total.to_owned())
})?
```

The encoder receives the proposed page, patch and a borrowed application reply. Only its successful return installs the new revision. The application delivers its output to the original recipient. The reply is separate from commands. Neither replays in a later snapshot. For an action without a reply value, use `card.answer(())`.

For a [recursive tree](TREES.md), use `page.handle_leaf` with the same arguments. A node with children cannot take this path. A leaf must stay terminal. For a change that might add, move or remove descendants, use [`page.handle_node`](TREES.md#receive-a-reply-and-a-cleanup-report). This includes opening a collapsed node that happens to have no visible children yet. It uses the same handler, policies and encoder as `handle_leaf`, plus the tree's loader and expansion callbacks. The result includes the encoder output and the lifecycle report for cleanup after the commit.

## Apply local policies

A component accepts `.Event` and `.Async` stages. For an async result, verify the component identity, task ticket and access at delivery. A key can return after removal with fresh state. Keep the whole operation within the current owner lease. Use [application-owned jobs](README.md#asynchronous-assigns) for long-running work.

Call `hooks.component(input, state, before, handle)` from inside the component handler. The callbacks can borrow the parent assign. Install named policies on a bounded `Hooks<H>` value, as for [page policies](README.md#lifecycle-hooks-and-typed-client-tests). Policies run in attachment order for the current stage.

- `ComponentDecision.Continue` keeps the latest state.
- `ComponentDecision.Assign(next)` proposes a new local state to the following callbacks.
- `ComponentDecision.Halt(action)` supplies the policy’s own rendered component, answer and commands. It skips the remaining policies and application handler.

To discard temporary input before retaining a component, call `card.after_render({ mut state, body => ... })` before `answer`. It receives the proposed state and sealed HTML. Clearing temporary values keeps the current body and field ranges. The next explicit redraw sees the cleaned state. Add `?` when the cleanup can fail. Apply the cleanup in any branch that creates a card, including a halted policy. This operation also works in mount, batch and structural tree loaders.

A stale revision or missing region skips all callbacks. Failure in a policy, handler, cleanup, frame limit or encoder leaves the prior component, frame, byte count, field ranges and revision in place. Application callbacks still own external writes and their transaction boundaries. See the [native tests](component_event_tests.blood) and [LiveComponent hook stages](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L1594-L1611).

## Change the inputs of existing components

A local event usually changes a component's private state. A parent, worker or another component can also supply new rendering inputs while keeping that state. For example, the same station can get a new name while its counter stays at the previous value.

```blood
let renames: Vec<pulse.Assign<str>> = [pulse.Assign<str> { key: "pier", value: "West pier" }]
let patch = page.assign_children(page.version(), move renames, { batch =>
    let edits = Vec.with_capacity<pulse.Replacement<u64>>(batch.len())
    for i in 0..batch.len() {
        let prior = batch.prior(i) ?? fail pulse.Error.MissingKey
        let name = batch.assign(i).to_owned()
        let card = pulse.Component.rendered<u64>(prior.state().to_owned(), { n =>
            pulse.rendered"<p>$name $n</p>"?
        })?
        edits.push(batch.replace(i, move card))
    }
    edits
})?
```

- `assign_children` targets a `ComponentPage`. `assign_leaves` targets terminal nodes of a [component tree](TREES.md). Use a structural transition if a new value can change membership, order, parents or a node's children.
- Supply complete values of the assign type. For a partial change, merge the fields into the prior assign in the owning application first. The parent model stays unchanged. If the next parent render supplies an older value, it can replace this update.
- Every addressed key must own its current region. Empty, absent or repeated targets fail before the loader. The callback runs once in request order, including assignments equal to the current value. `batch.assign(i)` borrows the incoming value and `batch.prior(i)` borrows the current instance. Render each replacement from its new assign and intended state.
- Use `assign_children_with` or `assign_leaves_with` when a reply encoder can fail. The encoder receives the candidate session and patch. Failure restores all prior assigns, states, bodies, field ranges and the revision. A successful edit can issue an empty patch when only the retained typed values changed.

The [native tests](component_assign_tests.blood) cover field boundaries, unchanged labels, shared byte limits and a rejected response followed by a retry. For a server-initiated update by numeric component ID, see [sending new assigns](phoenix/PUSH.md#send-new-assigns).

### Cost of changing labels

Run `blood bench examples/pulse/phoenix -k reassign_ --samples 7 --min-ms 25 --json` for the [field-site benchmark](../../examples/pulse/phoenix/reassign_bench.blood). A hundred stations are visible. Each iteration builds new inputs for the selected operation, runs the same loader, toggles the affected counters and encodes one LiveView push. Mounting the page and looking up the initial IDs happen outside the loop.

| Changed sites | Complete page transition | Targeted by key | Targeted by component ID |
| ---: | ---: | ---: | ---: |
| 2 | 468 allocations, 112,088 bytes | 21 allocations, 1,376 bytes | 22 allocations, 1,448 bytes |
| 40 | 593 allocations, 133,800 bytes | 211 allocations, 24,040 bytes | 212 allocations, 25,584 bytes |

A complete transition copies the page, supplies all hundred inputs to `reconcile_many`, and prepares the whole frame. The targeted operation exchanges just the requested assignments and components. Addressing by component ID also constructs a list of resolved keys and values. These are cumulative allocation counters on Blood 0.0.25. The shared host made elapsed comparisons unreliable.

## Keep delayed work with its component

Use one [`ComponentTasks<T>`](component_tasks.blood) per page owner to remember a bounded number of pending operations. `T` is the application's handle or metadata for a timer, a job or another source of delayed results. The scheduler still runs the work. Keep the table outside the rendered state and use the same owner lease for each change.

```blood
let tasks = pulse.ComponentTasks.new<pulse.Ticket>(8)?
let (generation, previous) = tasks.schedule("pier", "status", { _, old =>
    if old is .Some(active) { jobs.replace(active.value, "latest", now)? }
    else { jobs.start("latest", now)? }
})?
```

Every component key and task name follows the region-key rules. One pair holds at most one active operation. Replacement is allowed at capacity. The callback receives a fresh generation and a borrow of any previous entry. It should make a short reservation. Failure preserves the old registration and consumes the generation, so a callback that escaped a failed attempt stays stale.

On success `previous` contains the replaced entry. `jobs.replace` already supersedes its old ticket. For a scheduler that issues an independent reservation, cancel the old handle explicitly, as in the [delayed field report](../../examples/pulse/phoenix/schedule.blood). The new generation identifies only this operation in this table. A private result still has to match the authenticated owner, channel lifetime and component ID. Keep worker handles and tickets off the wire.

- `current(key, name)` borrows the active entry. `take(key, name, generation)` removes just that generation for cancellation or one-shot delivery.
- `finish(key, name, generation, accept)` calls the handler with the registered value. A stale result fails with `Gone` before the handler runs. A failed handler leaves the registration available for retry. Release the entry explicitly if its scheduler has already discarded the work.
- Apply `retire(result.lifecycle)` once immediately after a successful component change, before another edit can remount a key. It returns every handle for the removed keys. A move keeps the registration.
- `clear()` removes all registrations and preserves the generation counter. Cancel the returned handles when an owner or membership ends.

```blood
for item in tasks.retire(result.lifecycle) {
    let _ = jobs.cancel(item.value)
}
```

The table uses a bounded vector with linear lookup. Choose a small limit for operations that can be in flight together and bound the size of each retained value. [Native tests](component_task_tests.blood) cover failed scheduling, stale cancellations, movement, replacement and removal during active work.

## Answer a LiveView hook

For channels dedicated to component events, the [adapter](phoenix/component_events.blood) decodes a targeted event and encodes the reply in one call. The optional callback result is a JSON value. Return an object so that zero and false survive the [client's reply extraction](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L124-L129). Only include public data intended for this hook.

```blood
let result = wire.handle_child(mut page, packet, origin, { input, title, count =>
    if input.payload.kind != "hook" || input.name != "add" { fail phxview.Error.InvalidMessage }
    let total = count + 1
    let card = pulse.Component.rendered<u64>(total, { n =>
        pulse.rendered"<output>$title $n</output>"?
    })?
    let answer = std.json.object()
    answer.keys.push("total")
    answer.values.push(std.json.Value.from_u64(total))
    phxview.component_reply(move card, .Some(answer.finish()))
})?
```

Use `phxview.component_reply(move card)` for an ordinary event. Add commands with `send` before returning. A recursive page can use `wire.handle_leaf`. Each resolves a current component ID, accepts retirement acknowledgements without entering application code and rejects unaddressed events and page navigation. Authorize the channel and each edit separately. See [adapter tests](phoenix/component_event_tests.blood) for policy-owned hook replies, invalid commands and rollback.

A page with several kinds of events can use [`wire.read`](phoenix/README.md#incoming-requests) to select a handler. Pass the resolved key to the chosen Pulse operation and use `wire.reply_payload` in its encoder. Keep that final call as the last fallible step so that the session and projection advance together.

## Cost of one component event

Run `blood bench examples/pulse/phoenix -k tree_event_ --samples 7 --min-ms 25 --json`. The [three fixtures](../../examples/pulse/phoenix/tree_bench.blood) update the same leaf in a 45-node tree, send one title command and encode the same Pulse patch. Direct dispatch, a typed numeric answer and the same answer with an event policy each recorded six heap allocations, 1,048 bytes and zero buffer copies per edit on Blood 0.0.25. The benchmark checks the answer and the encoded patch length. It excludes transport decoding, LiveView projection and network delivery. Larger reply types or policies that construct new state can allocate more.
