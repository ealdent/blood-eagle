# One-shot LiveView streams

Use a [Blood stream](../README.md) when the server owns a collection of typed values and its current order. Use `phxview.Stream` for LiveSocket's `phx-update="stream"` protocol when the browser can keep the current rows. The two can coexist. [Field log](../../../examples/pulse/phoenix/review.blood) retains the recorded sightings in one model. Its summary can send a single review row, move it, hide it or restore the full review queue without keeping a second collection of rendered rows.

## Set up a region

Choose one stable region key and one distinct DOM ID. The root must match the projection. The stream ID and every `<stream-id>-<key>` belong exclusively to this collection across the document, including any nested roots. Do not use another stream ID beginning with this ID followed by a hyphen.

```blood
let queue = phxview.Stream.new("field", "review", "queue",
    phxview.StreamOptions { rows: 40, bytes: 131072 })?
let session = pulse.Session.mount<u64>(0, { _ =>
    let frame = pulse.Frame.new()
    frame.add("review", queue.placeholder())?
    frame
})?
let wire = phxview.Projection.mount("field", session)?
```

The placeholder is a sealed empty container. Keep it in every regular frame for the lifetime of this stream. A placeholder occupies one frame region regardless of the number of rows. The default kind is `.List`, rendering `ul` and `li` elements. `.Ordered` selects `ol` and `li` and `.Group` selects two levels of `div`.

Supply the placeholder as a plain region. The [field wrapper](shared.blood) uses its first position for the component key, while the stream uses that position for rows. A transition from different tracked content can replace the wrapper and seed the collection in the same [combined reply](stream_layout_tests.blood). When the markup bytes are identical, the browser keeps its old wrapper even if the latest frame dropped the field boundaries. The adapter rejects stream updates to that old tracked wrapper. Mount a fresh projection with a plain placeholder and send a complete join.

A [nested component tree](TREE.md#put-a-collection-inside-a-branch) accepts the same stream placeholders, seed batches and row operations under individual parents.

## Seed the page

Build fresh rows from authorized application state on every full HTTP request, channel join and reconnect. Use the same row function for both initial paths. Supply each row's **contents** as `html.Html`. The stream creates the wrapper and ID.

```blood
let name = "Heron & tern"
let seed = queue.batch()
seed.insert("bird-1", html.strict"<span>$name</span>"?)?
let page = wire.document_with_streams(session, [seed.clone()])?
let joined = wire.join_with_streams(session, [seed], "Field notes")?
```

Pass the root's application-issued join ticket after `[seed]` in `document_with_streams` to enable a connected page. Without it the same rows are ordinary static HTML. The join returns the response object for `channels.Payload.json`. Only append inserts are accepted in a seed so HTML and the initial component render agree. Multiple streams can be sent in the same list.

### Share repeated row markup

When the same row layout appears many times, pass a sealed `pulse.Rendered` body to `insert_rendered`, `update_rendered` or `move_rendered`. Positions and pruning work as for the ordinary methods. The [review example](../../../examples/pulse/phoenix/review.blood) builds a complete row for each authorized sighting.

```blood
let seed = queue.batch()
for i in 0..names.len() {
    let name = names[i]
    let body = pulse.rendered"""
        <article class="observation">
          <h3>$name</h3>
          <button type="button" phx-click="review" phx-value-key="$i">Review</button>
        </article>
        """?
    seed.insert_rendered("bird-$i", move body)?
}
let response = wire.join_stream_payload(session, [seed])?
```

The [encoder](row_fields.blood) compares the literal fragments of non-deleted rows in the batch. If they match, it can send one template under the comprehension’s `p` key and reference it from each row’s `s` field. Any escaped interpolation with the same bytes in every row joins the static text. Each row sends just the remaining values. This works with the [released LiveView 1.2 client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js) and the [native test client](test_rows.blood).

The choice is local to one batch. Mixed layouts, ordinary bodies, lone rows and batches where the estimated overhead could exceed the saving use plain strings. HTTP always receives the complete sealed HTML. Each rendered row can hold up to 64 pairs of 32-bit offsets in addition to the keys and body bytes counted by `bytes()`. The offsets and the template expire with the batch. If a row contains a [retained list](../KEYED.md), the batch takes its complete escaped markup and outer offsets. It discards inner identities on insertion because a stream always replaces the whole row. Use ordinary methods if the rows seldom share markup.

## From typed rows

Use `stream.seed(rows, draw)?` for ordinary documents and fresh joins. It returns a complete append-only batch from a [pulse.Stream](../README.md#streams-and-incremental-rendering). Keep that bounded collection in application state. For a worker result, compare the current collection with the [staged asynchronous page](../README.md#asynchronous-streams).

```blood
let before = feed.stream()
let next = feed.stage(ticket, answer)? ?? fail pulse.Error.MissingKey
let edits = stream.reconcile(before, next.stream(), { _, species =>
    html.strict"<strong>$species</strong>"?
})?
```

`reconcile` renders changed values, new rows and moves. Each key appears at most once, including a row that moved and changed. Deleted rows require no renderer. A same-order refresh with equal data produces an empty batch. Include every value that changes the output in the row's equality check. An external theme change or position-dependent markup may require an explicit fresh seed with `reset: true`.

The result must fit the stream's row limit so that a reconnect can rebuild the list. If the edit count exceeds that limit, the adapter emits one reset with the complete resulting window. The batch byte budget still applies. Keep the previous owner state until rendering and encoding both succeed. For rows with interpolation metadata use `seed_rendered` and `reconcile_rendered`. The [adapter tests](stream_typed_tests.blood) cover ordering, byte bounds and retry after a failed worker render.

## Send one edit

Check the event, target, caller and operation against authoritative values. Generate fresh markup using those values. The following reply changes at most one existing row.

```blood
let edits = queue.batch()
edits.update("bird-1", html.strict"<span>Reviewed</span>"?)?
let reply = wire.stream_reply(session, [edits])?
```

Return `channels.Payload.json(reply)` as the successful response, or use `wire.stream_push(session, [edits])` for a [server-initiated diff](PUSH.md). These operations verify the current projection revision and matching placeholder. They neither alter the regular session nor advance its revision. Send transient edits in order on the intended membership. Rebuild from the application's current data if delivery is interrupted.

| Batch method | Browser behavior |
| --- | --- |
| `insert(key, body)` | Append a new row, or replace an existing row in place. |
| `insert(key, body, .Some(0))` | Prepend a new row. Other nonnegative positions are zero-based. |
| `update(key, body)` | Replace only an existing row. Ignore a missing key. |
| `move_to(key, body, .Some(index))` | Remove and reinsert the same ID in one patch. Supply the complete replacement body. A missing key inserts a row. |
| `delete(key)` | Remove the row if present. |
| `delete_by_dom_id(id)` | Remove the row using its full rendered ID. |
| `reset()` | Discard pending edits, clear existing browser rows, then apply any subsequent inserts. `queue.batch(true)` also starts a reset. |

An optional fourth argument to `insert` or `move_to` limits the client collection after placement. Use `.First(10)` to keep the first ten rows, `.Last(10)` to keep the last ten or `.All` for no pruning. Position is evaluated for each insertion, so repeated prepends reverse their input order. Build the batch in the order required by the operation.

### Delete a row by its browser ID

Use [`Stream.dom_id`](stream_id.blood) when rendering a command that refers to a row. For the queue above, `queue.dom_id("bird-1")?` returns `"queue-bird-1"`. The same ID appears on the HTTP wrapper, a connected row, its move and any later update. No lookup table is needed.

[LiveView 1.2 supports deleting by DOM ID](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_live_view.ex#L2147-L2175). An application receiving a full row ID can validate it against the stream, check access to the corresponding data and send the ordinary deletion.

```blood
let key = queue.key_from_dom_id(id)?
if sightings.get(key).is_none() { fail phxview.Error.UnknownTarget }
let batch = queue.batch()
batch.delete_by_dom_id(id)?
let response = wire.stream_payload(session, [batch])?
```

Here `id` is the untrusted **raw ID** from a checked event and `sightings` is the viewer's authorized collection. A selector with a leading `#`, a different prefix or an invalid key fails with `.InvalidStream`. The borrowed key retains any hyphens after the container prefix. Keep that prefix unique across the document. An ID proves neither membership nor permission.

The [review example](../../../examples/pulse/phoenix/review.blood) checks both the component target and the saved sighting. Hiding a row changes only the connected browser. A duplicate delete after delivery is harmless, and reconnecting restores the authorized seed. Within one batch, `delete(key)` and `delete_by_dom_id(id)` charge the same key bytes and conflict on the same row. The [native cases](stream_id_tests.blood) cover quota failures, moves, repeated delivery and reseeding. See [the matched replay costs](../../../bench/replay/ROW_IDS.md) for short and long IDs.

## Combine a frame change and a stream edit

Use `reply_with_streams` when the same event changes a saved value and a row. For example, [starring a sighting](../../../examples/pulse/phoenix/review_mark.blood) changes the count in the report and the button in one row. The application prepares the count and the row under one owner lease. LiveSocket installs both in one diff.

```blood
let edits = queue.batch()
edits.update("bird-1", html.strict"<span>Starred</span>"?)?
let reply = wire.reply_with_streams(session, patch, [edits])?
```

Pass the exact patch returned by the successful dispatch. A fourth argument can carry a hook reply. The regular patch still controls effects, navigation and the revision. On a server-initiated change, use `wire.push_with_streams(session, patch, [edits])` instead. It returns a channel push and rejects navigation.

Keep the empty placeholder in the frame. A newly inserted or replaced stream region needs an append-only seed in the same response. The adapter sends a single component containing its rows in place of the empty shell. An unchanged placeholder can accept any edit, even when the surrounding components move.

Changing the placeholder can preserve its element ID, for example when adding viewport controls to a list. LiveSocket [keeps previous rows during ordinary patches](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom_patch.ts#L309-L328). For a [retained stream with a new shell](stream_reseed_tests.blood), the encoder marks the replacement seed as a reset. Omitting a row from that seed removes it. An empty seed clears the list. A move that preserves the shell still needs an explicit reset to replace the collection.

An invalid batch or mismatched revision leaves the projection at its prior revision. This does not undo a session transition that has already committed. For all-or-nothing application writes, stage the state and render together, or rejoin from the authoritative state if projection fails. The [combined diff tests](stream_patch_tests.blood) cover hooks, effect delivery, reorders, fresh seeds and invalid updates.

## Encode directly

When the reply is final, use `wire.join_stream_payload(session, [seed], title)` on join and `wire.stream_payload(session, [edits])` on each event. Both return `channels.Payload`. Server pushes use the same direct encoder. For a JSON string choose `encode_stream_join` or `encode_stream`. Keep the editable responses from `join_with_streams` and `stream_reply` when an application needs to inspect or extend their JSON.

The [encoder](stream_json.blood) writes a borrowed row body to JSON using the standard string escaper. Only the stream and row identifiers use their restricted ASCII spelling. The [equivalence tests](stream_json_tests.blood) compare the entire encoding with the editable path for joins, replies and pushes, including Unicode and empty or reordered batches.

For a patch that also changes regular regions, use `wire.reply_stream_payload(session, patch, [edits])` for a channel payload or `wire.encode_stream_reply(session, patch, [edits])` for a string. Both accept an optional hook reply after the batches. Server-initiated `push_with_streams` uses the same writer.

When one existing body and a separate stream change together, the [direct reply writer](reply_json.blood) validates the two targets against the new frame and serializes their sealed values into one component map. It also handles sparse interpolated fields, focus and announcement commands. A newly inserted stream, a structural patch, multiple streams, a title, navigation or a hook reply uses the general projection. [Tests](combo_tests.blood) compare the exact bytes, replay rows in a native test client and check that rejected edits leave the earlier revision usable.

## Bounds and recovery

A batch permits one edit per key. Keys have 1–128 ASCII letters, digits, hyphens or underscores. Limits default to 128 edits and 131,072 bytes of keys and sealed body markup per batch. `len()` and `bytes()` report the current use. Rejected edits leave both counters and all prior edits intact. Include room in transport budgets for the generated wrappers, descriptors and JSON escaping. Reserve row limits and byte limits separately from the regular frame.

Every batch has a short lifetime. Drop it after encoding. The projection keeps only the regular component mapping. The [LiveView 1.2 renderer](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/rendered.js) consumes the keyed rows and hands an insertion list, deletion list and optional reset flag to its [DOM patcher](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom_patch.ts). The framework never reconstructs stream state from browser markup. Store durable writes in application state and render them in the next seed. A browser-only edit will otherwise disappear on reconnect.

## Page a large snapshot

The optional [Window](viewport.blood) remembers five numbers for an ordered snapshot. It keeps a zero-based, half-open range, a page size, a capacity and the total count. The application owns or can reload the source rows. Use stable, globally unique keys in that snapshot. Include a generation in the keys if a replacement might reuse a key for a different item.

```blood
let stream = phxview.Stream.new("field", "species", "counts",
    phxview.StreamOptions { rows: 12, bytes: 32768 },
    .Some(phxview.Viewport { top: "earlier", bottom: "later" }))?
let window = phxview.Window.new(40, 6, 2)?
let seed = window.seed(stream, { i =>
    let body = html.strict"<span>Species $i</span>"?
    phxview.WindowRow { key: "r$i", body }
})?
```

Mount `stream.placeholder()` in the `"species"` region. Seed the same range in the HTML and on each join. Delay mounting a scrolling container until it has children. Allow enough height or padding to make the first page scrollable. In an overflow pane, `Viewport.overrun_target` can name the ID of a heading above the pane for the hook to use when detecting an overrun.

The stock [InfiniteScroll hook](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/hooks.ts#L78-L213) sends a `js` event to the region as a visible row reaches the top or bottom. Resolve the current message with `wire.read` and check the caller's access to the snapshot. Give `request` the same key function as the seed.

```blood
let requested = window.request(stream, event, { i => "r$i" })?
if requested is .Some(direction) {
    let (next, edits) = window.slide(stream, direction, { i =>
        let body = html.strict"<span>Species $i</span>"?
        phxview.WindowRow { key: "r$i", body }
    })?
    let reply = wire.stream_payload(session, [edits])?
    window = next
    return reply
}
```

A stale edge ID or an already reached boundary returns `.None`. Acknowledge it without changing the view. A wrong target, name, event kind or malformed field fails. A top overrun yields `.First`, a reset to the first page. For ordinary movement, `slide` appends or prepends only the incoming records. The client prunes the opposite end. Keep at least two pages to preserve an anchor. Commit the returned cursor only after the complete reply encodes successfully.

In a [native test](TESTING.md#scroll-a-paged-stream), `client.scroll("species", .Later)?` reads the stream’s current event name, owning component and last displayed row. Supply `.Earlier` or `.First` to exercise the top edge or an overrun. Keep the old message to test a delayed callback after a slide.

For plain Previous and Next forms use `window.page(.Earlier)` and `window.page(.Later)`. They return the adjacent range without overlap and stay put at an edge. Render a new document or use `page.seed(stream, draw, true)` to replace the connected range. [Field log](../../../examples/pulse/phoenix/count_pages.blood) includes both forms, an announced range and automatic scrolling, and checks connected page positions before accepting them.

A batch must fit the entire retained range on reconnect. The window checks the row budget up front. Bound each row's key and escaped markup so that the full seed also fits your byte budget. A failed draw leaves the earlier cursor usable. The application must replace the snapshot and reset the client if ordering, membership or authorization changes.
