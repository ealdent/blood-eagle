// Independent Node and Chromium clients for the generated negotiated listener.
import assert from "node:assert/strict"
import { createHash, X509Certificate } from "node:crypto"
import { once } from "node:events"
import { readFileSync } from "node:fs"
import { connect } from "node:http2"
import { createRequire } from "node:module"
import { join } from "node:path"
import { call } from "../http2/client.mjs"
import { signIn } from "./browser_account.mjs"

const [folder, port, layout] = process.argv.slice(2)
const baseURL = "https://localhost:" + port
const client = connect(baseURL, { ca: readFileSync(join(folder, "ca.pem")), family: 4 })
try {
  await once(client, "connect")
  assert.equal(client.alpnProtocol, "h2")
  assert.ok(client.socket.authorized)
  const requests = await Promise.all(Array.from({ length: 12 }, () => call(client, "/health")))
  assert.equal(new Set(requests.map(r => r.id)).size, 12)
  for (const result of requests) {
    assert.equal(result.status, 200)
    assert.equal(result.body.toString(), "ok")
  }
  const home = await call(client, "/", "GET", null, { accept: "text/html" })
  assert.equal(home.status, 200)
  assert.match(home.body.toString(), /be-voyage/)
  if (layout === "linked") {
    const result = await call(client, "/api/books")
    assert.equal(result.status, 200)
    assert.deepEqual(JSON.parse(result.body).entries, [])
  }
  if (layout === "channels") {
    const denied = await call(client, "/socket/longpoll?vsn=2.0.0")
    assert.equal(denied.status, 200)
    assert.equal(JSON.parse(denied.body).status, 403)
    const opened = await call(client, "/socket/longpoll?vsn=2.0.0&name=reader", "GET", null, { origin: baseURL })
    assert.equal(opened.status, 200)
    assert.equal(JSON.parse(opened.body).status, 410)
  }
  if (layout === "combined") {
    const dashboard = await call(client, "/vitals")
    assert.equal(dashboard.status, 401)
    assert.equal(dashboard.headers["cache-control"], "private, no-store")
  }
} finally {
  client.close()
}

if (process.env.EAGLE_BROWSER === "1" && layout === "combined") {
  const { chromium } = createRequire(new URL("../../examples/client/package.json", import.meta.url))("playwright-core")
  const certificate = new X509Certificate(readFileSync(join(folder, "cert.pem")))
  const key = certificate.publicKey.export({ type: "spki", format: "der" })
  const pin = createHash("sha256").update(key).digest("base64")
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
    args: ["--ignore-certificate-errors-spki-list=" + pin] })
  try {
    const context = await browser.newContext({ baseURL })
    const page = await context.newPage()
    page.setDefaultTimeout(20000)
    await signIn(page, process.env.TEST_MAILBOX, "operator@example.test", baseURL)
    const cookies = await page.context().cookies()
    assert.ok(cookies.some(cookie => cookie.name === "_shop" && cookie.secure && cookie.httpOnly))
    const pageLoad = await page.goto("/vitals")
    assert.equal(pageLoad.status(), 200)
    await page.getByRole("heading", { name: "Request activity" }).waitFor()
    assert.equal(await page.evaluate(() => performance.getEntriesByType("navigation")[0].nextHopProtocol), "h2")
    const joined = new Promise(resolve => page.on("websocket", socket => {
      socket.on("framereceived", ({ payload }) => {
        const [, ref, topic, type, data] = JSON.parse(payload)
        if (ref === "1" && topic === "pulse/book" && type === "phx_reply") {
          resolve({ url: socket.url(), status: data.status })
        }
      })
    }))
    // Surface a failed initial render immediately. A page without the
    // Pulse client never sends the synchronization request.
    const [synced] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith("/pulse/books/events") && r.request().method() === "POST"),
      page.goto("/pulse/books").then(r => assert.equal(r.status(), 200, "mount Pulse books")),
    ])
    assert.equal(synced.status(), 200)
    const reply = await joined
    assert.equal(reply.status, "ok")
    assert.ok(reply.url.startsWith("wss://localhost:" + port + "/socket/websocket?"))
    await page.locator('#book-pulse[aria-busy="false"]').waitFor()
    if (process.env.TEST_ADMISSION === "on") {
      const sample = await page.evaluate(async () => {
        // Issue these together while the signed-in Pulse socket is joined.
        // Only an explicit reservation guarantees a diagnostic slot.
        const paths = ["/pulse/books", "/vitals/metrics.json", "/health"]
        const read = async path => {
          const response = await fetch(path, {cache: "no-store"})
          if (response.status !== 200) throw new Error(path + " returned " + response.status)
          return response.text()
        }
        let last
        for (let i = 0; i < 4; i++) {
          const [page, metrics, health] = await Promise.all(paths.map(read))
          if (!page.includes("book-pulse") || health !== "ok") throw new Error("unexpected response")
          last = JSON.parse(metrics)
        }
        return last
      })
      assert.ok(sample.occupancy.peak_in_flight >= 1)
      assert.ok(sample.routes.some(row => row.route === "/pulse/books" && row.activity.peak >= 1))
    }
    const report = await context.newPage()
    const sampled = await report.goto(baseURL + "/vitals/sockets")
    assert.equal(sampled.status(), 200)
    assert.equal(await report.evaluate(() => performance.getEntriesByType("navigation")[0].nextHopProtocol), "h2")
    await report.waitForFunction(async () => {
      const response = await fetch("/vitals/sockets/metrics.json")
      return response.ok && (await response.json()).inventory.memberships === 1
    }, undefined, { polling: 100, timeout: 10000 })
    const snapshot = await report.evaluate(async () => (await fetch("/vitals/sockets/metrics.json")).json())
    assert.equal(snapshot.inventory.sockets[0].transport, "WebSocket")
    assert.ok(snapshot.counts.joins > 0)
    assert.doesNotMatch(JSON.stringify(snapshot), /operator@example|pulse\/book/)
    console.log("Authenticated over HTTPS, joined Pulse over WSS and observed the subscription via HTTP/2")
  } finally {
    await browser.close()
  }
}
