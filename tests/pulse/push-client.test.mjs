import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import test from "node:test"

const source = readFileSync(new URL("../../examples/pulse/pulse-push.js", import.meta.url))
const { watchPulse } = await import("data:text/javascript;base64," + source.toString("base64"))
const topic = "pulse/book"
const reply = ["1", "1", topic, "phx_reply", {status: "ok"}]
const refresh = [null, null, topic, "refresh", {}]

function fixture(t, offline = false) {
  const wires = []
  const page = new EventTarget()
  const controller = new AbortController()
  const state = { reads: 0, wires, page, controller }
  const doc = { hidden: false }
  class Wire {
    constructor(url) {
      this.url = url
      this.sent = []
      this.closed = false
      wires.push(this)
    }
    open() { this.onopen() }
    send(value) { this.sent.push(JSON.parse(value)) }
    deliver(packet) { this.onmessage({ data: JSON.stringify(packet) }) }
    close() { this.closed = true }
  }
  const replacements = {
    document: doc, window: page, location: new URL("https://example.test/account/pulse/books?after=7"),
    WebSocket: offline ? undefined : Wire,
  }
  for (const [key, value] of Object.entries(replacements)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { value, configurable: true })
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, key, previous)
      else delete globalThis[key]
    })
  }
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] })
  t.mock.method(Math, "random", () => 0.5)
  const invalidate = () => { state.reads++ }
  watchPulse({ invalidate, signal: controller.signal }, topic)
  t.after(() => controller.abort())
  return state
}

test("join closes the mount race and bursts cost one read", t => {
  const state = fixture(t)
  const [wire] = state.wires
  const target = new URL(wire.url)
  assert.equal(target.origin, "wss://example.test")
  assert.equal(target.pathname, "/socket/websocket")
  assert.deepEqual(Object.fromEntries(target.searchParams), { vsn: "2.0.0", name: "pulse" })
  wire.open()
  assert.deepEqual(wire.sent, [["1", "1", topic, "phx_join", {}]])
  wire.deliver(reply)
  t.mock.timers.tick(75)
  assert.equal(state.reads, 1)
  wire.deliver(["9", null, topic, "refresh", {}])
  wire.deliver([null, null, "pulse/other", "refresh", {}])
  wire.deliver([null, null, topic, "other", {}])
  t.mock.timers.tick(100)
  assert.equal(state.reads, 1)
  for (let i = 0; i < 500; i++) wire.deliver(refresh)
  t.mock.timers.tick(74)
  assert.equal(state.reads, 1)
  wire.deliver(refresh)
  t.mock.timers.tick(1)
  assert.equal(state.reads, 2)
  document.hidden = true
  wire.deliver(refresh)
  t.mock.timers.tick(120)
  assert.equal(state.reads, 2)
  document.hidden = false
  wire.deliver(refresh)
  state.controller.abort()
  assert.equal(wire.closed, true)
  t.mock.timers.tick(90000)
  assert.equal(state.wires.length, 1)
  assert.equal(state.reads, 2)
})

test("lost heartbeat reconnects once, stale events are ignored and a restored page rejoins", t => {
  const state = fixture(t)
  const [one] = state.wires
  one.open()
  one.deliver(reply)
  t.mock.timers.tick(15000)
  assert.deepEqual(one.sent.at(-1), [null, "2", "phoenix", "heartbeat", {}])
  one.deliver([null, "2", "phoenix", "phx_reply", {status: "ok"}])
  t.mock.timers.tick(15000)
  assert.equal(one.sent.at(-1)[1], "3")
  t.mock.timers.tick(15000)
  assert.ok(one.closed)
  one.onerror()
  one.onclose()
  t.mock.timers.tick(1000)
  assert.equal(state.wires.length, 2)
  const two = state.wires[1]
  two.open()
  two.deliver(reply)
  t.mock.timers.tick(75)
  const reads = state.reads
  one.deliver(refresh)
  t.mock.timers.tick(6000)
  assert.equal(state.reads, reads)
  state.page.dispatchEvent(new Event("pagehide"))
  assert.ok(two.closed)
  t.mock.timers.tick(60000)
  assert.equal(state.wires.length, 2)
  state.page.dispatchEvent(new Event("pageshow"))
  state.page.dispatchEvent(new Event("pageshow"))
  assert.equal(state.wires.length, 3)
})

test("deadlines and rejected joins keep polling on one timer", t => {
  const state = fixture(t)
  t.mock.timers.tick(8000)
  assert.ok(state.wires[0].closed)
  t.mock.timers.tick(1000)
  const two = state.wires[1]
  two.open()
  two.deliver(["1", "1", topic, "phx_reply", {status: "error"}])
  assert.ok(two.closed)
  t.mock.timers.tick(2000)
  assert.equal(state.wires.length, 3)
  t.mock.timers.tick(2000)
  t.mock.timers.tick(75)
  assert.equal(state.reads, 1)
  state.wires[2].onmessage({ data: "not json" })
  assert.ok(state.wires[2].closed)
  state.controller.abort()
  t.mock.timers.tick(60000)
  assert.equal(state.reads, 1)
  assert.equal(state.wires.length, 3)
})

test("without WebSocket, HTTP remains available until the page closes", t => {
  const state = fixture(t, true)
  t.mock.timers.tick(5000)
  t.mock.timers.tick(75)
  assert.equal(state.reads, 1)
  state.controller.abort()
  t.mock.timers.tick(10000)
  assert.equal(state.reads, 1)
  assert.equal(state.wires.length, 0)
})
