// Compare two ways to complete the same event through one release image.
// Keep one browser session, alternating which mode runs first in each pair.
import { execFileSync } from "node:child_process"
import { availableParallelism, cpus } from "node:os"
import { basename } from "node:path"
import { start } from "./fixture.mjs"

const binary = process.argv[2] ?? "build/reading"
const samples = Number(process.argv[3] ?? 100)
const suite = process.argv[4] ?? "toggle"
if (!["toggle", "screens", "search"].includes(suite)) throw new Error("Expected toggle, screens or search")
if (!Number.isSafeInteger(samples) || samples <= 0) throw new Error("Expected a positive sample count")

async function measure({ samples, rows, suite }) {
  const html = await (await fetch("/")).text()
  const document = new DOMParser().parseFromString(html, "text/html")
  const csrf = document.querySelector('[name="_csrf_token"]').value
  let version = Number(document.getElementById("revision").value)
  let memo = Number(document.getElementById("memo-version").value)
  const ws = new WebSocket("ws://" + location.host + "/socket/websocket?vsn=2.0.0")
  await new Promise((resolve, reject) => {
    ws.onopen = resolve
    ws.onerror = () => reject(new Error("WebSocket did not open"))
  })
  let seq = 0

  function request(event, payload) {
    return new Promise((resolve, reject) => {
      const ref = String(++seq)
      const timeout = setTimeout(() => reject(new Error("Event deadline")), 5000)
      ws.onmessage = ({ data }) => {
        clearTimeout(timeout)
        const received = performance.now()
        const [, reply, , name, { status, response }] = JSON.parse(data)
        if (reply !== ref || name !== "phx_reply" || status !== "ok") reject(new Error("Bad reply"))
        else resolve({ response, data, received })
      }
      ws.send(JSON.stringify(["1", ref, "pulse:shelf", event, payload]))
    })
  }

  async function toggle(mode) {
    const start = performance.now()
    if (mode === "socket") {
      const { response, data, received } = await request("event", {
        name: "toggle", value: "1", target: "book-1", version,
      })
      if (response.reset || response.version !== ++version ||
          !response.changes.write.some(row => row.key === "book-1")) throw new Error("Missing patch")
      return { ms: received - start, data }
    }
    const result = await fetch("/event", {
      method: "POST", body: new URLSearchParams({ _csrf_token: csrf, version, intent: "toggle:1" }),
    })
    const data = await result.text()
    const ms = performance.now() - start
    if (!result.redirected || !result.ok || !data.includes('data-live-version="' + (++version) + '"')) {
      throw new Error("Missing document")
    }
    return { ms, data }
  }

  async function save(mode) {
    const value = "Chapter " + (1 + memo % 2)
    const start = performance.now()
    if (mode === "socket") {
      const { response, data, received } = await request("memo", { root: "memo", value, version: memo })
      if (response.root !== "memo" || response.patch.reset || response.patch.version !== ++memo ||
          !response.patch.changes.write.some(row => row.key === "saved" && row.markup.includes(value))) {
        throw new Error("Missing note patch")
      }
      return { ms: received - start, data }
    }
    const result = await fetch("/note", {
      method: "POST", body: new URLSearchParams({
        _csrf_token: csrf, version: memo, memo: value, return_to: "/",
      }),
    })
    const data = await result.text()
    const ms = performance.now() - start
    const page = new DOMParser().parseFromString(data, "text/html")
    if (!result.redirected || !result.ok || Number(page.getElementById("revision").value) !== version ||
        Number(page.getElementById("memo-version").value) !== ++memo ||
        page.getElementById("memo-saved").textContent !== value) throw new Error("Missing saved note")
    return { ms, data }
  }

  async function visit(mode, path, cached = false) {
    const marker = path === "/" ? 'id="shelf"' : 'id="progress-screen"'
    const start = performance.now()
    if (mode === "socket") {
      const saved = cached ? { outlet: "screen", path, version } : undefined
      const { response, data, received } = await request("navigate", { path, history: "push", saved })
      if (response.outlet !== "screen") throw new Error("Unexpected outlet")
      if (cached) {
        if (response.restore?.version !== version || response.restore.path !== path || response.markup !== "") {
          throw new Error("Missing restore")
        }
      } else if (!response.markup.includes(marker) || response.markup.includes('id="memo"')) {
        throw new Error("Unexpected screen")
      }
      return { ms: received - start, data }
    }
    const result = await fetch(path)
    const data = await result.text()
    const ms = performance.now() - start
    if (!result.ok || !data.includes(marker) || !data.includes('id="memo"')) throw new Error("Missing document")
    return { ms, data }
  }

  let stream, searchVersion = 0
  async function openSearch() {
    const response = await fetch("/search")
    const page = new DOMParser().parseFromString(await response.text(), "text/html")
    stream = page.querySelector('#search [name="stream"]')?.value
    if (!response.ok || !stream || page.querySelectorAll("#results article").length !== rows) {
      throw new Error("Missing search stream")
    }
  }

  async function details(mode) {
    const incremental = mode === "patch"
    const start = performance.now()
    const reply = await fetch("/search", {
      method: "POST", headers: { Accept: incremental ? "application/json" : "text/html" },
      body: new URLSearchParams({
        _csrf_token: csrf, stream, version: searchVersion, query: "",
        ...(incremental
          ? { event: "details", target: "book-3", value: "book-3" }
          : { event: "search", intent: "book-3" }),
      }),
    })
    const data = await reply.text()
    const ms = performance.now() - start
    const expanded = ++searchVersion % 2 ? "true" : "false"
    if (!reply.ok) throw new Error("Search update declined")
    if (incremental) {
      const patch = JSON.parse(data)
      const [row] = patch.changes.write
      if (patch.reset || patch.version !== searchVersion || patch.changes.write.length !== 1 ||
          row.key !== "book-3" || !row.markup.includes('aria-expanded="' + expanded + '"')) {
        throw new Error("Missing single result patch")
      }
    } else {
      const page = new DOMParser().parseFromString(data, "text/html")
      if (page.querySelectorAll("#results article").length !== rows ||
          Number(page.getElementById("results").dataset.liveVersion) !== searchVersion ||
          page.getElementById("toggle-book-3").getAttribute("aria-expanded") !== expanded) {
        throw new Error("Missing search document")
      }
    }
    return { ms, data }
  }

  const enhanced = suite === "search" ? "patch" : "socket"
  const actions = suite === "screens"
    ? { note: save, progress: mode => visit(mode, "/progress"), list: mode => visit(mode, "/"),
        restore: mode => visit(mode, "/", true) }
    : suite === "search" ? { details } : { toggle }
  const bytes = new TextEncoder()
  const measured = Object.fromEntries(Object.keys(actions).map(name => [name, { [enhanced]: [], form: [] }]))
  try {
    await request("phx_join", { csrf, version, memo, path: "/" })
    for (let i = 3; i < rows; i++) {
      const { response } = await request("event", { name: "add", value: "Book " + i, version })
      if (response.version !== ++version) throw new Error("Missing row")
    }
    if (suite === "search") await openSearch()
    for (let i = -10; i < samples; i++) {
      for (const mode of i % 2 ? [enhanced, "form"] : ["form", enhanced]) {
        for (const [name, action] of Object.entries(actions)) {
          const { ms, data } = await action(mode)
          if (i >= 0) measured[name][mode].push({ ms, bytes: bytes.encode(data).length })
        }
      }
    }
  } finally { ws.close() }
  return measured
}

const git = (...args) => execFileSync("git", args, { encoding: "utf8" }).trim()
const checkout = {
  revision: git("rev-parse", "HEAD"),
  modified: Boolean(git("status", "--porcelain")),
}
const { browser, origin, stop } = await start(binary)
try {
  const results = []
  for (const rows of [3, 40]) {
    const page = await browser.newPage()
    // A same-origin blank resource exercises the browser's own cookie handling
    // without attaching the example's autonomous WebSocket.
    await page.goto(origin + "/reading.css")
    const measured = await page.evaluate(measure, { samples, rows, suite })
    for (const [operation, variants] of Object.entries(measured)) {
      for (const [transport, raw] of Object.entries(variants)) {
        const ordered = raw.map(item => item.ms).sort((a, b) => a - b)
        const quantile = q => ordered[Math.ceil(ordered.length * q) - 1]
        results.push({
          rows, transport: operation !== "note" && suite === "screens" && transport === "form" ? "get" : transport,
          ...(suite !== "toggle" && { operation }),
          count: raw.length, median_ms: quantile(0.5), p95_ms: quantile(0.95),
          mean_response_bytes: raw.reduce((sum, item) => sum + item.bytes, 0) / raw.length, raw,
        })
      }
    }
    await page.close()
  }
  console.log(JSON.stringify({
    checkout, binary: basename(binary), browser: browser.version(), warmup_pairs: 10,
    cpu: cpus()[0]?.model, parallelism: availableParallelism(),
    driver: suite === "search"
      ? "One Chromium client, alternating paired POSTs for a complete search document or one card patch. Response text only, no DOM update."
      : suite === "screens"
      ? "One Chromium client, alternating note saves and visits by POST plus redirect or GET and socket. UTF-8 reply text only, no DOM update."
      : "One Chromium client, alternating pairs of POST plus redirect and WebSocket events. Response text only, no DOM update.",
    results,
  }, null, 2))
} finally {
  await stop()
}
