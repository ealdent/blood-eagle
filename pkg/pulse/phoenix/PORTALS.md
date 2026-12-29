# Show LiveView controls elsewhere in a page

A portal keeps a control under its original LiveView while placing the rendered element in a different part of the document. The [Field log layout](../../../examples/pulse/phoenix/render.blood) has an empty destination above the main view. Opening a long review [adds the shortcuts](../../../examples/pulse/phoenix/sections.blood). Leaving the review removes them.

The [LiveView 1.2 component](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/lib/phoenix_component.ex#L3544-L3605) emits an inert template with one identified element inside. [The stock client](https://github.com/phoenixframework/phoenix_live_view/blob/v1.2.0/assets/js/phoenix_live_view/dom_patch.ts#L865-L914) creates or patches that element at the destination. Local commands run in the browser. A click with a component target still reaches the original channel.

## Choose a destination

Put a unique target outside the changing content, for example `<div id="toolbar"></div>` in the layout. Build the template wherever the controls logically belong.

```blood
let buttons = phxview.Portal.new("order-actions", .Id("toolbar"))?
let tools = buttons.template { body =>
    body.element("button", [
        ("type", "button"), ("phx-click", "refresh"), ("phx-target", "#orders-list"),
    ], "Refresh orders")
}?
```

The template's ID is `order-actions`. Its only root is a div with ID `portal-order-actions`. Use `buttons.container_id()` to obtain it. Both IDs must be unique across the document. Omit the second argument to target the end of `body`. The adapter accepts a stable ID or `body` and rejects arbitrary CSS selectors, self-targets and invalid names. The source must start with an ASCII letter, use only letters, digits, underscores and hyphens, and fit in 89 bytes. The target ID has the same syntax and a 96-byte limit.

Use the supplied HTML buffer to write elements and text. Blood's HTML package keeps template contents in a restricted context. Inserting a prebuilt HTML fragment there fails validation. Compute any URLs or command attributes using checked helpers before writing the controls. Callback failures propagate.

## Provide an ordinary path

Template content is invisible before the LiveSocket joins and when no script runs. Keep essential navigation or a working form in the ordinary page. To render controls at their original position, call `buttons.in_place` with the same kind of callback. Include a native action or `href` for interactive elements. A server that offers JavaScript can still receive a visit with scripting disabled.

In Field log the portal only augments a connected review with more than eight sightings. **Jump to section** opens a keyboard-accessible dialog using local commands. **Show first sighting** targets the existing review component and sends a stream insert. Ordinary links and forms remain usable without that enhancement.

[Blood tests](portal_tests.blood) verify the HTML, restricted context and identifier checks. [Chromium checks](../../../tests/pulse/phoenix.test.mjs) cover focus, a server event from the destination and cleanup across navigation over WebSocket and long polling. A WebSocket case also interrupts the connection while a dialog is open.
