// Optional browser verification uses the framework's existing client fixtures.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { readFileSync } from "node:fs"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
const client = readFileSync(new URL("../../examples/pulse/pulse-client.js", import.meta.url), "utf8")
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT

async function verify(javaScriptEnabled) {
  const context = await browser.newContext({baseURL, javaScriptEnabled, viewport: {width: 390, height: 844}})
  const page = await context.newPage()
  const errors = []
  page.on("pageerror", error => errors.push(error.message))
  page.setDefaultTimeout(13000)
  await page.goto("/pulse/books")
  const before = await page.locator("input[name=stream]").inputValue()
  const title = (javaScriptEnabled ? "Client" : "Native") + " <new> & changed"
  const response = await context.request.post("/api/books", {data: {title}})
  assert.equal(response.status(), 201)
  if (!javaScriptEnabled) await page.getByRole("button", {name: "Refresh"}).click()
  await page.getByRole("link", {name: title, exact: true}).waitFor()
  const after = await page.locator("input[name=stream]").inputValue()
  assert.equal(before === after, javaScriptEnabled)
  if (javaScriptEnabled) {
    const item = await page.getByRole("link", {name: title, exact: true}).elementHandle()
    const next = page.waitForResponse(res => res.url().endsWith("/events") && res.status() === 200)
    await page.getByRole("button", {name: "Refresh"}).click()
    const patch = await (await next).json()
    assert.deepEqual(patch.changes.write, [])
    await page.locator('[data-live-version="' + patch.version + '"]').waitFor()
    assert(await item.evaluate(node => node.isConnected))
    assert.equal(await page.locator("#book-pulse").getAttribute("aria-busy"), "false")
    assert.equal(await page.locator("#controls form").getAttribute("aria-busy"), "false")
    assert.equal(await page.getByRole("status").textContent(), "Up to date")
    const script = await context.request.get("/pulse/books/client.js")
    assert.equal(script.status(), 200)
    assert.ok((await script.text()).startsWith(client))
    // An unacknowledged request makes the next refresh stale. A reset reuses
    // this stream, then closing it restores the ordinary native form.
    const control = async event => page.locator("#controls form").evaluate(async (form, name) => {
      const body = new URLSearchParams(new FormData(form))
      body.set("event", name)
      const reply = await fetch(form.action, {method: "POST", body, headers: {Accept: "application/json"}})
      return reply.status
    }, event)
    assert.equal(await control("refresh"), 200)
    const stale = page.waitForResponse(res => res.url().endsWith("/events") && res.status() === 409)
    await page.getByRole("button", {name: "Refresh"}).click()
    assert.equal((await (await stale).json()).reset, true)
    await page.getByText("Latest data loaded. Review it before resubmitting.").waitFor()
    assert.equal(await page.locator("input[name=stream]").inputValue(), before)
    assert.equal(await control("close"), 204)
    await page.getByRole("button", {name: "Refresh"}).click()
    await page.getByText("Session expired. Reload this page.").waitFor()
    await page.getByRole("button", {name: "Refresh"}).click()
    await page.waitForURL("**/pulse/books?after=0")
    assert.notEqual(await page.locator("input[name=stream]").inputValue(), before)
  }
  assert.equal(await page.locator("new").count(), 0)
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  assert.deepEqual(errors, [])
  await context.close()
}

try {
  await verify(false)
  await verify(true)
  console.log("Generated mobile page passed native form and JavaScript patch checks")
} finally {
  await browser.close()
}
