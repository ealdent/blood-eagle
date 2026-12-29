// Real LiveSocket, two transports, a native form, and a second writer.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { signIn } from "./browser_account.mjs"
import { checkEditor, checkBookmarks } from "./phoenix_editor.mjs"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const path = "/office/pulse/memos"
const source = "/office/memos"
const home = process.env.TEST_MAILBOX
const errors = []
const connected = "[data-phx-main].phx-connected"
const title = "Habitat <east> & west"

async function open(context, name, transport) {
  const page = await context.newPage()
  page.setDefaultTimeout(10000)
  page.on("pageerror", error => errors.push(error.message))
  page.on("console", message => {
    if (message.type() === "error" && message.text().includes("components destroyed")) errors.push("retirement failed")
  })
  if (home && name) await signIn(page, home, name + "@example.test")
  const seen = { urls: [], patches: [], checks: [], connections: 0, joins: 0, hints: 0, replies: 0, posts: 0, polls: 0 }
  page.on("request", req => {
    const url = new URL(req.url())
    if (url.pathname === path + "/events" && req.method() === "POST") seen.posts++
    if (url.pathname === "/socket/longpoll") {
      seen.polls++
      seen.urls.push(url)
    }
  })
  page.on("websocket", wire => {
    seen.urls.push(new URL(wire.url()))
    seen.connections++
    wire.on("framesent", ({ payload }) => {
      const [, , topic, event, data] = JSON.parse(payload)
      if (topic.startsWith("lv:") && event === "live_patch") {
        const { pathname, search } = new URL(data.url)
        seen.patches.push(pathname + search)
      }
      if (topic.startsWith("lv:") && event === "event" && data.event === "validate") {
        if (data.type !== "hook" || !["title", "notes"].includes(data.value?.field) ||
            Object.keys(data.value).length !== 2) errors.push("unexpected validation input")
        else seen.checks.push(data.value)
      }
    })
    wire.on("framereceived", ({ payload }) => {
      const [, , topic, event, data] = JSON.parse(payload)
      if (topic === "pulse/memo" && event === "refresh") seen.hints++
      if (topic.startsWith("lv:") && event === "phx_reply" && data.status === "error") errors.push("rejected page event")
      if (topic.startsWith("lv:") && event === "phx_reply" && data.status === "ok") {
        if (data.response?.rendered) seen.joins++
        else seen.replies++
      }
    })
  })
  await page.addInitScript(mode => {
    if (mode === "longpoll") {
      window.WebSocket = undefined
    } else {
      window.WebSocket = class extends WebSocket {
        constructor(...args) {
          super(...args)
          window.activeSocket = this
        }
      }
    }
  }, transport)
  assert.equal((await page.goto(path)).status(), 200)
  await page.locator(connected + " #pulse-refresh").waitFor()
  return { page, seen }
}

function row(page, text) {
  return page.locator("article").filter({ hasText: text }).first()
}

async function write(page, text) {
  await page.goto(source + "/new")
  await page.getByLabel("Title").fill(text)
  if (await page.locator('input[type="password"]').count()) await page.getByLabel("Pin").fill("private-input")
  const response = page.waitForResponse(res => res.request().method() === "POST" && res.url().endsWith(source))
  await page.getByRole("button", { name: "Save memo" }).click()
  assert.equal((await response).status(), 303)
}

try {
  const context = await browser.newContext({ baseURL, viewport: { width: 360, height: 740 } })
  const { page, seen } = await open(context, "forest", "websocket")
  const root = await page.locator(connected).getAttribute("id")
  const writer = await context.newPage()
  const other = home ? await open(await browser.newContext({ baseURL }), "coast", "websocket") : null
  const fallback = await open(context, null, "longpoll")
  const plain = await browser.newContext({ baseURL, storageState: await context.storageState(), javaScriptEnabled: false })
  const native = await plain.newPage()
  await native.goto(path)
  assert.equal(await row(native, title).count(), 0)
  await write(writer, title)
  for (const active of [page, fallback.page]) {
    await row(active, title).waitFor({ timeout: 5000 })
    assert.equal(await active.locator("article east").count(), 0)
    assert.equal(await active.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  }
  assert.equal(seen.connections, 1)
  assert.equal(seen.joins, 1)
  assert.equal(seen.hints, 1)
  assert.ok(seen.replies >= 1)
  assert.equal(fallback.seen.connections, 0)
  assert.ok(fallback.seen.polls > 0)
  const submitted = native.waitForResponse(res => res.url().endsWith(path + "/events"))
  await native.getByRole("button", { name: "Refresh" }).click()
  assert.equal((await submitted).status(), 303)
  await row(native, title).waitFor()
  await row(native, title).getByRole("link", { name: title, exact: true }).click()
  const bookmarks = !!home
  assert.ok(new URL(native.url()).pathname.startsWith((bookmarks ? path : source) + "/"))
  if (bookmarks) {
    await native.locator('[data-pulse-page="show"]').getByText(title, { exact: true }).waitFor()
    await native.getByRole("link", { name: /^Edit / }).click()
    await native.locator('form[phx-submit="update"]').waitFor()
    await native.getByRole("link", { name: "Cancel" }).click()
    await native.locator('[data-pulse-page="show"]').waitFor()
  }
  const previous = seen.replies
  await page.getByRole("button", { name: "Refresh" }).click()
  await page.locator("#pulse-refresh:not(.phx-submit-loading) button:enabled").waitFor()
  assert.ok(seen.replies > previous)
  assert.equal(await page.locator(connected).getAttribute("id"), root)
  assert.equal(seen.posts, 0)
  assert.equal(fallback.seen.posts, 0)

  await page.evaluate(() => window.activeSocket.close())
  await write(writer, "During reconnect")
  await row(page, "During reconnect").waitFor({ timeout: 8000 })
  assert.equal(await page.locator(connected).getAttribute("id"), root)
  assert.equal(seen.joins, 2)
  assert.equal(seen.posts, 0)
  if (other) {
    assert.equal(other.seen.hints, 0)
    assert.equal(await other.page.locator("article").count(), 0)
  }
  const csrf = await page.locator('#pulse-refresh [name="_csrf_token"]').inputValue()
  const ticket = await page.locator(connected).getAttribute("data-phx-session")
  for (const url of [...seen.urls, ...fallback.seen.urls]) {
    assert.ok(!url.searchParams.has("_csrf_token") && !url.search.includes(csrf) && !url.search.includes(ticket))
  }
  if (bookmarks) {
    await checkEditor(page, writer, path, seen.checks)
    await checkBookmarks(page, writer, path, title, other.page, seen)
    assert.equal(seen.posts, 0)
  }
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
