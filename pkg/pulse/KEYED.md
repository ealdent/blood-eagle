# Keep a short list inside one template field

Use [KeyedRows](keyed_rows.blood) for a small table, a set of file transfers or any repeated part of a form. The application renders a complete list in display order. A connected [LiveView projection](phoenix/README.md#sending-only-changed-fields) can send just a progress value or refer to a moved row by its previous position. Plain HTML gets the same rows, without browser code or a transport dependency.

## Render one list

```blood
let rows = pulse.KeyedRows.new(2)
let observations: Vec<(str, str, u64)> = [
    ("heron", "Green heron", 2), ("shore", "Terns & gulls", 8),
]
for (key, name, count) in observations {
    rows.add(key, pulse.rendered"<li id=\"bird-$key\">$name ($count)</li>"?)?
}
let panel = pulse.rendered"<ol>$rows</ol>"?
let plain = html.strict"<ol>$rows</ol>"?
assert panel.take_rows(move rows)
assert panel.html() == plain
let frame = pulse.Frame.new()
frame.add_rendered("counts", move panel)?
```

Keep a stable key for the same item. Keys use the region alphabet of ASCII letters, digits, hyphens and underscores, from 1 to 128 bytes. They must be unique within their list. `add` rejects a duplicate or a 257th row before changing the list. Give each visible row a stable, document-wide HTML ID if the browser needs to preserve input state across moves. The adapter never inserts the private key into the markup. The example deliberately uses the same public slug in its ID.

Pass the rendered list as a single interpolation, with literal separators on both sides of adjacent values. Give `KeyedRows.new(count)` the expected row count if known. It reserves up to 256 entries. Large overestimates are compacted at binding time. `KeyedRows.new()` grows as needed.

Bind the list before returning the panel to `Frame.add_rendered` or `Component.rendered`. Use `panel.take_rows(move rows)` after the last use of the list. This transfers its keys and offsets to the panel. Use `panel.track_rows(rows)` to retain the list for another render. This copies its metadata. Both return false when the final escaped bytes are missing, repeated in two fields or already bound. A failed bind leaves the panel intact. `take_rows` still consumes the list.

Each field can hold its own list. Most panels need only one. The first successful binding reserves space for one list index. To bind several lists, `panel.reserve_lists(count)` can set aside their storage before the first bind. The hint counts lists across the current panel. `KeyedRows.new(count)` separately sizes the items inside one list. Both hints are optional.

```blood
let panel = pulse.rendered"<ol>$nearby</ol><ol>$saved</ol>"?
panel.reserve_lists(2)
assert panel.take_rows(move nearby)
assert panel.take_rows(move saved)
```

The list hint is capped at the current number of dynamic fields. It does not bind a list, change HTML, bypass the row or offset limits or alter later decisions to keep or discard tracking. Reserving below the current count leaves the bindings intact. A failed binding leaves earlier bindings in place.

`Rendered.nest` shifts these bindings when inserting a child layout. A list inside an individual row is an ordinary field of that row.

Bind lists **before** expanding adjacent templates when the new fields could make the match ambiguous. For example, an empty list and an empty form attribute both interpolate as an empty string.

```blood
let rows = pulse.KeyedRows.new()
let site = ""
let form = pulse.rendered"<form><input name=\"site\" value=\"$site\"></form>"?
let body = pulse.rendered"<header>$form</header><ol>$rows</ol>"?
assert body.take_rows(move rows)
assert body.nest(form) == 1
```

The parent keeps ownership of its row keys and offsets when an adjacent form expands. It moves indexes to the new field positions. If a child replaces the exact field that held a list, the child's layout supersedes the previous hints. Each occurrence of a list inside the borrowed child still needs its own copy. The [nesting tests](keyed_rows_tests.blood) limit the cost of expanding a plain sibling to one allocation for the combined offsets and zero buffer copies, including when several lists were bound out of order.

## Choose storage and transport

A frame holds the whole escaped region, row keys and byte offsets. The row ranges refer to the existing HTML. The application can drop the temporary list after binding. The ordinary Pulse patch stays a complete region write. Script-free handlers can use `html.strict` directly or set `Limits.max_slots_per_region` to zero to discard frame metadata.

The slot budget defaults to 64 offset pairs per region. Charge one pair per outer interpolation, one per row and one per row interpolation. Two rows with three fields each inside one outer field cost nine pairs. When the combined count exceeds the budget, the frame drops the row hints and keeps its ordinary outer fields where possible. A larger budget can accommodate additional rows, up to `MAX_KEYED_ROWS` (256 per region). Every individual template still has a 64-field limit. A bound component retains its own original template until replaced.

A custom adapter can read `frame.repeats(key)` for an optional slice of groups. Each group names its zero-based outer `field`. `keys()` and `rows()` have the same display order. `position(key)` resolves a previous position. Each row's `start` and `end` byte offsets are relative to the outer field's text. Its `slots()` are relative to the row. These are hints for slicing the sealed markup. Never use them as independent HTML.

Once a delivery succeeds, an adapter can call `previous.refresh(next)` on its retained copy of a group. This replaces all offsets, reusing the previous index and range storage when the keys and field counts still match. A move or insertion rebuilds the key index. It can reuse storage at each position, but every key and byte offset comes from the new render. For a one-time delivery, `panel.into_fields()` moves out the sealed HTML and the outer field offsets, releasing any row metadata. The one-shot stream adapter uses this path when it shares an outer template between inserted rows.

LiveSocket retains the last sent list. A join or reconnect supplies every current row. A sibling can reuse an identical list when its keys and all row and field boundaries match. On join the source must be in that reply. A new flat component can also reuse [a surviving sibling's previous list](phoenix/previous_tests.blood). A sibling with different values, keys or boundaries receives a fresh list. Later edits use only the receiving component's own rows. See [sibling replay tests](phoenix/shared_repeated_tests.blood). Matching row templates share their exact literal segments. If templates differ the adapter sends each changed row as one escaped string. Rows need no component IDs or event handlers of their own. Use [components](COMPONENTS.md) for independent state and [streams](phoenix/STREAMS.md) when the server should discard row bodies after sending them.

## What an update contains

For the list above, incrementing only the second count sends the following nested field inside the component update.

```json
{"k":{"kc":2,"1":{"2":"9"}}}
```

Moving the second row to the top and incrementing its count at the same time instead sends this field.

```json
{"k":{"kc":2,"0":[1,{"2":"9"}],"1":0}}
```

The number `kc` is the new length. Every source index refers to the previous list. A move can coexist with an insertion, deletion or field change. A changed template carries a new `s` array of literal fragments. These messages follow LiveView 1.2's [keyed traversal](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view/diff.ex#L705-L830) and [client merge](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js#L288-L334).

The [Field log file picker](../../examples/pulse/phoenix/imports.blood) keeps one transfer list in its form. [Native replay tests](phoenix/repeated_tests.blood) reconstruct the rendered text from joins and sparse diffs. The [tree tests](phoenix/repeated_tree_tests.blood) exercise independent lists inside nested components.

## Measured costs

The [list reservation measurements](../../bench/replay/LISTS.md) cover single-list and multi-list panels. On Blood 0.0.25 one list saved 576 allocated bytes with the new default. Borrowing long field values during matching saved a further 1,296 bytes and two allocations in the Field log toolbar. A second unplanned direct binding needed one additional allocation. If a panel owns multiple independent lists, give the total to `reserve_lists` before binding.

The [neighboring form measurement](../../bench/replay/NEST.md) compares the same buttons rendered as a single value, nested substitutions or a keyed list. Reusing the parent index removed nine buffer copies in that example. The keyed form still allocates more than the other two renderers.

The [native comparison](../../bench/keyed/README.md) alternated changes on already mounted lists. One three-file progress response went from 2,187 to 75 bytes and from 23 to 36 allocations. Updating one count and reversing that edit in a 40-row list took 126 response bytes and 278 allocations with retained rows. Rendering the same plain field twice took 8,510 bytes and 174 allocations. These figures exclude HTTP, channel framing and browser work.
