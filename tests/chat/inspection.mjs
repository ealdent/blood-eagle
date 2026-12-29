// Exercise the server-rendered inventory without client scripting.
import assert from "node:assert/strict"
import {appearance} from "../appearance.mjs"
import {chromium} from "playwright-core"

const origin = "http://127.0.0.1:" + process.env.BLOOD_PORT
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})
try {
  const page = await browser.newPage({
    javaScriptEnabled: false,
    httpCredentials: {username: "operator", password: process.env.BLOOD_INSPECT_TOKEN, origin},
  })
  const errors = []
  page.on("pageerror", error => errors.push(error.message))
  const response = await page.goto(origin + "/_inspect")
  assert.equal(response.status(), 200)
  assert.equal(response.headers()["cache-control"], "no-store")
  await page.getByRole("heading", {name: "Socket inventory"}).waitFor()
  assert.equal(await page.locator("table").count(), 3)
  assert.equal(await page.locator("tbody").first().locator("tr").count(), 2)
  assert.equal(await page.locator("tbody").nth(1).locator("tr").count(), 2)
  const text = await page.locator("body").innerText()
  assert.match(text, /WebSocket/)
  assert.match(text, /Long poll/)
  assert(!text.includes("Secret"))
  assert(!text.includes("Transport.") && !text.includes("Operation."))
  assert(!text.includes(process.env.BLOOD_INSPECT_TOKEN))
  assert.equal(await page.getByRole("link", {name:"Prometheus"}).getAttribute("href"), "/metrics")
  await appearance(page, "inspector", ".intro .be-illustration")
  await page.getByRole("link", {name: "Refresh"}).click()
  await page.getByRole("heading", {name: "Local sockets"}).waitFor()
  const socketLink = page.getByRole("link", {name: /^Socket [0-9]+$/}).first()
  const socketPath = await socketLink.getAttribute("href")
  assert.match(socketPath, /^\/_inspect\/peers\/[0-9]+\/view$/)
  await socketLink.click()
  await page.getByRole("heading", {name: "Owning socket"}).waitFor()
  const member = page.getByRole("link", {name: /^Membership [0-9]+$/})
  const membershipPath = await member.getAttribute("href")
  assert.match(membershipPath, /^\/_inspect\/memberships\/[0-9]+\/view$/)
  await member.click()
  await page.getByRole("heading", {name: /^Membership #[0-9]+$/}).waitFor()
  await page.getByRole("heading", {name: "Committed joins"}).waitFor()
  assert.equal(await page.getByRole("link", {name: /^Socket [0-9]+$/}).getAttribute("href"), socketPath)
  assert(!(await page.locator("body").innerText()).includes("Secret"))
  assert.equal(await page.locator("script").count(), 0)
  await page.getByRole("link", {name: "Socket inventory"}).click()
  await page.getByRole("heading", {name: "Local sockets"}).waitFor()
  await page.getByRole("link", {name: "JSON"}).click()
  assert.match(await page.locator("body").innerText(), /"memberships":\s*2/)
  assert.deepEqual(errors, [])
  console.log("Passed desktop and mobile channel inventory with browser scripting disabled.")
} finally {
  await browser.close()
}
