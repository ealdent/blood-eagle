// Count HTTP payloads or channel packets, including any base64 wrapping
// of binary uploads. Time the browser from choosing through displaying a
// selected entry, then from clicking Save to returning to the list/detail.
import assert from "node:assert/strict"
import { createRequire } from "node:module"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const rounds = Number(process.argv[2])
const chunkSize = Number(process.argv[3])
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
const photo = Buffer.from(Array.from({length: 12288}, (_, i) => i % 256))
const proof = Buffer.from(photo).reverse()
const errors = []
const counts = () => ({up: 0, down: 0, sent: 0, received: 0, chunks: 0})
const modes = ["native", "socket", "http", "poll"]

function trace(page, run) {
  const pending = new Map()
  function packet(payload, sending) {
    let counter = run.phase
    const binary = typeof payload !== "string" || payload[0] !== "["
    if (!binary) {
      const [, ref, topic, event, data] = JSON.parse(payload)
      if (!topic.startsWith("lv:") && !topic.startsWith("lvu:")) return
      const key = topic + "/" + ref
      if (sending) {
        if (!run.phase || (event === "event" && data.event === "refresh")) return
        pending.set(key, counter)
      } else {
        if (event === "phx_reply") {
          counter = pending.get(key)
          if (!pending.delete(key)) return
          if (data.status !== "ok") errors.push("channel error in " + run.mode)
        } else if (event !== "phx_close" || !topic.startsWith("lvu:")) return
      }
    }
    if (!counter) return
    if (binary && sending) counter.chunks++
    counter[sending ? "up" : "down"] += Buffer.byteLength(payload)
    counter[sending ? "sent" : "received"]++
  }
  page.on("pageerror", error => errors.push(error.message))
  page.on("websocket", wire => {
    wire.on("framesent", ({payload}) => packet(payload, true))
    wire.on("framereceived", ({payload}) => packet(payload, false))
  })
  page.on("request", request => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/socket/longpoll") {
      for (const part of request.postData().split("\n")) if (part) packet(part, true)
    }
  })
  page.on("response", response => {
    const request = response.request()
    const path = new URL(response.url()).pathname
    if (path === "/socket/longpoll") {
      if (request.method() === "GET") {
        response.json().then(data => {
          for (const item of data.messages ?? []) packet(item, false)
        }).catch(() => { /* Navigation cancels idle polls. */ })
      }
      return
    }
    const counter = run.phase
    if (!counter || !["document", "fetch"].includes(request.resourceType())) return
    if (request.postData()?.includes("event=refresh")) return
    if (response.status() >= 400) errors.push("HTTP " + response.status())
    counter.sent++
    counter.received++
    // Chromium may omit file bodies in postDataBuffer(). Read the actual
    // request length instead, including boundaries and field headers.
    run.bodies.push(request.allHeaders().then(headers => {
      counter.up += Number(headers["content-length"] || 0)
    }))
    if (response.status() === 200) {
      run.bodies.push(response.body().then(data => { counter.down += data.length }))
    }
  })
  return pending
}

async function open(mode) {
  const connected = mode === "socket" || mode === "poll"
  const context = await browser.newContext({baseURL, javaScriptEnabled: mode !== "native"})
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  if (mode === "poll") await page.addInitScript(() => { window.WebSocket = undefined })
  const model = connected ? "scan" : "note"
  const run = {page, context, mode, connected, model, path: "/pulse/" + model + "s", bodies: [], phase: null}
  run.pending = trace(page, run)
  return run
}

async function sample(run, count, i) {
  const {mode, page, connected, model, path} = run
  const title = mode + "-" + count + "-" + i
  assert.equal((await page.goto(path + "/new")).status(), 200)
  if (connected) await page.locator("[data-phx-main].phx-connected").waitFor()
  const input = field => page.locator('input[name="' + model + '[' + field + ']"]')
  await input("title").fill(title)
  const save = await page.getByRole("button", {name: "Save " + model, exact: true}).elementHandle()
  const choose = counts()
  const write = counts()
  const selected = count === 1 ? [["photo", photo]] : [["photo", photo], ["proof", proof]]
  const handles = await Promise.all(selected.map(([name]) => input(name).elementHandle()))
  run.phase = choose
  const start = performance.now()
  for (const [n, [name, buffer]] of selected.entries()) {
    const handle = handles[n]
    await handle.setInputFiles({name: name + ".bin", mimeType: "application/octet-stream", buffer})
    if (connected) {
      await page.waitForFunction(el => el.dataset.phxActiveRefs && !el.classList.contains("phx-change-loading"), handle)
    }
  }
  const ready = performance.now()
  run.phase = write
  if (mode === "native") {
    await Promise.all([
      page.waitForURL(url => /^\/notes\/\d+$/.test(url.pathname), {waitUntil: "domcontentloaded"}),
      save.evaluate(el => el.click()),
    ])
    assert.ok((await page.locator("main").innerText()).includes(title))
  } else {
    await save.evaluate(el => el.click())
    await page.waitForFunction(title => Array.from(document.querySelectorAll("article a")).some(
      item => item.textContent.trim() === title), title)
  }
  const done = performance.now()
  await Promise.all(run.bodies)
  run.bodies.length = 0
  run.phase = null
  // Playwright can expose a long-poll body just after Chromium has
  // applied the diff. The request reference identifies its phase.
  const cutoff = performance.now() + 3000
  while (run.pending.size && performance.now() < cutoff) {
    await new Promise(resolve => setTimeout(resolve, 10))
  }
  assert.equal(run.pending.size, 0)
  assert.equal(choose.chunks, 0)
  assert.equal(choose.sent, connected ? count : 0)
  assert.equal(choose.received, choose.sent)
  assert.equal(write.chunks, connected ? count * Math.ceil(photo.length / chunkSize) : 0)
  assert.ok(write.up >= count * photo.length, JSON.stringify({mode, write}))
  assert.ok(write.down > 0)
  assert.deepEqual(errors, [])
  return {mode, count, i, choose, write, choose_ms: ready - start, write_ms: done - ready}
}

try {
  const readers = []
  for (const mode of modes) readers.push(await open(mode))
  const samples = []
  for (let i = 0; i <= rounds; i++) {
    for (const count of i % 2 ? [2, 1] : [1, 2]) {
      for (let n = 0; n < readers.length; n++) {
        const row = await sample(readers[(i + n) % readers.length], count, i)
        if (i) samples.push(row)
      }
    }
  }
  for (const {context} of readers) await context.close()
  console.log(JSON.stringify({chromium: browser.version(), samples}))
} finally {
  await browser.close()
}
