// Check the generated, application-owned script against a real listener.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { signIn } from "./browser_account.mjs"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const path = "/office/pulse/books"
const eventPath = path + "/events"
const home = process.env.TEST_MAILBOX
const errors = []

function event(action) {
  return response => response.url().endsWith(eventPath) &&
    new URLSearchParams(response.request().postData()).get("event") === action
}

async function open(context, account, { push = true } = {}) {
  const page = await context.newPage()
  page.on("pageerror", e => errors.push(e.message))
  page.setDefaultTimeout(12000)
  if (account && home) await signIn(page, home, account + "@example.test")
  await page.addInitScript(push => {
    if (!push) {
      window.WebSocket = undefined
      return
    }
    const Wire = window.WebSocket
    window.WebSocket = class extends Wire {
      constructor(...args) {
        super(...args)
        window.currentWire = this
      }
    }
  }, push)
  const readings = { events: [], hints: 0, joins: 0, closed: 0 }
  page.on("request", request => {
    if (request.url().endsWith(eventPath)) {
      readings.events.push(new URLSearchParams(request.postData()).get("event"))
    }
  })
  page.on("websocket", wire => {
    wire.on("close", () => readings.closed++)
    wire.on("framereceived", ({ payload }) => {
      const [, ref, topic, type, data] = JSON.parse(payload)
      if (topic !== "pulse/book") return
      if (type === "phx_reply" && ref === "1" && data.status === "ok") readings.joins++
      if (type === "refresh") {
        if (Object.keys(data).length) errors.push("unexpected row data")
        readings.hints++
      }
    })
  })
  const joined = push && page.waitForResponse(event("refresh"))
  await page.goto(path)
  if (push) {
    assert.equal((await joined).status(), 200)
    assert.equal(readings.joins, 1)
    await page.locator('#book-pulse[aria-busy="false"]').waitFor()
  }
  return { page, readings }
}

async function add(page, title) {
  const status = await page.evaluate(async name => {
    const csrf = document.querySelector('#controls [name="_csrf_token"]').value
    const result = await fetch("/api/books", {
      method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ title: name, pin: "test-only", notes: "" }),
    })
    return result.status
  }, title)
  assert.equal(status, 201)
}

async function waitForTitle(page, title) {
  await page.locator("#book-pulse article").filter({ hasText: title }).first().waitFor()
}

try {
  const context = await browser.newContext({ baseURL, viewport: {width: 360, height: 755} })
  const {page, readings} = await open(context, "alice")
  const writer = await context.newPage()
  await writer.goto(path)
  let other
  if (home) other = await open(await browser.newContext({baseURL}), "bob")
  const newForm = page.waitForResponse(event("new"))
  await page.getByRole("link", {name: "Add book"}).click()
  assert.equal((await newForm).status(), 200)
  const draft = page.locator('input[name="book[title]"]')
  await draft.fill("Unsaved draft")
  await add(writer, "Other tab")
  await waitForTitle(page, "Other tab")
  assert.equal(readings.hints, 1)
  assert.equal(await draft.inputValue(), "Unsaved draft")
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)

  // Hold a real refresh reply after the server has prepared it. A burst
  // during that flight needs only one further read to catch the final row.
  let resume, entered
  const wait = new Promise(resolve => { resume = resolve })
  const arrived = new Promise(resolve => { entered = resolve })
  const start = readings.events.length
  await page.route("**" + eventPath, async route => {
    const reply = await route.fetch()
    entered()
    await wait
    await route.fulfill({ response: reply })
  }, {times: 1})
  const requests = [add(writer, "Held"), arrived]
  try {
    await Promise.race([Promise.all(requests), page.waitForTimeout(10000).then(() => { throw Error("no held refresh") })])
    for (let n = 0; n < 5; n++) await add(writer, "Burst " + n)
    await page.waitForTimeout(240)
    assert.deepEqual(readings.events.slice(start), ["refresh"])
    assert.equal(readings.hints, 7)
  } finally {
    resume()
  }
  await waitForTitle(page, "Burst 4")
  assert.deepEqual(readings.events.slice(start), ["refresh", "refresh"])
  assert.equal(await draft.inputValue(), "Unsaved draft")
  if (other) {
    assert.deepEqual(other.readings.events, ["refresh"])
    assert.equal(other.readings.hints, 0)
    assert.equal(await other.page.locator("article").count(), 0)
  }

  // A new join immediately reconciles writes missed by this socket.
  await page.evaluate(() => window.currentWire.close())
  await add(writer, "During rejoin")
  await waitForTitle(page, "During rejoin")
  assert.equal(readings.joins, 2)
  assert.equal(await draft.inputValue(), "Unsaved draft")
  // A browser with no WebSocket still refreshes every five seconds. A
  // connected page in the same period makes no idle five-second requests.
  const fallback = await open(context, null, {push: false})
  const old = readings.events.length
  await add(writer, "No socket")
  await waitForTitle(page, "No socket")
  await waitForTitle(fallback.page, "No socket")
  assert.equal(fallback.readings.joins, 0)
  assert.deepEqual(readings.events.slice(old), ["refresh"])
  assert.equal(await draft.inputValue(), "Unsaved draft")
  // Advance the registry once before dispatching the exact same refresh.
  // While its 409 snapshot is in transit, create a row on the writer. The
  // client must discard old input checks and retain one new read.
  const passive = await open(context, null)
  const snapshot = passive.page.waitForResponse(event("refresh"))
  let sendReply, captured
  const delayed = new Promise(resolve => { sendReply = resolve })
  const ready = new Promise(resolve => { captured = resolve })
  await passive.page.route("**" + eventPath, async route => {
    const advance = await route.fetch()
    assert.equal(advance.status(), 200)
    const stale = await route.fetch()
    assert.equal(stale.status(), 409)
    captured()
    await delayed
    await route.fulfill({ response: stale })
  }, {times: 1})
  try {
    await passive.page.getByRole("button", { name: "Refresh" }).click()
    await Promise.race([ready, passive.page.waitForTimeout(6000).then(() => { throw Error("no snapshot") })])
    await add(writer, "After snapshot")
    await passive.page.waitForTimeout(240)
    assert.equal(passive.readings.hints, 1)
  } finally {
    sendReply()
  }
  assert.equal((await snapshot).status(), 409)
  await waitForTitle(passive.page, "After snapshot")
  assert.deepEqual(passive.readings.events, ["refresh", "refresh", "refresh"])
  if (home) {
    // A sign-out in another tab must release the socket and polling timer
    // when this page next learns that the grant is no longer valid.
    await writer.goto("/users/settings")
    await writer.getByRole("button", { name: "Sign out", exact: true }).click()
    await writer.waitForURL("**/users/log-in")
    const expired = passive.page.waitForResponse(event("refresh"))
    await passive.page.getByRole("button", { name: "Refresh" }).click()
    assert.ok([401, 403].includes((await expired).status()))
    await passive.page.getByText("Session expired. Reload this page.", {exact: true}).waitFor()
    await passive.page.waitForFunction(() => window.currentWire.readyState === WebSocket.CLOSED)
    const count = passive.readings.events.length
    await passive.page.waitForTimeout(5400)
    assert.equal(passive.readings.events.length, count)
    assert.equal(passive.readings.joins, 1)
  }
  assert.deepEqual(errors, [])
  console.log("Generated Pulse push preserved a draft, coalesced writes and recovered by rejoin and HTTP")
} finally {
  await browser.close()
}
