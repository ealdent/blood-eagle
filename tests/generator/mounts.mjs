// Optional native and enhanced browser paths under the same URL namespace.
import assert from "node:assert/strict"
import { createRequire } from "node:module"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const web = "/studio/reading_room"
const pulse = web + "/pulse/books"

try {
  for (const javaScriptEnabled of [false, true]) {
    const context = await browser.newContext({ baseURL, javaScriptEnabled })
    const page = await context.newPage()
    const failures = []
    page.setDefaultTimeout(12_000)
    page.on("pageerror", err => failures.push(err.message))
    page.on("response", reply => {
      if (reply.status() >= 400) failures.push(new URL(reply.url()).pathname)
    })
    await page.goto(pulse)
    const initial = await page.locator("input[name=stream]").inputValue()
    const title = javaScriptEnabled ? "New via the client" : "New via the browser"
    const saved = await context.request.post("/api/v2" + web + "/books", { data: { title } })
    assert.equal(saved.status(), 201)
    const { id } = await saved.json()
    if (!javaScriptEnabled) await page.getByRole("button", { name: "Refresh" }).click()
    const link = page.getByRole("link", { name: title, exact: true })
    await link.waitFor()
    const current = await page.locator("input[name=stream]").inputValue()
    assert.equal(current === initial, javaScriptEnabled)
    assert.equal(new URL(page.url()).pathname, pulse)
    await link.click()
    assert.equal(new URL(page.url()).pathname, web + "/books/" + id)
    await page.getByRole("link", { name: /^Edit / }).click()
    assert.equal(new URL(page.url()).pathname, web + "/books/" + id + "/edit")
    assert.equal(await page.locator("form[action]").first().getAttribute("action"), web + "/books/" + id)
    assert.deepEqual(failures, [])
    await context.close()
  }
  console.log("Prefixed pulse refresh and record editing passed with and without JavaScript")
} finally {
  await browser.close()
}
