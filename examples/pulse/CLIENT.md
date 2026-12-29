# An optional client for Blood Eagle Pulse pages

A Pulse page starts as a document with real controls. Form posts and links still work when scripting is disabled. The server supplies a keyed HTML root and validates every incoming event. A browser that wants incremental updates can use [pulse-client.js](pulse-client.js), a standalone ES module with no imports. Copy the file into the application and serve it as JavaScript. The [Pulse package](../../pkg/pulse/README.md) never runs, loads or requires this module.

The CLI embeds the same source as editable application template data when you pass `--javascript` to `eagle gen.pulse`. It generates one module containing the client and that page's startup code. This is useful for a first list with a Refresh button. When several pages share behavior, serve one copy and import it from the application modules. Importing the client has no side effects.

`PulseRoot` mounts one stateful region. `pulseForm` connects an ordinary form to the update endpoint. For applications that already handle patches, `pulseCommand` runs an individual command from the trusted server response. The HTML `data-live-*` attributes are stable across the package rename.

## Enhance a POST form

Use a form with a same-origin action, method POST, a CSRF token, any application session fields and a hidden `version`. Its normal response is a document or redirect. A request with `Accept: application/json` receives a patch. A minimal module for a refreshable root looks like this.

```js
import { pulseForm } from "/pulse-client.js"

const list = pulseForm(document.getElementById("books"), {
  form: document.getElementById("filters"),
  status: document.getElementById("updates"),
  interval: 5000,
  pendingInputs: 8,
  sync: "sync",
  close: "close",
})
```

Keep the version field and status outside the replaceable regions. Give the status element `role="status"`. The form can wrap the root or sit beside it. Use a wrapping form to bind inputs in the form itself. This adapter handles ordinary URL-encoded fields. Choose a separate transport for files. Folio uses native multipart and an [acknowledged chunk protocol](reading.js).

* Submission sends the current form values, including the submitting button when it belongs to that form. A button belonging to a separate editor never adds itself or that editor's fields implicitly. A binding can override `event`, `target` and `value`. The root supplies `version`. These are application parameters. Reject duplicate fields, invalid targets, missing tokens and stale revisions on the server.
* One request can be in flight per root. The form and root expose `aria-busy`. An input or change can wait behind that request. A second click or submission is declined with a status message. The timeout defaults to 10 seconds.
* A 200 response supplies a patch. A 409 supplies a full reset for a stale request. A 401, 403 or 410 stops enhancement and leaves the native form available. Other failures suspend bindings until a successful refresh. A failed mutation is never replayed by the client.
* Polling is off by default. Use `interval` in milliseconds only with a read-only form action such as refresh. Automatic refresh pauses in hidden tabs. Call `list.refresh()` for a visible-tab refresh or `list.destroy()` to release listeners and timers.
* Optionally name a read-only `sync` event for back/forward cache restoration and a `close` event for a best-effort page exit beacon. Always expire abandoned sessions on the server. Closing a page can lose the beacon.

### Listen for a write

Use a read-only refresh action on the base form. After a notification,
`list.invalidate()` reads now if the root is idle. If a request is
running, it remembers one read, even across a stale-revision reset.
Queued input checks go first. Failures and page suspension discard
pending work. Calling `list.destroy()` aborts `list.signal`, so a
custom subscriber can use the same lifetime as the form.

```js
import { pulseForm } from "/pulse-client.js"
import { watchPulse } from "/pulse-push.js"

const list = pulseForm(document.getElementById("book-pulse"), {
  form: document.querySelector("#controls form"),
  interval: 60000,
})
watchPulse(list, "pulse/book")
```

The [optional adapter](pulse-push.js) joins a Phoenix V2 channel on
`/socket/websocket`. A successful join and each `refresh` event schedule a
read. The adapter groups bursts for 75 ms. The server sends no record
or editor data. Hidden tabs skip automatic reads and catch up on return.
If the socket fails, the adapter checks every five seconds while retrying
the connection. Use a periodic check even when connected to cover missed
writes. The [generator option](../../tools/eagle/README.md#refreshing-a-pulse-list-after-a-write)
embeds both modules in one application file and adds matching server code.

### Bookmark an editor

The generated [page routes](../../tools/eagle/README.md#bookmarking-a-pulse-page)
use [pulsePages](pulse-pages.js) alongside `pulseForm`. Each response
identifies one active panel with `data-pulse-page` and `data-pulse-url`.
The panel advertises a local GET path and one read event. A detail or
edit panel also provides its public ID through `data-pulse-id`.

`pulseForm` calls the optional `onPatch(patch, action)` callback once
after applying an accepted reply and advancing the form revision. The
pages module reads the updated panel then. Clicks add history entries.
Writes and snapshot recovery replace the current entry. Back and Forward
send a read event against the same stream, or fetch the bookmarked page
when the stream is busy or disconnected. Unsaved values, the session
token and the stream ID stay out of history.

The generated Refresh form sets `reconnect` to its read-only event name.
An explicit refresh after a failed save then reads the latest state and
keeps the editor. Only use this option on a dedicated read form. The
optional `deferLink(action)` callback lets a page accept a navigation
click while that read is running. Only the latest matching click survives.
The client checks that the original link is still present and enabled,
and drops it on failure or a reset. No writes queue behind a read.

### Check fields while another request runs

Use `input` and `change` for repeatable checks. Keep writes on explicit submissions or clicks. The client serializes requests for a root so each check uses the previous reply’s revision. Other roots have their own queues.

* `pendingInputs` accepts an integer from 0 through 64. The default is 8. Choose 0 to decline field checks while a request runs.
* Each control and trigger can wait once. Another edit to the same control and trigger replaces its entry and moves it to the back of the queue. For example, an active check followed by left, right, left sends the right field and then the latest left field.
* At capacity the client still accepts replacements. It declines a new control and keeps a message visible after the active checks finish. A queued check captures its event value. When its turn arrives the client reads the current form and invokes `prepare`.
* Removing, replacing or disabling a control discards its waiting checks. A reset, failed request, page suspension or teardown clears the queue entirely.

The former single pending slot lost the right field in the [three-edit browser test](../../tests/pulse/browser.test.mjs). The extra request in this example checks both fields. Typing several characters into one field still needs only one follow-up.

### Include fields from a separate editor

Use the synchronous `prepare(values, action)` option to add fields to the outgoing request. The client copies the base form and applies the binding's event, target and value first. It writes the current root version after the callback returns. A bound action exposes `element`, `source`, `submitter`, `name` and `trigger`. For a delegated field check, `element` carries the binding and `source` is the actual control. Refreshes can omit `action`, and a close or sync command can supply only a name.

```js
const list = pulseForm(document.getElementById("books"), {
  form: document.getElementById("controls"),
  prepare(values, action) {
    if (action?.name !== "save") return
    const editor = action.element.closest("form")
    values.set("book[title]", editor.elements.namedItem("title").value)
  },
})
```

A submit with `enctype="multipart/form-data"` passes a `FormData` object to `prepare`. The submit button's `formenctype` can override the form. A native file in the base form is included only on that form's multipart submit. For a separate editor, append its selected files explicitly. Let the browser set the boundary and content type. Refresh, close, ordinary edits and other URL-encoded requests use `URLSearchParams` and skip file parts. Keep draft values separate from read-only controls when they must stay local until Save.

Place each editor inside a keyed region with its own native method, action and required hidden fields. Keep the base form beside the root. Bind each editor's submit event to `save`. Copy only the fields that operation needs. Check the caller's access to the submitted record again on the server.

## Bind events and component hooks

```blood
let search = pulse.bind(.Input, pulse.Binding { event: "search", debounce_ms: 180 })
let dismiss = pulse.bind(.Keydown, pulse.Binding { event: "dismiss", key: "Escape" })
let control = search.merge(dismiss)
let action = pulse.bind(.Click, pulse.Binding {
    event: "details", value: "7", target: "book-7",
})
let counter = pulse.hook("reading-note", "Note")?
```

Insert the attributes on native elements using Blood's HTML renderer. Give a submit button a real name and value and give a link a real href. The client delegates click, input, change, submit, focus, blur, keydown and keyup. For each trigger `T`, the event name is `data-live-T`. Optional suffixes `-value`, `-target` and `-key` select a fixed value, region key and keyboard key. With no fixed value the client reads the original input or submitter. A checkbox yields "true" or "false".

The client skips composition events, disabled controls and modified or external link clicks. A named target must exist in the same root. A child root handles its own events. The optional `scope` can extend event delegation to an ancestor, for example a surrounding form. If a transport callback returns `false` synchronously, the browser keeps the default action.

### Schedule a control

```blood
let check = pulse.bind(.Input, pulse.Binding { event: "validate", timing: .Some(.Blur) })
let step = pulse.bind(.Keydown, pulse.Binding { event: "move", timing: .Some(.Throttle(100)) })
```

| Timing | Attribute suffix and value | Result |
| --- | --- | --- |
| `.Debounce(180)` | `-delay="180"` | Send the latest value after 180 ms of quiet. |
| `.Blur` | `-delay="blur"` | Send the latest input or change when the control loses focus. |
| `.Throttle(100)` | `-throttle="100"` | Send the first event immediately. Ignore repeats for 100 ms. A different keydown starts a fresh interval. |

The `timing` option takes precedence over the existing `debounce_ms` shortcut. Use whole milliseconds from 1 through 60000. Out-of-range intervals and `.Blur` on other triggers leave the control immediate. These hints reduce browser traffic. Enforce limits again on the server.

Each control and trigger has its own timing state, even under a shared form binding. A submit cancels scheduled timers for that form’s controls. The browser's `form` association takes precedence over nesting. A draft in another editor can continue to the server. Replacing a region clears its timers. A disconnect, reset or destroyed root clears all timers. The optional POST adapter still permits one request per root at a time.

Refresh existing copies of the template before using blur and throttle. Applications using stock LiveSocket can apply [the equivalent attributes](../../pkg/pulse/phoenix/README.md#schedule-an-input) directly to a control.

### Register hooks

The following hook tracks a note length. Register the object under the name used by `pulse.hook`.

```js
const Note = {
  mounted() {
    const input = this.el.querySelector("input")
    const update = () => { this.el.querySelector("output").textContent = Array.from(input.value).length }
    input.addEventListener("input", update, { signal: this.signal })
    update()
  },
  updated() { this.mounted() },
}
```

An element with `data-live-hook` needs a stable, document-unique ID. Each hook has an independent object with `el`, `root`, `key`, `signal` and `pushEvent(name, value, target)`. The target defaults to the hook's region. A write keeping the same key, ID and hook name calls `beforeUpdate`, aborts the old element's signal and calls `updated` on the same object with the new element and signal. A move alone keeps the element. Removal, reset or root destruction calls `destroyed` and releases the listeners. Optional `disconnected` and `reconnected` callbacks follow connection changes. Server events reach `handleEvent(name, data, phase)`. Register only hooks your application trusts.

The `"before"` phase runs on the old hooks before any replacement or removal. Read the old DOM here. A `pushEvent` from this phase waits until the patch completes and is discarded if that element's signal was aborted. The default `"after"` phase runs on the current hooks once the new DOM is ready. Keep a hook on a stable element to observe both phases. Update existing copies of this client before using `pulse.Command.event(name, data, .Before)`.

## Choose a different transport

```js
import { PulseRoot } from "/pulse-client.js"

const panel = new PulseRoot(document.getElementById("books"), {
  connected: false,
  hooks: { Note },
  status: document.getElementById("updates"),
  send({ name, value, target, version, root }) {
    if (socket.readyState !== WebSocket.OPEN) return false
    socket.send(JSON.stringify({ name, value, target, version, root }))
  },
})
```

After authenticating the connection, synchronize the local revision with `session.sync(known)`. Feed the result to `panel.apply(reply)` and call `panel.setConnected(true)`. Call `panel.setConnected(false)` on disconnect to cancel timers and restore normal controls. Use `panel.destroy()` before replacing the whole root. The application owns authentication, transport framing, backpressure, lost acknowledgements and navigation. [Folio's channel adapter](reading.js) uses a join handshake, one pending request per root, bounded reconnect delays and a single retained page.

### Patch format

The first document contains a root ID, a decimal `data-live-version` and direct children with distinct `data-live-key` values. Keys and hook IDs are 1 to 128 ASCII letters, digits, hyphens or underscores. A reply contains a [Patch](../../pkg/pulse/session.blood) or an envelope with `root` and `patch`. A wrong root is rejected. An incremental reply might look like this.

```json
{
  "base": 6, "version": 7, "reset": false,
  "changes": {
    "remove": ["book-2"],
    "write": [{"key": "book-7", "markup": "<article>Chapter 7</article>"}],
    "place": [{"key": "book-7", "before": "book-1"}]
  },
  "commands": [{"kind": "announce", "name": "", "value": "Two books"}]
}
```

An incremental reply must start at the current revision and advance exactly once. An unchanged sync is empty and keeps the same revision. A reset supplies the complete frame, starting with no regions. The client validates the edit script and commands before modifying the root. On a protocol failure, synchronize from a trusted snapshot or reload with GET. Do not retry a mutation automatically.

1. Run each `event-before` on the old hooks in command order. Its `value` is JSON just like an ordinary `event`.
2. Clear all old regions on a reset. Remove listed keys.
3. Replace the contents of existing keyed wrappers and append new wrappers in write order.
4. Apply ordered moves before the given key. An empty `before` moves to the end.
5. Set the revision. Restore focus by stable ID within this root, preserving selection and the focused text draft. Pass `preserveInput: false` to handle drafts in application code.
6. Run each remaining command once in order. A `title` updates the document. Local `push`, `replace` and `redirect` use the browser history or location. A `focus` ID resolves only inside this root. An `announce` value goes into the status element as plain text. An `event` carries a name and JSON-encoded value. An optional `onCommand(command, data)` callback runs after each command in its own phase. Snapshots carry no transient commands.

Only accept HTML from a trusted server renderer. The client inserts HTML fragments. It does no sanitization. Keep arbitrary data in escaped text and attributes, authenticate every endpoint and authorize the selected root and target again on the server. Keep independent roots outside regions that can be rewritten. Use a custom adapter for alternative patch formats or navigation rules.

### Keeping the template in sync

Edit [pulse-client.js](pulse-client.js), then run `node tests/pulse/client-template.mjs --write` from the repository root. The [browser suite](../../tests/pulse/browser.test.mjs) checks that the [generator template](../../pkg/generator/pulse_client.blood) contains the same bytes. [Generated app checks](../../tests/generator/pulse.mjs) exercise both the native form and the enhanced page.
