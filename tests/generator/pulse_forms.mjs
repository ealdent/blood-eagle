// This optional check runs the application's generated browser code in Chromium.
import assert from "node:assert/strict"
import { signIn } from "./browser_account.mjs"
import { createRequire } from "node:module"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const path = "/office/pulse/books"
const pages = process.env.PULSE_PAGES === "1"

// Hold a *completed* HTTP response beyond a later input or submit. This
// exercises the client even when the network no longer honors abort().
async function holdCheck(page) {
  await page.evaluate(() => {
    const send = window.fetch
    window.fetch = async (url, init) => {
      const response = await send(url, init)
      if (init?.body?.get?.("event") !== "validate") return response
      window.fetch = send
      const data = await response.text()
      await new Promise(resolve => {
        window.heldCheck = {signal: init.signal, release: resolve}
      })
      return new Response(data, {status: response.status, headers: response.headers})
    }
  })
}

async function releaseCheck(page) {
  assert.equal(await page.evaluate(() => {
    const check = window.heldCheck
    check.release()
    delete window.heldCheck
    return check.signal.aborted
  }), true)
}

async function verify(javaScriptEnabled) {
  const context = await browser.newContext({baseURL, javaScriptEnabled, viewport: {width: 390, height: 844}})
  const page = await context.newPage()
  page.setDefaultTimeout(10000)
  const errors = []
  page.on("pageerror", error => errors.push(error.message))
  if (process.env.TEST_MAILBOX) {
    await signIn(page, process.env.TEST_MAILBOX, javaScriptEnabled ? "pulse@example.test" : "paper@example.test")
  }
  const start = await page.goto(path)
  assert.equal(start.status(), 200)
  const root = page.locator("#book-pulse")
  const title = page.locator('input[name="book[title]"]')
  const hidden = page.locator('input[name="book[pin]"]')
  const save = page.getByRole("button", {name: "Save book"})
  const record = root.locator("article")
  const text = javaScriptEnabled ? "Editor <one>" : "Paper"
  await page.getByRole("link", {name: "Add book"}).click()
  if (!javaScriptEnabled) {
    await page.waitForURL(pages ? "**/office/pulse/books/new" : "**/office/books/new")
    await title.fill(text)
    await hidden.fill("private-native")
    await save.click()
    await page.getByText(text, {exact: true}).first().waitFor()
    await page.goto(path)
    if (pages) {
      await record.getByRole("link", {name: text}).click()
      await root.locator('[data-pulse-page="show"]').getByText(text, {exact: true}).waitFor()
      await root.getByRole("link", {name: "Back to books"}).click()
      await page.waitForURL("**/office/pulse/books")
    }
    await record.getByRole("link", {name: "Edit", exact: true}).click()
    await page.waitForURL(pages ? "**/office/pulse/books/*/edit" : "**/office/books/*/edit")
    assert.equal(await title.inputValue(), text)
    assert.equal(await hidden.inputValue(), "")
    await title.fill("Updated on paper")
    await save.click()
    await page.getByText("Updated on paper", {exact: true}).first().waitFor()
    await page.getByRole("button", {name: "Delete book"}).click()
    await page.waitForURL("**/office/books")
    await page.goto(path)
    await root.getByText("No entries yet.").waitFor()
    await context.close()
    return
  }
  await root.getByRole("heading", {name: "New book"}).waitFor()
  assert.equal(page.url(), baseURL + path + (pages ? "/new" : ""))
  const before = await title.elementHandle()
  const checks = []
  const isCheck = request => request.url().endsWith("/events") &&
    new URLSearchParams(request.postData()).get("event") === "validate"
  page.on("request", request => {
    if (isCheck(request)) checks.push(new URLSearchParams(request.postData()))
  })
  await hidden.fill("private-browser")
  await title.focus()
  const blank = page.waitForResponse(res => isCheck(res.request()))
  await title.fill("  ")
  const problems = await (await blank).json()
  assert.ok(problems.length > 0 && problems.every(text => typeof text === "string" && text.length))
  const alert = page.locator('[id="f-book-title--errors"]')
  await alert.waitFor()
  assert.deepEqual(await alert.locator("li").allTextContents(), problems)
  assert.equal(await title.getAttribute("aria-invalid"), "true")
  assert.equal(await title.getAttribute("aria-describedby"), "f-book-title--errors")
  assert.equal(await title.evaluate(el => el === document.activeElement), true)
  assert.equal(await hidden.inputValue(), "private-browser")
  assert.equal(await root.locator("ul[role=alert]").count(), 1)
  const valid = page.waitForResponse(res => isCheck(res.request()))
  await title.evaluate((input, text) => {
    for (const value of ["Intermediate", text]) {
      input.value = value
      input.dispatchEvent(new Event("input", {bubbles: true}))
    }
  }, text)
  assert.deepEqual(await (await valid).json(), [])
  await alert.waitFor({state: "detached"})
  assert.equal(await title.getAttribute("aria-invalid"), null)
  assert.equal(await title.getAttribute("aria-describedby"), null)
  assert.equal(await before.evaluate(input => input.isConnected), true)
  assert.deepEqual(checks.map(p => p.get("value")), ["  ", text])
  for (const params of checks) {
    assert.deepEqual([...params.keys()].sort(), ["_csrf_token", "event", "field", "value"])
    assert.equal(params.get("field"), "title")
    assert.ok(!params.toString().includes("private-browser"))
  }
  await holdCheck(page)
  await title.fill(" ")
  await page.waitForFunction(() => window.heldCheck)
  await title.fill(text)
  const newest = page.waitForResponse(res => isCheck(res.request()))
  await releaseCheck(page)
  assert.deepEqual(await (await newest).json(), [])
  assert.equal(await alert.count(), 0)
  assert.equal(await record.count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  const refresh = page.waitForResponse(res => res.url().endsWith("/events") && !isCheck(res.request()) && res.status() === 200)
  await page.getByRole("button", {name: "Refresh"}).click()
  assert.deepEqual((await (await refresh).json()).changes.write, [])
  await page.getByText("Up to date", {exact: true}).waitFor()
  assert.equal(await before.evaluate(input => input.isConnected), true)
  assert.equal(await title.inputValue(), text)
  await save.click()
  await record.getByText(text, {exact: true}).waitFor()
  assert.equal(await root.locator("one").count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  assert.equal(await record.count(), 1)
  let address
  if (pages) {
    assert.equal(page.url(), baseURL + path)
    const retained = await record.elementHandle()
    const detail = root.locator('[data-pulse-page="show"]')
    const link = record.getByRole("link", {name: text})
    address = baseURL + await link.getAttribute("href")
    await link.click()
    await detail.getByText(text, {exact: true}).waitFor()
    assert.equal(page.url(), address)
    assert.ok(!JSON.stringify(await page.evaluate(() => history.state)).includes("private-browser"))
    await page.goBack()
    await root.getByRole("link", {name: "Add book"}).waitFor()
    assert.equal(page.url(), baseURL + path)
    await page.goForward()
    await detail.waitFor()
    assert.equal(await retained.evaluate(node => node.isConnected), true)
    await detail.getByRole("link", {name: "Edit book"}).click()
    await title.waitFor()
    assert.equal(page.url(), address + "/edit?return_to=show")
    await root.getByRole("link", {name: "Cancel"}).click()
    await detail.waitFor()
    assert.equal(page.url(), address)
    await page.reload()
    await detail.getByRole("link", {name: "Edit book"}).click()
  } else {
    await record.getByRole("link", {name: "Edit", exact: true}).click()
  }
  await root.getByRole("heading", {name: "Edit book"}).waitFor()
  assert.equal(await hidden.inputValue(), "")
  assert.equal(await title.inputValue(), text)
  // Keep a disconnected enhanced editor from falling back to a second
  // native POST while the outcome of an earlier write could be unknown.
  await context.setOffline(true)
  await title.fill("Offline")
  await save.click()
  await page.getByText(/Could not confirm/).waitFor()
  await save.click()
  await page.getByText(/Reconnect or open/).waitFor()
  assert.equal(page.url(), pages ? address + "/edit?return_to=show" : baseURL + path)
  await context.setOffline(false)
  await page.getByRole("button", {name: "Refresh"}).click()
  await page.getByText("Up to date", {exact: true}).waitFor({timeout: 15000})
  if (pages) assert.equal(page.url(), address + "/edit?return_to=show")
  assert.equal(await title.inputValue(), "Offline")
  await holdCheck(page)
  await title.fill("Revised")
  await page.waitForFunction(() => window.heldCheck)
  await save.click()
  await releaseCheck(page)
  await record.getByText("Revised", {exact: true}).waitFor()
  await record.getByText("Version 2", {exact: true}).waitFor()
  if (pages) {
    assert.equal(page.url(), address)
    await root.locator('[data-pulse-page="show"]').getByText("Revised", {exact: true}).waitFor()
  }
  await record.getByRole("link", {name: "Edit", exact: true}).click()
  await root.getByRole("button", {name: "Delete book"}).click()
  await root.getByText("No entries yet.").waitFor()
  assert.equal(page.url(), baseURL + path)
  assert.equal(await root.locator("article").count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  assert.deepEqual(errors, [])
  await context.close()
}

try {
  await verify(false)
  await verify(true)
  console.log("Native fallback, pulse forms, offline retry guard and input preservation passed")
} finally {
  await browser.close()
}
