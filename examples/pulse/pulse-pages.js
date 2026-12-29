// A mounted Pulse editor writes one local address into each response.
// Keep history entries small. Only read actions may ever be replayed.
export function pulsePages(element, index) {
  function localURL(path) {
    const url = new URL(path, location.href)
    if (typeof path !== "string" || !path.startsWith("/") || path.startsWith("//") ||
        path.includes("\\") || url.origin !== location.origin) {
      throw new Error("Pulse history needs a local page")
    }
    return url
  }
  const base = localURL(index)
  const after = new URL(location.href).searchParams.get("after")
  const home = document.title
  let page, traversing = false

  function current() {
    const marker = element.querySelector("[data-pulse-page]")
    if (!marker) return null
    const {pulsePage: name, pulseId: value, pulseUrl} = marker.dataset
    const url = localURL(pulseUrl)
    if (url.pathname !== base.pathname && !url.pathname.startsWith(base.pathname + "/")) return null
    if (after !== null) url.searchParams.set("after", after)
    return {name, value, back: url.searchParams.get("return_to") === "show",
      address: url.pathname + url.search}
  }

  // A failed save can return the editor with errors. Only a successful
  // change of page should affect history, including on snapshot recovery.
  function applied(patch, action) {
    const to = current()
    if (!to) return
    const state = {pulse: {root: element.id, ...to}}
    const here = location.pathname + location.search
    if (!patch || patch.reset || traversing || action?.trigger !== "click" || to.address === here) {
      if (history.state?.pulse?.address !== to.address || here !== to.address) {
        history.replaceState(state, "", to.address + (here === to.address ? location.hash : ""))
      }
    } else {
      history.pushState(state, "", to.address)
    }
    traversing = false
    const heading = element.querySelector("[data-pulse-page] h2")
    document.title = heading ? heading.textContent + " · " + home : home
  }

  function prepare(values, action) {
    const to = current()
    if (values.get("event") === "refresh" && to?.name === "show") values.set("shown", to.value)
    if (action?.back || action?.element?.dataset.pulseReturn === "show" ||
        (action?.trigger === "submit" && to?.back)) values.set("return_to", "show")
  }

  function restore(event) {
    const to = event.state?.pulse
    // Native fragment navigation has no Pulse state. Leave focus, inputs
    // and the current panel alone when the document path did not change.
    if (current()?.address === location.pathname + location.search && !traversing) return
    if (to?.root !== element.id || to.address !== location.pathname + location.search ||
        !["cancel", "show", "edit", "new"].includes(to.name) ||
        !page.root.connected || element.getAttribute("aria-busy") === "true") {
      // A fresh GET is always safe, even when a write has an uncertain outcome.
      location.reload()
      return
    }
    traversing = true
    if (!page.root.send({name: to.name, value: to.value, back: to.back, trigger: "history"})) {
      location.reload()
    }
  }

  return {
    prepare, applied,
    deferLink(action) {
      return action.element?.tagName === "A" && ["new", "show", "edit", "cancel"].includes(action.name)
    },
    failed() { if (traversing) location.reload() },
    attach(mounted) {
      page = mounted
      applied()
      window.addEventListener("popstate", restore, {signal: page.signal})
    },
  }
}
