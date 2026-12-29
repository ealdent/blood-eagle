// Verify a generated app using native HTML forms and its private test outbox.
import assert from "node:assert/strict"
import {randomBytes} from "node:crypto"
import {readFile, readdir, stat} from "node:fs/promises"
import {createRequire} from "node:module"
import {join} from "node:path"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const {chromium} = require("playwright-core")
const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
const mail = join(process.env.AUTH_TEST_DIR, "mail")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
const initial = "verify@example.test"
const changed = "verified@example.test"
const password = randomBytes(32).toString("base64url")
let step = "launch"
let badReferrer = false
let badOrigin = false

async function open() {
  const context = await browser.newContext({baseURL, javaScriptEnabled: false, viewport: {width: 390, height: 844}})
  const page = await context.newPage()
  page.setDefaultTimeout(30000)
  page.on("request", req => {
    if (req.method() !== "POST") return
    const headers = req.headers()
    badOrigin ||= headers.origin !== baseURL
    badReferrer ||= !!headers.referer && !!new URL(headers.referer).search
  })
  return {
    context, page, api: context.request,
    async click(name, expected = 303) {
      // The debug build runs the same password work as a release.
      const timeout = name.includes("password") ? 180000 : 30000
      const [reply] = await Promise.all([
        page.waitForResponse(res => res.request().method() === "POST", {timeout}),
        page.getByRole("button", {name, exact: true}).click({timeout}),
      ])
      if (reply.status() !== expected) {
        step += " (HTTP " + reply.status() + ")"
        throw new Error("Unexpected account action status")
      }
    },
    heading: name => page.getByRole("heading", {name, exact: true}).waitFor(),
    fill: (action, name, value) => page.locator('form[action="/users/' + action + '"] input[name="' + name + '"]').fill(value),
  }
}

async function message(email, path) {
  const matches = []
  for (const file of await readdir(mail)) {
    const item = join(mail, file)
    const notice = JSON.parse(await readFile(item, "utf8"))
    if (notice.address !== email) continue
    const link = new URL(notice.body)
    if (link.pathname !== "/users/" + path) continue
    assert.equal(link.origin, baseURL)
    assert.ok(link.searchParams.has("token"))
    if (process.platform !== "win32") assert.equal((await stat(item)).mode & 0o077, 0)
    matches.push(link.href)
  }
  assert.equal(matches.length, 1)
  return matches[0]
}

async function scope(actor) {
  const req = await actor.api.get("/users/scope")
  assert.equal(req.status(), 200)
  return req.json()
}

async function passwordLogin(actor, email) {
  await actor.page.goto("/users/log-in")
  await actor.fill("password/login", "email", email)
  await actor.fill("password/login", "password", password)
  await actor.click("Sign in with password")
  await actor.heading(email)
}

async function verify() {
  step = "sign-in link"
  const first = await open()
  const second = await open()
  await first.page.goto("/users/log-in")
  await first.fill("log-in", "email", initial)
  await first.click("Email me a link", 200)
  await first.heading("Check your email")
  await first.page.goto(await message(initial, "confirm"))
  await first.click("Confirm sign in")
  await first.heading(initial)
  const before = await scope(first)
  const prior = await browser.newContext({baseURL, storageState: await first.context.storageState()})

  step = "private record before verification"
  const created = await first.api.post("/api/books", {
    data: {title: "Owned before verification"}, headers: {"X-CSRF-Token": before.csrf_token, Origin: baseURL},
  })
  assert.equal(created.status(), 201)
  const record = created.headers().location

  step = "verification by email"
  await first.page.getByRole("link", {name: "Verify your identity"}).click()
  await first.heading("Verify your identity")
  await first.click("Email me a verification link", 200)
  await first.heading("Check your email")
  const proof = await message(initial, "reauthenticate")
  assert.equal((await second.api.get(proof)).status(), 401)
  assert.equal((await first.api.get(proof)).status(), 200)
  await first.page.goto(proof)
  await first.click("Confirm identity")
  await first.heading(initial)
  const verified = await scope(first)
  assert.equal(verified.subject, before.subject)
  assert.notEqual(verified.csrf_token, before.csrf_token)
  assert.equal((await prior.request.get("/users/settings")).status(), 401)
  await prior.close()
  assert.equal((await first.api.get(proof)).status(), 401)

  step = "password confirmation"
  await first.fill("settings/password", "password", password)
  await first.fill("settings/password", "password_confirmation", password + "x")
  await first.click("Save password", 422)
  await first.heading("Passwords do not match")
  assert.ok(!(await first.page.content()).includes(password))
  await first.page.goto("/users/settings")
  await first.fill("settings/password", "password", password)
  await first.fill("settings/password", "password_confirmation", password)
  step = "setting a password"
  await first.click("Save password")
  await first.heading(initial)
  step = "password sign in"
  await passwordLogin(second, initial)
  assert.equal((await scope(second)).subject, before.subject)

  step = "verification by password"
  await first.page.goto("/users/reauthenticate")
  await first.fill("reauthenticate", "password", password)
  await first.click("Verify password")
  await first.heading(initial)
  assert.equal((await scope(first)).subject, before.subject)
  assert.equal((await second.api.get(record)).status(), 200)

  step = "email change revokes the other browser"
  await first.fill("settings/email", "email", changed)
  await first.click("Send confirmation", 200)
  await first.heading("Confirm the new address")
  const newAddress = await message(changed, "confirm-email")
  await first.page.goto(newAddress)
  await first.click("Confirm email change")
  await first.heading(changed)
  assert.equal((await second.api.get(record)).status(), 401)
  assert.equal((await first.api.get(record)).status(), 200)
  assert.equal((await scope(first)).subject, before.subject)
  await passwordLogin(second, changed)
  assert.equal((await scope(second)).subject, before.subject)

  step = "sign out everywhere"
  await first.click("Sign out everywhere")
  await first.heading("Sign in or create an account")
  assert.equal((await first.api.get(record)).status(), 401)
  assert.equal((await second.api.get(record)).status(), 401)
  assert.ok(!badOrigin && !badReferrer)
}

try {
  await verify()
} catch {
  // Browser errors may contain private links or request headers.
  throw new Error("Generated account lifecycle failed during " + step)
} finally {
  await browser.close()
}
