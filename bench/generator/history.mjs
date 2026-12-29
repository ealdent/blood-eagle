// Alternate readers on the same listener. Time from a programmatic
// anchor click to the URL and the selected panel reaching Playwright.
import assert from "node:assert/strict"
import { createRequire } from "node:module"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const rounds = Number(process.argv[2])
const count = Number(process.argv[3])
const warmup = 2
const errors = []
const totals = () => ({documents: 0, scripts: 0, events: 0, patches: 0, replies: 0, http_up: 0, http_down: 0, socket_up: 0, socket_down: 0})

async function open(mode) {
  const native = mode === "documents"
  const socket = mode === "socket"
  const path = socket ? "/pulse/notes" : "/pulse/books"
  const context = await browser.newContext({baseURL, javaScriptEnabled: !native})
  const page = await context.newPage()
  page.setDefaultTimeout(12000)
  const data = {mount: totals(), warmup: totals(), reads: totals(), refreshes: totals(), runs: []}
  const reader = {page, path, mode, data, phase: "mount", bodies: []}
  let signal
  const initial = new Promise(resolve => { signal = resolve })
  page.on("pageerror", error => errors.push(error.message))
  page.on("response", response => {
    const type = response.request().resourceType()
    const event = new URL(response.url()).pathname === path + "/events"
    if (!event && !["document", "script"].includes(type)) return
    const refresh = event && reader.phase !== "mount" &&
      new URLSearchParams(response.request().postData() ?? "").get("event") === "refresh"
    const acc = refresh ? data.refreshes : data[reader.phase]
    if (event) acc.events++
    else if (type === "document") acc.documents++
    else acc.scripts++
    if (!response.ok()) errors.push("HTTP " + response.status())
    acc.http_up += response.request().postDataBuffer()?.length ?? 0
    reader.bodies.push(response.body().then(body => { acc.http_down += body.length }))
  })
  page.on("websocket", wire => {
    const refreshes = new Set()
    for (const side of ["framesent", "framereceived"]) {
      wire.on(side, ({payload}) => {
        const [, ref, topic, type, body] = JSON.parse(payload)
        if (topic === "phoenix") return
        // Keep the generated one-minute reconciliation policy. Charge
        // that independent timer to its own bucket on both transports.
        if (type === "event" && body.event === "refresh" && reader.phase !== "mount") refreshes.add(ref)
        const acc = refreshes.has(ref) ? data.refreshes : data[reader.phase]
        if (type === "phx_reply") refreshes.delete(ref)
        if (side === "framesent") acc.socket_up += Buffer.byteLength(payload)
        else acc.socket_down += Buffer.byteLength(payload)
        if (!topic.startsWith("lv:")) return
        if (type === "live_patch") acc.patches++
        if (type === "phx_reply") {
          acc.replies++
          if (body.status !== "ok") errors.push("page refused a message")
          if (!body.response?.rendered) signal()
        }
      })
    }
  })
  const ready = native ? null : socket ? initial : page.waitForResponse(baseURL + path + "/events")
  await page.goto(path)
  if (ready) await ready
  await Promise.all(reader.bodies)
  assert.equal(await page.locator("article").count(), count)
  reader.phase = "warmup"
  return reader
}

async function cycle(reader, index) {
  const {page, path, data} = reader
  const row = (index * (count > 1 && count % 7 ? 7 : 1)) % count
  const record = String(row).padStart(2, "0")
  const title = "Field record " + record
  const link = page.getByRole("link", {name: title, exact: true})
  const detail = await link.getAttribute("href")
  assert.equal(detail, path + "/" + (row + 1))
  const times = {}
  const change = async (name, anchor, url, panel) => {
    const visible = page.locator('[data-pulse-page="' + panel + '"]')
    const handle = await anchor.elementHandle()
    assert.equal(await handle.getAttribute("href"), url)
    const nav = page.waitForURL(baseURL + url, {waitUntil: "domcontentloaded"})
    const start = performance.now()
    await handle.evaluate(node => node.click())
    await nav
    await visible.waitFor()
    times[name] = performance.now() - start
    await handle.dispose()
    assert.equal(page.url(), baseURL + url)
    await Promise.all(reader.bodies.splice(0))
    if (panel === "show") {
      assert.equal(await visible.locator("dd").first().textContent(), title)
      assert.equal(await visible.locator("dd").last().textContent(), "Contents of row " + record)
    } else if (panel === "edit") {
      assert.equal(await visible.locator('[name$="[title]"]').inputValue(), title)
    }
  }
  await change("show", link, detail, "show")
  await change("edit", page.getByRole("link", {name: /^Edit (book|note)$/}), detail + "/edit?return_to=show", "edit")
  await change("cancel", page.getByRole("link", {name: "Cancel"}), detail, "show")
  await change("list", page.getByRole("link", {name: /^Back to /}), path, "cancel")
  assert.equal(await page.locator("article").count(), count)
  if (reader.phase === "reads") data.runs.push({row, ms: times})
}

try {
  const readers = []
  for (const mode of ["documents", "http", "socket"]) readers.push(await open(mode))
  const orders = [[0, 1, 2], [2, 1, 0], [1, 2, 0], [0, 2, 1], [2, 0, 1], [1, 0, 2]]
  const result = {browser: browser.version(), warmup, orders}
  for (let i = 0; i < rounds + warmup; i++) {
    for (const n of orders[i % orders.length]) {
      const reader = readers[n]
      if (i === warmup) reader.phase = "reads"
      await cycle(reader, i)
    }
  }
  assert.deepEqual(errors, [])
  for (const {mode, data} of readers) {
    const {documents, events, patches, replies, scripts} = data.reads
    assert.equal(documents, mode === "documents" ? rounds * 4 : 0)
    assert.equal(events, mode === "http" ? rounds * 4 : 0)
    assert.equal(patches, mode === "socket" ? rounds * 4 : 0)
    assert.equal(replies, patches)
    assert.equal(scripts, 0)
    result[mode] = data
  }
  console.log(JSON.stringify(result))
} finally {
  await browser.close()
}
