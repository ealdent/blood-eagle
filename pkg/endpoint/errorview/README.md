# Error pages for an endpoint

Add the `errorview` package to choose an HTML, JSON or plain text body for routing failures and otherwise empty application errors. The standard view uses HTTP reason phrases. The [listener example](../../../examples/transports/main.blood) shows the same handlers with and without this layer.

```blood
provide { Site, errorview.Standard, errorview.Render(.Html), endpoint.Silent } {
    endpoint.serve_bounded(port, table(), endpoint.defaults())?
}
```

The standard HTML response uses the [Blood Eagle error page](../../views/error_page.blood)
with a local link to `/`. Its longship and status digits are inline SVG.
A site mounted below `/` can return `views.error_page(problem.status, "/library")`
from its own HTML renderer and pass the result's HTML string to the view.
Text and JSON keep the public status messages.

The wrapper calls the underlying site's middleware and action normally. On a routing error it replaces Blood's plain status message before calling the site's `unmatched` hook. The site can still replace that reply. After middleware unwinds, an untyped, empty 400–599 response opts in to rendering. A handler can do this with `http.Response.empty(404)`. Existing bodies, explicit content types, success responses and representation metadata such as an ETag or Content-Encoding are left alone. The site's `before_send` hook sees the selected response. The observer receives its status and logical body size. HEAD suppression happens on the wire.

Negotiation uses the request's Accept header. The preferred format breaks ties and is also the fallback if the client offers no supported format. The original error status takes priority over returning a new 406. The layer adds Vary for Accept and defaults to Cache-Control no-store. It preserves existing cache policy, cookies, Allow, authentication challenges and Retry-After.

## Replace the body

Provide a custom `View` in place of `errorview.Standard`. Return an already encoded string for the selected format or `.None` to use the standard message. No exception, request data or diagnostic strings enter this interface. Use an HTML renderer for any dynamic HTML and a JSON encoder for JSON.

```blood
layer Books: errorview.View {
    fn body(problem: errorview.Problem) -> Option<str> {
        if problem.format == .Text && problem.status == 404 {
            return .Some("No book. Request ${problem.request_id}.")
        }
        .None
    }
}
```

An application can also call `errorview.render(req, mut tx, .Json)` from an error branch to deliberately replace an existing error message. It still respects validators, digests, content encoding, disposition, length and range headers. Make the choice before adding these headers.

Rendering is synchronous, including on a listener-side miss or inline handler. Keep it short and free of blocking work. The layer only handles responses that reach the endpoint. Parser failures, admission refusals and process traps are outside its boundary.

Run `blood test pkg/endpoint/errorview` for negotiation, privacy, middleware and application overrides. The [transport checks](../../../tests/transports/listener.py) also exercise HEAD and routing errors over TCP.
