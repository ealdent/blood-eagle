// The page uses a native HTML form. Chromium supplies its own boundary.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { signIn } from "./browser_account.mjs"

const phoenix = process.env.EAGLE_PHOENIX === "1"
const pixel = Buffer.from("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==", "base64")

function observeUploads(page, checks, errors, bytes) {
  const activity = { joins: 0, chunks: 0, updates: 0, choices: 0, posts: 0, completed: 0 }
  const privateData = ["sample.gif", "second.gif", pixel.toString("base64"), bytes.toString("base64"), "private.bin", "picture.bin", "do not reveal",
    Buffer.from("do not reveal").toString("base64")]
  function sent(payload) {
    if (typeof payload !== "string") { activity.chunks++; return }
    const [, , topic, event, data] = JSON.parse(payload)
    if (topic.startsWith("lvu:") && event === "phx_join") activity.joins++
    if (!topic.startsWith("lv:") || event !== "event") return
    if (data.event === "validate") checks.push(data.value.field)
    if (data.type === "form" && data.event.startsWith("choose-")) {
      activity.choices++
      if (/Connected|Polling/.test(data.value) || Object.keys(data.uploads).length !== 1) {
        errors.push("file change included other inputs")
      }
    }
  }
  function received(payload) {
    if (typeof payload !== "string") return
    const [, , topic, event, data] = JSON.parse(payload)
    if (privateData.some(secret => payload.includes(secret))) errors.push("file data in reply")
    if (event !== "phx_reply") return
    if (data.status === "error") errors.push("rejected " + topic.split(":")[0] + " event")
    if (topic.startsWith("lv:")) {
      activity.updates++
      if (data.response?.live_patch) activity.completed++
    }
  }
  page.on("request", req => {
    if (req.method() !== "POST") return
    const path = new URL(req.url()).pathname
    if (path.startsWith("/pulse/")) activity.posts++
    if (path === "/socket/longpoll") {
      for (const line of req.postData().split("\n")) {
        if (line) sent(line.startsWith("[") ? line : Buffer.from(line, "base64"))
      }
    }
  })
  page.on("response", async response => {
    if (response.request().method() !== "GET" || new URL(response.url()).pathname !== "/socket/longpoll") return
    const body = await response.json().catch(() => null)
    for (const payload of body?.messages ?? []) received(payload)
  })
  page.on("websocket", wire => {
    wire.on("framesent", ({payload}) => sent(payload))
    wire.on("framereceived", ({payload}) => received(payload))
  })
  return activity
}

async function eventually(test, label) {
  const end = Date.now() + 10000
  while (!test()) {
    if (Date.now() >= end) throw new Error("timed out waiting for " + label)
    await new Promise(resolve => setTimeout(resolve, 20))
  }
}

async function cardEditor(browser, baseURL, enabled, bytes, poll = false) {
  const context = await browser.newContext({baseURL, javaScriptEnabled: enabled})
  try {
    const page = await context.newPage()
    page.setDefaultTimeout(15000)
    const errors = []
    page.on("pageerror", error => errors.push(error.message))
    if (poll) await page.addInitScript(() => { window.WebSocket = undefined })
    const name = poll ? "Polling" : enabled ? "Connected" : "Plain"
    const edited = poll ? "Polled" : "Updated"
    await signIn(page, process.env.TEST_MAILBOX, name.toLowerCase() + "@example.test")
    const path = "/pulse/cards"
    const connected = enabled && phoenix
    if (connected) await page.addInitScript(() => {
      const revoke = URL.revokeObjectURL.bind(URL)
      window.releasedPreviews = []
      URL.revokeObjectURL = url => { window.releasedPreviews.push(url); revoke(url) }
    })
    const checks = []
    const activity = connected && observeUploads(page, checks, errors, bytes)
    const root = page.locator(phoenix ? "[data-phx-main]" : "#card-pulse")
    const article = root.locator("article")
    const photo = root.locator('input[name="card[photo]"]')
    const proof = root.locator('input[name="card[proof]"]')
    const title = root.locator('input[name="card[title]"]')
    const save = root.getByRole("button", {name: "Save card"})
    const begin = await page.goto(path)
    assert.equal(begin.status(), 200)
    if (connected) await page.locator("[data-phx-main].phx-connected").waitFor()
    page.on("request", request => {
      if (!request.url().endsWith("/events") || !request.headers()["content-type"]?.startsWith("application/x-www-form-urlencoded")) return
      const fields = new URLSearchParams(request.postData())
      if (fields.get("event") === "validate") checks.push(fields.get("field"))
    })
    await root.getByRole("link", {name: "Add card"}).click()
    await page.waitForURL("**/pulse/cards/new")
    assert.equal(await photo.getAttribute("type"), "file")
    assert.notEqual(await photo.getAttribute("required"), null)
    assert.equal(await proof.getAttribute("required"), null)
    const preview = root.locator('img[data-phx-hook="Phoenix.LiveImgPreview"]')
    assert.equal(await preview.count(), 0)
    const pick = async (field, filename, buffer, mimeType = "application/octet-stream") => {
      const previous = await field.getAttribute("data-phx-active-refs")
      await field.setInputFiles({name: filename, mimeType, buffer})
      if (connected) {
        await page.waitForFunction(([el, old]) => el.dataset.phxActiveRefs && el.dataset.phxActiveRefs !== old &&
          !el.classList.contains("phx-change-loading"), [await field.elementHandle(), previous])
      }
    }
    const submit = async () => {
      if (connected) {
        const count = activity.completed
        await save.click()
        await eventually(() => activity.completed > count, "connected form save")
        return
      }
      const target = enabled ? path + "/events" : "/cards"
      const pending = page.waitForResponse(response =>
        response.url() === baseURL + target &&
        response.request().headers()["content-type"]?.startsWith("multipart/form-data;"))
      await save.click()
      const res = await pending
      assert.equal(res.status(), enabled ? 200 : 303)
      if (enabled) {
        const body = await res.text()
        for (const secret of [bytes.toString("base64"), "private.bin", "picture.bin", "do not reveal",
          Buffer.from("do not reveal").toString("base64")]) assert.ok(!body.includes(secret))
      }
    }
    if (connected) {
      await title.fill(name)
      await eventually(() => checks.length > 0, "public validation")
      for (const size of [0, bytes.length + 1]) {
        await photo.setInputFiles({name: "bad.bin", mimeType: "application/octet-stream", buffer: Buffer.alloc(size)})
        assert.equal(await photo.evaluate(el => el.validity.customError), true)
      }
      assert.equal(activity.choices, 0)
      const expectPixel = async () => {
        await preview.waitFor()
        const url = await preview.evaluate(async el => { await el.decode(); return el.src })
        assert.match(url, /^blob:/)
        assert.equal(await preview.evaluate(el => el.naturalWidth), 1)
        assert.equal(await preview.getAttribute("alt"), "Preview of Photo")
        assert.equal(await preview.getAttribute("data-phx-entry-ref"), await photo.getAttribute("data-phx-active-refs"))
        assert.equal(await preview.getAttribute("data-phx-upload-ref"), await photo.getAttribute("id"))
        return url
      }
      await pick(photo, "sample.gif", pixel, "image/gif")
      const first = await expectPixel()
      await pick(photo, "second.gif", pixel, "image/gif")
      const second = await expectPixel()
      assert.notEqual(first, second)
      await page.waitForFunction(url => window.releasedPreviews.includes(url), first)
      await root.getByRole("button", {name: "Unselect Photo"}).click()
      await page.waitForFunction(url => window.releasedPreviews.includes(url), second)
      await preview.waitFor({state: "detached"})
      assert.equal(activity.joins, 0)
      assert.equal(activity.chunks, 0)
      await pick(photo, "picture.bin", bytes)
      assert.equal(await preview.count(), 0)
      await root.getByText("12288 bytes selected", {exact: true}).waitFor()
      assert.equal(await photo.evaluate(el => el.validity.valid), true)
      await root.getByRole("button", {name: "Unselect Photo"}).click()
      await page.waitForFunction(input => input.dataset.phxActiveRefs === "" && input.files.length === 0,
        await photo.elementHandle())
      assert.equal(await photo.evaluate(el => el.validity.valueMissing), true)
      assert.equal(await title.inputValue(), name)
    }
    await pick(photo, "picture.bin", bytes)
    // Even a file advertised as an image gets no preview on the other control.
    await pick(proof, "private.bin", Buffer.from("do not reveal"), "image/gif")
    assert.equal(await preview.count(), 0)
    if (connected) {
      assert.equal(activity.chunks, 0)
      assert.equal(activity.joins, 0)
      assert.equal(activity.choices, 5)
      assert.equal(await title.inputValue(), name)
      const selection = async () => root.locator('input[type="file"]').evaluateAll(
        inputs => inputs.map(input => input.dataset.phxActiveRefs))
      const refs = await selection()
      assert.equal(new Set(refs).size, 2)
      assert.ok(refs.every(Boolean))
      const count = activity.updates
      await page.getByRole("button", {name: "Refresh"}).click()
      await eventually(() => activity.updates > count, "page refresh")
      // The stock client keeps its own selection. A browser's FileList
      // can already be empty here, before transfer starts on Save.
      assert.deepEqual(await selection(), refs)
      assert.equal(await photo.evaluate(input => input.files[0]?.size), bytes.length)
      assert.equal(await title.inputValue(), name)
    } else if (enabled) {
      const pending = page.waitForResponse(res => res.url().endsWith("/events") &&
        new URLSearchParams(res.request().postData()).get("event") === "validate")
      await title.fill(name)
      assert.deepEqual(await (await pending).json(), [])
      const refreshed = page.waitForResponse(res => res.url().endsWith("/events") &&
        new URLSearchParams(res.request().postData()).get("event") === "refresh")
      await page.getByRole("button", {name: "Refresh"}).click()
      assert.equal((await refreshed).status(), 200)
      assert.equal(await photo.evaluate(el => el.files[0].size), bytes.length)
    } else await title.fill(name)
    await submit()
    if (connected) {
      assert.equal(activity.joins, 2)
      assert.equal(activity.chunks, 2)
      assert.deepEqual(errors, [])
    }
    if (!enabled) await page.goto(path)
    await article.getByRole("link", {name, exact: true}).click()
    const detail = root.locator('[data-pulse-page="show"]')
    await detail.getByText(name, {exact: true}).waitFor()
    assert.equal(await detail.locator("dd").count(), 1)
    assert.ok(!(await page.content()).includes(bytes.toString("base64")))
    if (!enabled) return
    await detail.getByRole("link", {name: "Edit card"}).click()
    await photo.waitFor()
    assert.equal(await photo.inputValue(), "")
    assert.equal(await proof.inputValue(), "")
    assert.equal(await photo.getAttribute("required"), null)
    await root.locator('[name="_clear_proof"]').check()
    await title.fill(edited)
    await submit()
    await detail.getByText(edited, {exact: true}).waitFor()
    if (connected) {
      assert.equal(activity.posts, 0)
      assert.equal(activity.joins, 2)
    }
    assert.ok(checks.length > 0 && checks.every(field => field === "title"))
    assert.deepEqual(errors, [])
  } finally {
    await context.close()
  }
}


const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const { chromium } = require("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
try {
  const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
  const context = await browser.newContext({baseURL, javaScriptEnabled: false})
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  const response = await page.goto("/codes/new")
  assert.equal(response.status(), 200)
  const input = page.locator('input[type="file"][name="code[icon]"]')
  assert.notEqual(await input.getAttribute("required"), null)
  const bytes = Buffer.from(Array.from({length: 12288}, (_, i) => i % 256))
  await input.setInputFiles({name: "note.bin", mimeType: "application/octet-stream", buffer: bytes})
  await page.locator('input[name="code[name]"]').fill("I/O & Δ")
  const pending = page.waitForResponse(res =>
    res.url() === baseURL + "/codes" && res.request().method() === "POST")
  await page.getByRole("button", {name: "Save code"}).click()
  const submitted = await pending
  assert.equal(submitted.status(), 303)
  assert.match(submitted.request().headers()["content-type"], /^multipart\/form-data;\s*boundary=.+/i)
  await page.waitForURL("**/codes/new")
  assert.equal(await input.inputValue(), "")
  const html = await page.content()
  assert.ok(!html.includes("note.bin") && !html.includes(bytes.toString("base64")))
  await context.close()
  await cardEditor(browser, baseURL, false, bytes)
  await cardEditor(browser, baseURL, true, bytes)
  if (phoenix) await cardEditor(browser, baseURL, true, bytes, true)
} finally {
  await browser.close()
}
