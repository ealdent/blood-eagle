# Socket dashboard

`socketview.page` renders a [diagnostics snapshot](../) as HTML. Each
request reads one sample. The component uses the shared dashboard,
the Beacon illustration and the same icons and color settings as the
[Vitals request report](../../../vitals/view/). It needs no script,
font download or external image.

```blood
let snapshot = meter.snapshot()
let markup = socketview.page(snapshot, socketview.Options {
    refresh: "/ops/sockets",
    json: "/ops/sockets.json",
    metrics: "/ops/sockets.txt",
    requests: .Some("/ops/requests"),
})?
http.Response.html(200, move markup)
```

Authorize the caller before taking a snapshot. Render on an HTTP worker.
Protect the page, JSON and Prometheus exports equally. Set private cache
policy at the HTTP boundary. The [inspector](../../../../examples/inspector/)
uses the default links `/_inspect`, `/_inspect.json` and `/metrics`.
The optional `requests` link can lead back to another local report. The
renderer checks link destinations as local URLs.

## Link to one socket or membership

Individual reports are optional. With `details: .Some("/ops")`, a socket
row links to `/ops/peers/{id}/view`. Each committed join on that page
links to `/ops/memberships/{id}/view`. A membership points back to its
owning socket even if the inventory has omitted the socket.

Register both GET routes. Check access on every request, including
retries. Pass the same options to `socketview.page` and
`socketview.detail(kind, id, reply, options)`. Choose `.Peer` or
`.Membership` and pass the corresponding [meter lookup](../#inspect-one-socket)
as `reply`. A pending sample has a manual refresh link. The
[example](../../../../examples/inspector/main.blood) also requests a
single automatic refresh with an HTTP header. Set `answer_ms` long
enough for that retry. Bounded slots are shared by all operators.

Each row identifies a connection or a subscription by a local number.
Correlate channel and socket IDs with the recent event table. Counts
cover the listener's lifetime, while the event history can roll over.
The socket inventory is sampled on a separate interval. A recent join may
appear in the history before it appears in the inventory. Truncation means
the sample hit an inventory limit. An empty table can also reflect a
sample taken before the first connection.

For a headless service depend on `diagnostics` alone. To provide a
different display, consume the same snapshot with your own renderer.
Neither option changes the observer or its bounds.
