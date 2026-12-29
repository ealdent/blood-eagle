# Recursive components

`ComponentTree<P, S>` owns a bounded forest of one component kind. A key identifies an instance anywhere in that forest. Moving the key under a different parent preserves the local state of type `S` and the cached body if its assign `P` still compares equal. Removing a key discards its state. Inserting that key on a later render mounts a fresh instance.

Use `Components` for a flat group of siblings. Use a tree for recursive sections, expandable groups or a hierarchy of records that share a loader. Independently connected roots, each with its own lifecycle and revision, use [child channels](phoenix/CHILDREN.md).

## From roots to a candidate

The [coast example](tree_tests.blood) uses string labels and a count on each node. The two callbacks decide what to load and which children to declare.

```blood
let empty = pulse.ComponentTree.new<str, u64>(8, 3)?
let plan = empty.plan([
    pulse.Assign<str> { key: "west", value: "Bay" },
    pulse.Assign<str> { key: "east", value: "Lake" },
], coast_load, coast)?
let session = pulse.Session.mount<pulse.ComponentTree<str, u64>>(move plan.next, coast_frame)?
```

1. The constructor takes the maximum number of visible nodes across the whole forest and the maximum number of levels. Roots are at level one. Omitting the second argument allows 32 levels.
2. `plan` accepts the desired roots in order. It calls `coast_load(level, batch)` once per level with new or changed assigns across **all** parents. A prior instance is available through `batch.prior(i)` for an update. Return `batch.replace(i, component)` once per request, in order. Empty batches skip the loader.
3. `coast(key, assign, state)` returns a vector of immediate child assigns for each new or changed instance. The planner merges these with unchanged branches and repeats the process one level down. Prior children are reused without calling either callback when a node's assign is unchanged.
4. `plan.next` is an owned candidate. `plan.lifecycle` lists mounted, updated, retained and removed keys in breadth-first order. Commit by moving the candidate into your next model or transition. A failure leaves the old tree available.

The loader follows the breadth-first model of [Phoenix.LiveComponent.update_many/1](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_component.ex#L164-L215). The groups are explicit and scoped to one tree and one level.

Include every input to rendering and expansion in the assign or private state. For instance, give an externally updated record a revision in its assign. If a parent's identity or depth affects a child's presentation, include that too. A move alone does not call the loader. A branch that skips expansion cannot discover new children from an external table until the application invalidates it.

### Load different kinds together

The [mixed-level example](group_batch_tests.blood) has two locations. Each location has observations of people, boats and birds. Both locations share one tree, but the application wants to load birds from one table and people from another. Use the optional `batch.load_by` inside the level callback.

```blood
let plan = empty.plan(roots, { level, batch =>
    if level == 1 { return observation_load("Place", batch)? }
    batch.load_by(observation_kind, observation_load)?
}, observation_children)?
```

`observation_kind(rows, index)` reads the incoming assignment at that position and returns an owned identifier for the loader. The key and prior mounted instance are also available without copying the input. This example uses a small string. Numbers and application types with `std.Eq`, `std.Hash` and `std.Storable` work too. Derive identifiers from trusted application choices. The batch classifies every request once, then calls `observation_load(kind, subset)` once for each distinct identifier in first-seen order. All birds at that depth go to the same loader regardless of their parent. Inside each subset, `key(i)`, `assign(i)`, `prior(i)` and `replace(i, component)` use the same positions as one another. The original presentation order is restored before the replacements return to the planner.

A group identifies a loader. The component key still identifies the instance. If changing kinds should reset state, make the kind part of the component key. Inputs and states share the tree's types. A tagged enum can represent the variants.

Use the same helper for a [targeted batch](#update-more-than-one-leaf) or for `Components.reconcile_many`. An empty request skips loading. A single kind reuses the incoming batch. A malformed response stops later loaders and the caller can abandon the entire update. Keep writes to external storage in an application transaction.

## Render order and event targets

`tree.render(mut frame)?` writes a region per node. The frame contains parents before their descendants in depth-first display order. Calling `tree.for_each` visits the same sequence with the key, level and instance.

The ordinary renderer makes these regions siblings. For a nested DOM with individual event targets, use [`phxview.TreeProjection`](phoenix/TREE.md). It keeps children inside the corresponding parent wrapper in the initial document and after connected updates. You can still send one leaf edit or move an active key to another parent.

For a nested list in HTML, use `tree.fold`. The callback sees each instance after its immediate children have been combined in display order. This example returns one sealed fragment for each root.

```blood
let roots: Vec<html.Html> = tree.fold({ key, row, children =>
    let items = html.Buffer.new()
    for nested in children { items.html(nested) }
    let body = row.body().to_owned()
    let list = items.finish_strict()?
    html.strict"<li id=\"$key\">$body<ul>$list</ul></li>"?
})?
```

A composed region has one target in its transport. If a nested control submits a child key, validate the key against the currently visible tree and its intended parent. Use `get`, `parent`, `level`, `roots` and `children` to inspect that shape. An empty child slice identifies a leaf. An unknown key returns `.None`. Folding can also produce other owned results, such as subtree counts.

## Route an event

`plan_event` invokes the addressed instance's callback once, expands its new state and batches changes in its descendants. Rebuilding the full proposed tree and frame gives the application an atomic boundary for a structural edit.

```blood
let patch = session.dispatch(version, { previous =>
    let edit = previous.plan_event("pier", { title, _ =>
        likes(title, 0)?
    }, coast_load, coast)?
    pulse.Transition.render<pulse.ComponentTree<str, u64>>(move edit.next, coast_frame)?
})?
```

If a projection can reject a reply, use `session.dispatch_with` and encode against the candidate session. A failed reply leaves the prior revision, frame and tree intact. Database writes and other external effects inside a callback need their own transaction. A later level can still reject an earlier loader's work.

### Receive a reply and a cleanup report

Use `page.handle_node` for an event or asynchronous result that can change the branch. Each target uses [the same component actions](COMPONENTS.md) as a leaf, including optional policies, commands and a reply for the caller. The frame must contain exactly the tree's bodies in display order. The original frame limits apply to the proposed render.

```blood
let close = pulse.Message<u64> { stage: .Event, name: "close", target: "pier", payload: 0 }
let result = session.handle_node(session.version(), close, { input, title, count =>
    let row = likes(title, input.payload)?
    row.answer(count).send(pulse.Command.announce("Closed"))
}, coast_load, coast, { next, patch, previous =>
    (next.version(), patch.clone(), previous)
})?
let (version, patch, previous) = move result.output
let removed = move result.lifecycle.removed
```

A stale revision, missing node, incomplete frame or unsupported stage fails before the handler runs. The handler receives the current assign and state. Its proposed component drives expansion, then the loader runs on each affected level. Return a complete encoded response from the last callback. Failure in any step preserves the old tree and revision.

On success `result.output` holds the response and `result.lifecycle` lists mounted, updated, retained and removed keys. Release application-owned resources belonging to removed components at this point. Running cleanup inside the handler could cancel work on the still-active tree if a later callback fails. The [native example](tree_action_tests.blood) closes and reopens a branch in separate revisions, including a late loader failure and a frame limit.

The [branch benchmark](../../examples/pulse/phoenix/tree_bench.blood) compares an explicit `plan_event` transition and `handle_node` when ten children close or reopen. Both paths build a nested channel reply. On Blood 0.0.25 both averaged 76.5 allocations and 32,786 heap bytes per update across the two edits. The action also checks the previous frame and returns its lifecycle report. See the [layout costs](phoenix/TREE.md#measure-the-layout).

### Supply a new input to one branch

Use `tree.plan_assign` when a new input could change the descendants of an existing node. The planner calls the ordinary loader with one request at the node's current depth. The loader can read the previous instance and the fresh input together. Even a value equal to the previous assign requests an update. Expansion then discovers the new children, with one batch for each level of new or changed descendants. Unaffected branches keep their previous inputs and local state. Use `tree.plan` if the roots themselves change.

For a session owning the entire forest, `page.assign_node` checks the current revision and frame, applies that plan and runs a reply encoder against the candidate. The returned `NodeResult` holds the encoded output and lifecycle report. The [coast tests](branch_assign_tests.blood) use the report to cancel jobs only after the reply succeeds.

```blood
let next = pulse.Assign<str> { key: "west", value: "Lake" }
let result = page.assign_node(page.version(), move next, coast_load, coast, { _, patch =>
    std.json.encode(patch)
})?
for task in tasks.retire(result.lifecycle) {
    let _ = jobs.cancel(task.value)
}
```

This operation rebuilds the complete candidate tree and frame. For [new inputs to existing leaves](COMPONENTS.md#change-the-inputs-of-existing-components) that preserve their positions and cannot acquire children, use `assign_leaves` or `assign_leaves_with`.

### Edit a leaf

When the page state is the tree itself and a leaf edit leaves the hierarchy unchanged, use the shorter path.

```blood
let patch = session.dispatch_leaf(version, "gull", { title, n => likes(title, n + 1)? })?
```

`dispatch_leaf_with` accepts an encoder after the handler. It stages only the addressed state, markup, field offsets and byte count, then restores each if encoding fails. Both variants require a current revision, a visible node without children and a complete matching region. The application must choose `plan_event` for an edit that can produce children, affect an ancestor or change any other region. The [LiveView adapter](phoenix/PUSH.md) can also send an update to a current leaf by component ID.

### Update more than one leaf

Use `session.dispatch_leaves` for an explicit list of leaves whose parents, order and membership stay unchanged. The same loader receives a single batch spanning any number of parents and levels. Its input order matches the supplied keys. Return one replacement per key. The server installs one revision, and its patch contains just the changed bodies.

```blood
let change = session.dispatch_leaves(version, ["gull", "east-shore"], { batch =>
    batch_likes(batch, 1)?
})?
```

The [example loader](batch_tests.blood) reads each prior state using `batch.prior(i)` and returns `batch.replace(i, move component)`. A missing, duplicated or nonterminal key rejects the whole request before loading. The frame limit applies to the complete proposed batch, so a shrinking body can make room for another. Use `dispatch_leaves_with` when the encoder can reject a reply. Its rollback restores the previous revision, typed states, bodies, offsets and byte count together. See the [batch tests](tree_batch_tests.blood).

The [field index](../../examples/pulse/phoenix/outline_view.blood) derives the visible leaves from `tree.children(group_key)` after validating the submitted group key. A browser cannot name another group's children in the form. For a server-initiated refresh, pass current component IDs to [`projection.send_leaf_updates`](phoenix/PUSH.md#refresh-one-leaf).

## Bounds and costs

Duplicate keys, including a cycle back to an ancestor, fail with `DuplicateKey`. The planner checks each level before loading it. Node or depth overflow returns `Full`. A missing target, a malformed batch or a failed callback also abandons the candidate. The traversals use explicit positions, so the call stack does not grow with depth.

Application code owns the size of each assign, the private state and the vector returned by an expander. Limit these at their source. The tree limits bound retained node counts. `Frame` limits separately bound the presented bytes and regions. A structural plan can temporarily own both the old and proposed trees. Each retained node carries over a copy of its assign, state and cached render. Nested folds that repeatedly combine long child bodies can also copy those bytes at each ancestor.

The planner reserves space for the keys of each level and moves newly declared assigns into their proposed components after the loader has finished. A [mixed level](tree_allocation_tests.blood) can contain inherited children, explicit but equal assigns and changed assigns together. The [long-assign fixture](../../examples/pulse/phoenix/layout_bench.blood) changes forty labels beneath one toggled parent. Run `blood bench examples/pulse/phoenix -k forest_long_assigns --samples 7 --min-ms 25 --json`. On Blood 0.0.25 the previous planner used 261 allocations and 53,048 heap bytes per update. Moving the changed assigns and reserving space lowered this to 198 allocations and 36,248 bytes.

Run `blood bench examples/pulse/phoenix -k component_tree --samples 7 --min-ms 25 --json`. The [fixture](../../examples/pulse/phoenix/tree_bench.blood) mounts a heading, four sections and forty leaves. Both edit cases increment the same count and require exactly one changed region. Before the planner changes, preparing a complete tree, frame and patch on Blood 0.0.25 used 72 allocations and 33,568 allocated bytes per edit. Direct leaf dispatch used 4 allocations and 392 bytes. These are allocation counters for the local operation, excluding network and browser work. The mount and collapse cases measure tree planning separately.

Run `blood bench examples/pulse/phoenix -k tree_leaves_ --samples 7 --min-ms 25 --json` to compare independent replies with one atomic update. Each case changes the same leaves and encodes the resulting Pulse JSON patches. The 0.0.25 run on a shared host recorded the following costs per operation.

| Leaves | Separate replies | Earlier batch | Current batch |
| ---: | ---: | ---: | ---: |
| 2 | 10 allocations, 1,184 bytes | 15 allocations, 1,280 bytes | 10 allocations, 1,016 bytes |
| 40 | 200 allocations, 23,680 bytes | 133 allocations, about 22,396 bytes | 124 allocations, about 17,204 bytes |

The first version used a temporary map for every duplicate check and grew the write list as it found changes. On small batches those costs outweighed the savings of encoding just one response. The current path tracks the first 512 component positions with 64 bytes of flags and uses a fallback map for larger collections. It counts changed bodies during validation and allocates the write list once. [Boundary tests](batch_mask_tests.blood) cover positions across flag words and the fallback, including edits that change local state without changing the current body.

Each batch still uses one loader call, revision and reply. The byte count varies with the encoded decimal counters. The fixture excludes network traffic and client DOM updates. Shared load made elapsed comparisons inconclusive.
