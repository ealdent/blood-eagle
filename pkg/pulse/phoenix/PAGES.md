# One Pulse page per browser

[Bird tally](../../../examples/pulse/tally/) has one form and one
server-rendered count. A native form post sends the version and forgery
token. With the optional Phoenix client the same form sends a form event
over WebSocket. Both handlers call the same [transition](../../../examples/pulse/tally/page.blood).

Use [`phxview.Pages<S>`](pages.blood) when one authenticated browser key
owns one Pulse session, one component map and at most one connected peer.
The type takes the application's state as its parameter. It requires no
network, clock, storage or random number capabilities.

## Set up the owners

```blood
let pages = phxview.Pages.new<Tally>("https://birds.example", 128, 1200000)?
defer pages.release()
```

The last two arguments bound the number of owners and idle time in
milliseconds. Supply the configured public origin without a trailing slash
and use a monotonic clock for every visit. `share()` gives another handle
to the same owners. Release each handle once. Calls on an occupied owner
fail with `pulse.Error.Busy` while other keys remain available. A callback
runs outside the directory lock. Keep it short.

1. Authenticate the HTTP request. A private owner key locates the application
   state. Use unpredictable, independent values for the owner key, page
   ticket and forgery token. The ticket will appear in the HTML.
2. Mount a `pulse.Session<S>` as usual. Call
   `pages.open(key, now, root, ticket, move session, title)` to obtain
   the initial HTML for your layout. It prepares the document before
   publishing the owner. Only the connected root belongs to this API.
   The application controls its layout, scripts, cache policy and cookies.
3. A subsequent authenticated GET can use `pages.document(key, now)`.
   A native form calls `pages.post(key, now, expected, update)`. Validate
   the forgery token and input before returning the proposed transition.
   Use a separate authorization check before any external work. Choose
   whether to use the returned HTML or redirect after a successful update.
4. To terminate a page call `close(key)`. `prune(now)` reclaims idle pages,
   and `metrics()` reports counts without tickets or application data.
   Expiry also applies on access. Revoke application credentials separately.

## Attach the published client

The [example](../../../examples/pulse/tally/main.blood) implements the
`channels.SocketHandler` interface. Authenticate the connection before
returning its identity and check the Origin header independently from
the URL inside the join.

- Pass the identity, peer ID, clock, packet and a policy to
  `pages.join(key, id, now, packet, authorize)`. The adapter validates the
  origin of the submitted URL, root and ticket. Your policy receives the
  decoded request, connection and session. Authorize the exact destination,
  actor and forgery token on **every** join. Returning false rejects it.
- A successful join sends a complete render. Overlapping peers are rejected
  by default. Only choose `pulse.Overlap.Resume` when your policy verifies
  proof that this is a replacement for the same browser. The previous peer
  loses its access only after a successful replacement.
- Pass subsequent packets to `pages.handle(key, id, now, packet, handle)`.
  The handler receives the typed Pulse event or history change, current
  state and frame. Validate event names, parameters and destinations there.
  Administrative acknowledgments stay inside the adapter. Deliver the
  resulting `channels.Action` to that peer.
- For server changes call `pages.push(key, id, now, expected, update)`
  and deliver the returned push to that peer. Both the membership and
  revision must still match. Drop obsolete results instead of replaying
  them against a new revision.
- Call `pages.leave(key, id)` on departure. The next join recovers the
  last committed render. A disconnected native post is rejected while
  a peer is still attached, so it cannot silently advance that peer's state.

A native post accepts render-only transitions. Commands require a
connected client. A stale version, failed handler or failed encoding
leaves the previous render available. This guarantee covers in-memory
Pulse state. It cannot roll back a database write or guarantee socket
delivery. A new browser join does not replay old commands.

## Reply to a hook without rendering

A browser hook can ask for a value from the current page. For example,
`this.pushEvent("count", {}, callback)` can read an existing tally.
Dispatch the selected message on the same ordered lane as page events.

```blood
let action = pages.query(key, id, now, packet, "count", { event, mounted =>
    if event.target.is_some() { fail phxview.Error.UnknownTarget }
    [mounted.state().count]
})?
```

[`Pages.query`](query.blood) requires a joined peer, the correct root and
a matching hook name. A component ID resolves to its current key before
the callback. Check the target and payload against your application
policy. The callback borrows the current session. Its JSON result reaches
only the caller. Use an object or array to preserve false, zero or empty
string values in the stock client.

A query reserves one page while the callback runs. It leaves the page
state, rendered rows, revision and component IDs intact. Use
`pages.handle` for a mutation, command or new render. If you own the
session directly, `projection.query(session, packet, name, answer)`
performs the same protocol checks and returns a channel payload.
You supply the connection and authorization checks in that case.

## Return work to a connected page

A slow calculation can leave the browser free to edit the page.
[Capture](completion.blood) selects an input while the peer owns
the page, then releases the page before returning.

```blood
let (target, input) = pages.capture(key, peer, now, { state => state.count })?
let ticket = jobs.start(input, now)?
```

Here `jobs` is a [bounded work queue](../jobs.blood). Store the ticket
and opaque `phxview.PageRef` together in bounded server memory only
after admission. The target contains a private owner key. Keep it out
of logs, workers' public results and browser messages. Cancel work on
departure and discard expired entries. The runtime-local identity
distinguishes two joins that reused the same numeric peer ID. It cannot
authorize a request.

On the channel owner's turn, retrieve the result and recheck the viewer's
access. Pass the current peer ID, a fresh monotonic time and a short
callback that validates state and builds the next transition.

```blood
let pushes = pages.complete(target, peer, now, { state, previous =>
    show_result(state, previous, result)?
})?
let action = channels.Action { pushes: move pushes }
```

- `pulse.Error.Gone` means the owner is unavailable. `NotJoined` includes
  a replacement connection. `Stale` means another transition won. Discard
  obsolete work. On `Busy` the application can keep the same target and
  result for a bounded retry. Never retarget old work to the latest page.
- Capture and completion each borrow one page. Other events can run
  between them, including another capture. A successful transition
  invalidates all outstanding results for the previous revision.
- Deliver all pushes in order to the same membership. A history patch
  comes before its diff. If delivery fails after commit, recover with a
  fresh join and a full render. Replaying the command can duplicate a
  side effect.

For an immediate server change with a known peer and revision,
`pages.pushes(key, peer, now, expected, update)` produces the same
packet batch without capturing a target. See the
[queue, navigation and replacement tests](completion_tests.blood).

## Attach a file form

[FormFiles](FORM_FILES.md#attach-the-form-to-a-page) adds several independent single-file controls to one root. The owner holds transfer bytes separately from the rendered state. Successful rejoin restores empty file controls.

## When to own the projection

The registry is bounded, in memory and local to a process. The title is
the initial title for each join. Use [`Projection`](README.md) and
[`pulse.Owners`](../registry.blood) directly for multiple independent
roots, navigation across owners, application-defined lifecycle hooks,
component uploads or state that needs an explicit cleanup callback on
expiry. [Field log](../../../examples/pulse/phoenix/) exercises those
lower-level pieces.

[Native tests](pages_tests.blood) cover policy refusal, overlapping
connections, stale events, push delivery, expiration and failed updates.
[Chromium checks](../../../tests/pulse/tally.test.mjs) exercise real HTTP
forms and the unmodified Phoenix client.
