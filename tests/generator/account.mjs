// Reopen a Chromium context across independent native server processes.
import assert from "node:assert/strict"
import {readFile, readdir, writeFile} from "node:fs/promises"
import {createRequire} from "node:module"
import {join} from "node:path"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const {chromium} = require("playwright-core")
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const directory = process.env.AUTH_TEST_DIR
const saved = join(directory, "browser.json")
const email = "viewer@example.test"

let replies = []
async function visit(browser, step) {
  replies = []
  const storageState = ["resume", "logout", "revoked"].includes(step) ? saved : undefined
  const context = await browser.newContext({
    baseURL, storageState, javaScriptEnabled: false, viewport: {width: 390, height: 844},
  })
  const page = await context.newPage()
  page.setDefaultTimeout(10000)
  page.on("response", reply => replies.push(reply.status()))
  page.on("request", request => {
    if (request.method() !== "POST") return
    const headers = request.headers()
    const origin = headers.origin
    replies.push(origin === baseURL ? "same origin" : origin === "null" ? "opaque origin" : "other origin")
    if (headers.referer) {
      const referrer = new URL(headers.referer)
      if (referrer.search) replies.push("query in referrer")
    }
  })
  const click = name => page.getByRole("button", {name, exact: true}).click()
  const heading = name => page.getByRole("heading", {name, exact: true}).waitFor()

  if (step === "request") {
    await page.goto("/users/log-in")
    await page.locator('form[action="/users/log-in"] input[name="email"]').fill(email)
    await click("Email me a link")
    await heading("Check your email")
  } else if (step === "confirm" || step === "replay") {
    const mail = join(directory, "mail")
    const names = await readdir(mail)
    assert.equal(names.length, 1)
    const message = JSON.parse(await readFile(join(mail, names[0]), "utf8"))
    assert.equal(message.address, email)
    assert.equal(new URL(message.body).origin, baseURL)
    await page.goto(message.body)
    const reply = page.waitForResponse(r => r.request().method() === "POST")
    await click("Confirm sign in")
    if (step === "confirm") {
      assert.equal((await reply).status(), 303)
      await heading(email)
      const state = await context.storageState()
      await writeFile(saved, JSON.stringify(state), {flag: "wx", mode: 0o600})
    } else {
      assert.equal((await reply).status(), 401)
    }
  } else {
    const response = await page.goto("/users/settings")
    if (step === "revoked") {
      assert.equal(response.status(), 401)
    } else {
      assert.equal(response.status(), 200)
      await heading(email)
      if (step === "logout") {
        await click("Sign out")
        await heading("Sign in or create an account")
        assert.equal((await page.goto("/users/settings")).status(), 401)
      }
    }
  }
  assert.ok(!replies.includes("opaque origin") && !replies.includes("other origin"))
  assert.ok(!replies.includes("query in referrer"))
  await context.close()
}

const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
try {
  for (const step of process.argv.slice(2)) {
    // A browser error can include a link or cookie. Never print it.
    try { await visit(browser, step) }
    catch { throw new Error("Persistent account browser check failed at " + step + " after responses " + replies.join(", ")) }
  }
} finally {
  await browser.close()
}
