// Each reader uses its generated page unchanged. A separate HTTP client
// writes a new row to each resource at the same phase of the poll cycle.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { setTimeout as wait } from "node:timers/promises"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const context = await browser.newContext({baseURL})
const samples = Number(process.argv[2])
const idle = Number(process.argv[3])
const phoenix = process.env.EAGLE_PHOENIX === "1"
const warmup = 2
const newCounts = () => ({refreshes: 0, hints: 0, socket_messages: 0, socket_bytes: 0, request_bytes: 0, reply_bytes: 0})
const errors = []
const bodies = []
let phase = "mount"

async function open(resource) {
  const page = await context.newPage()
  const data = {mount: newCounts(), idle: newCounts(), warmup: newCounts(), measured: newCounts()}
  const path = "/pulse/" + resource
  const events = baseURL + path + "/events"
  const connected = phoenix && resource === "notes"
  const reader = {page, resource, data, assets: {}}
  let joined, updated
  const firstDiff = new Promise(resolve => { updated = resolve })
  page.on("pageerror", error => errors.push(error.message))
  page.on("request", request => {
    if (request.url() !== events) return
    const body = request.postData() || ""
    if (new URLSearchParams(body).get("event") !== "refresh") errors.push("unexpected form submission")
    data[phase].refreshes++
    data[phase].request_bytes += Buffer.byteLength(body)
  })
  page.on("response", response => {
    if (phoenix && ["document", "script"].includes(response.request().resourceType())) {
      const asset = new URL(response.url()).pathname
      bodies.push(response.body().then(bytes => { reader.assets[asset] = bytes.length }))
    }
    if (response.url() !== events) return
    const bucket = data[phase]
    if (response.status() !== 200) errors.push("refresh failed")
    bodies.push(response.body().then(bytes => { bucket.reply_bytes += bytes.length }))
  })
  page.on("websocket", wire => {
    for (const event of ["framesent", "framereceived"]) {
      wire.on(event, ({ payload }) => {
        const count = data[phase]
        count.socket_messages++
        count.socket_bytes += Buffer.byteLength(payload)
        if (event === "framereceived") {
          const [, , topic, type, body] = JSON.parse(payload)
          if (type === "refresh") count.hints++
          if (connected && topic.startsWith("lv:") && type === "phx_reply") {
            if (body.status !== "ok") errors.push("page reply rejected")
            if (body.response?.rendered) joined = true
            else if (joined) updated()
          }
        }
      })
    }
  })
  const ready = connected ? firstDiff : resource === "books" && page.waitForResponse(events)
  await page.goto(path)
  if (ready) await ready
  const root = page.locator(connected ? "[data-phx-main].phx-connected" : "#" + resource.slice(0, -1) + "-pulse")
  await root.waitFor()
  assert.equal(await root.locator("article").count(), 20)
  assert.equal(await page.evaluate(() => document.hidden), false)
  return reader
}

async function writeAndObserve(reader, title) {
  const {page, resource} = reader
  assert.equal(await page.evaluate(() => document.hidden), false)
  // Observe actual DOM insertion. Use the same monotonic clock at the
  // writer and when Playwright returns the browser's acknowledgement.
  await page.evaluate(text => {
    const root = document.querySelector("[data-live-version], [data-phx-main]")
    window.rendered = new Promise(resolve => {
      const mutation = new MutationObserver(() => {
        if (root.textContent.includes(text)) {
          mutation.disconnect()
          resolve()
        }
      })
      mutation.observe(root, { childList: true, subtree: true, characterData: true })
    })
  }, title)
  const observed = page.evaluate(() => window.rendered).then(() => performance.now())
  const start = performance.now()
  const response = await context.request.post("/api/" + resource, {data: {title}})
  const accepted = performance.now()
  assert.equal(response.status(), 201)
  await response.dispose()
  const drawn = await observed
  return {response_ms: accepted - start, display_ms: drawn - start}
}

function stats(rows, resource) {
  const values = rows.map(row => row[resource].display_ms).sort((a, b) => a - b)
  const at = p => values[Math.ceil(p * values.length) - 1]
  return {p50_ms: at(0.5), p95_ms: at(0.95), max_ms: values.at(-1)}
}

try {
  const push = await open("books")
  const poll = await open("notes")
  phase = "idle"
  const begin = performance.now()
  await wait(idle * 1000)
  const idleMs = performance.now() - begin
  phase = "warmup"
  if (phoenix) {
    assert.equal(poll.data.idle.refreshes, 0)
  } else {
    assert.ok(push.data.idle.refreshes < poll.data.idle.refreshes)
    // Start at a poll boundary. Spread arrivals over the next five seconds.
    // Both requests have to be visible before the next pair is admitted.
    await poll.page.waitForResponse(baseURL + "/pulse/notes/events")
  }
  const rows = []
  for (let n = -warmup; n < samples; n++) {
    if (n === 0) phase = "measured"
    const delay = 100 + ((n + warmup) * 1799) % 4700
    await wait(delay)
    const title = "New item " + (n + warmup)
    const readers = n % 2 === 0 ? [push, poll] : [poll, push]
    const pair = await Promise.all(readers.map(async reader => [reader.resource, await writeAndObserve(reader, title)]))
    if (n >= 0) rows.push({delay_ms: delay, ...Object.fromEntries(pair)})
  }
  await Promise.all(bodies)
  assert.equal(push.data.measured.hints, samples)
  if (phoenix) {
    assert.equal(poll.data.measured.refreshes, 0)
    assert.equal(poll.data.measured.hints, samples)
  } else assert.equal(poll.data.measured.socket_messages, 0)
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({
    warmup, idle_ms: idleMs, browser: browser.version(),
    books: {mode: "push", ...stats(rows, "books"), ...push.data},
    notes: {mode: phoenix ? "phoenix" : "poll", ...stats(rows, "notes"), ...poll.data},
    ...(phoenix && {decoded_asset_bytes: {books: push.assets, notes: poll.assets}}),
    samples_by_pair: rows,
  }))
} finally {
  await browser.close()
}
