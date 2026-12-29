import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

const source = readFileSync(new URL("../../examples/pulse/pulse-pages.js", import.meta.url))
const { pulsePages } = await import("data:text/javascript;base64," + source.toString("base64"))
const home = "/office/pulse/books"
const id = "17"
const show = home + "/" + id
const edit = show + "/edit?return_to=show"

function fixture(t) {
  const calls = [], reads = [], lifetime = new AbortController()
  const browser = new EventTarget()
  const url = new URL(home + "?after=9", "https://example.test")
  const history = {
    replaceState(state, _, address) { this.state = state; calls.push(["replace", address]); url.href = new URL(address, url).href },
    pushState(state, _, address) { this.state = state; calls.push(["push", address]); url.href = new URL(address, url).href },
  }
  const state = {calls, reads, history, reloads: 0, busy: false, connected: true}
  url.reload = () => state.reloads++
  Object.assign(globalThis, {history, location: url, window: browser, document: {title: "Books"}})
  t.after(() => {
    lifetime.abort()
    for (const key of ["history", "location", "window", "document"]) delete globalThis[key]
  })
  const element = {
    id: "book-pulse",
    getAttribute: key => key === "aria-busy" ? String(state.busy) : null,
    querySelector: key => key === "[data-pulse-page]" ? {dataset: state.panel} : null,
  }
  state.mount = (pulsePage, pulseUrl, pulseId) => { state.panel = {pulsePage, pulseUrl, pulseId} }
  state.mount("cancel", home)
  state.pages = pulsePages(element, home)
  state.pages.attach({
    root: {get connected() { return state.connected }, send(action) { reads.push(action); return true }},
    signal: lifetime.signal,
  })
  state.visit = (address, value) => {
    url.href = new URL(address, url).href
    const event = new Event("popstate")
    event.state = value
    browser.dispatchEvent(event)
  }
  return state
}

test("only page links can wait for a read, never a write or button", t => {
  const { pages } = fixture(t)
  const allow = (name, tagName) => pages.deferLink({name, element: {tagName}})
  for (const name of ["show", "edit", "new", "cancel"]) {
    assert.equal(allow(name, "A"), true)
    assert.equal(allow(name, "BUTTON"), false)
  }
  for (const name of ["create", "update", "delete", "close", "other"]) {
    assert.equal(allow(name, "A"), false)
  }
})

test("Pulse keeps the cursor and advances history only after rendering a new panel", t => {
  const ui = fixture(t)
  ui.mount("show", show, id)
  ui.pages.applied({}, {trigger: "click"})
  const refresh = new URLSearchParams({event: "refresh"})
  ui.pages.prepare(refresh)
  assert.equal(refresh.get("shown"), id)
  ui.mount("edit", edit, id)
  ui.pages.applied({}, {trigger: "click"})
  const saved = new URLSearchParams({event: "update"})
  ui.pages.prepare(saved, {trigger: "submit"})
  assert.equal(saved.get("return_to"), "show")
  ui.pages.applied({}, {trigger: "submit"}) // invalid value, same panel
  ui.mount("show", show, id)
  ui.pages.applied({}, {trigger: "submit"})
  ui.mount("cancel", home)
  ui.pages.applied({reset: true}, {trigger: "click"})
  assert.deepEqual(ui.calls, [
    ["replace", home + "?after=9"], ["push", show + "?after=9"],
    ["push", edit + "&after=9"], ["replace", show + "?after=9"], ["replace", home + "?after=9"],
  ])
})

test("history never repeats writes and a busy or disconnected stream falls back to GET", t => {
  const ui = fixture(t)
  const address = show + "?after=9"
  const entry = name => ({pulse: {root: "book-pulse", name, value: id, address}})
  ui.visit(home + "?after=9#note", null)
  assert.equal(ui.reloads, 0)
  for (const event of ["delete", "update", "create"]) ui.visit(address, entry(event))
  ui.busy = true
  ui.visit(address, entry("show"))
  ui.busy = false
  ui.connected = false
  ui.visit(address, entry("show"))
  assert.equal(ui.reloads, 5)
  assert.equal(ui.reads.length, 0)
  ui.connected = true
  ui.visit(address, entry("show"))
  assert.deepEqual(ui.reads.map(action => [action.name, action.value]), [["show", id]])
  ui.pages.failed()
  assert.equal(ui.reloads, 6)
})

test("a panel cannot move the page to an unrelated site or mount", t => {
  const ui = fixture(t)
  ui.mount("show", "/other/books/17", id)
  ui.pages.applied({}, {trigger: "click"})
  ui.mount("show", "//elsewhere.test/17", id)
  assert.throws(() => ui.pages.applied({}, {trigger: "click"}), /local page/)
  assert.equal(ui.calls.length, 1)
})
