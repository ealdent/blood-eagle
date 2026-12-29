# Vitals dashboard

`vitalsview.page` turns a [Vitals snapshot](../README.md) into a complete
HTML document. It uses the [shared dashboard frame](../../views/dashboard.blood)
and the Voyage and Wayfinder artwork. It works without scripts, external
fonts or requests for assets. The default palette follows the browser.

```blood
let report = meter.snapshot()
let document = vitalsview.page(report, vitalsview.Options {
    detail: "Bookshop · This process",
    refresh: "/ops",
    json: "/ops/metrics.json",
    metrics: "/ops/metrics",
})?
http.Response.html(200, move document)
```

[Reported failures](../README.md#separate-failure-causes-from-response-codes)
are optional. The note under the table counts original causes. A route
with any explicit failures shows its own counts below its method and
pattern. The 4xx and 5xx columns always count final application statuses.
A missing route normally contributes only to the totals.

A snapshot with [worker admission data](../README.md#distinguish-refused-work-from-failed-handlers)
adds a Refused column and a note about the last limit reached. Each row
combines the same route's pre-dispatch refusals and application counts.
A refusal leaves the 5xx count and latency histogram unchanged.
When the meter [watches a request body budget](../README.md#see-when-a-request-body-fills-the-budget),
the page also shows the bytes held, their limit and the count of
requests refused by this limit. These refusals can overlap with
the Refused column.

[Unfinished uploads](../README.md#diagnose-unfinished-uploads)
have a separate note after the first refusal. The byte counts there
describe the last decision. These requests never reach the worker
lane, so the Refused column stays unchanged.

Authorize the viewer **before** copying a sample. Protect all three
routes and prevent shared caching. Declared route patterns, status
counts, delays and load can be sensitive. Rendering never registers
a route, starts a task, acquires a lock on the meter or makes a request.
A site using JSON or Prometheus alone can depend only on `vitals`.

The default links are `/vitals`, `/vitals/metrics.json` and
`/vitals/metrics`. The HTML encoder checks all links as local URLs and
escapes text including route labels. Set `action` to add a link for the
application, such as the [monitor example's delay probe](../../../examples/monitor/main.blood).
It should be safe to follow with a GET. The default page only links
to Refresh and the two exports.

Set `sockets: .Some("/ops/sockets")` to link to a separate local
[socket inventory](../../channels/diagnostics/view/). The link has
no effect on collection, authorization or routing.

The active count includes an in-progress dashboard request when the
observer also covers this route. The next refresh includes its completed
response. Mean times include middleware and handler work. The maximum
delay column shows a dash for routes with no worker samples.

```sh
blood test pkg/vitals/view
blood build monitor.main --dev -o build/monitor
python3 tests/monitor/browser.py build/monitor
```
