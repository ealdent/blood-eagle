// No application script is needed to sign in and read the local report.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { appearance } from "../appearance.mjs"
import { signIn } from "./browser_account.mjs"

const { chromium } = createRequire(new URL("../../examples/client/package.json", import.meta.url))("playwright-core")
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
try {
  const baseURL = "http://127.0.0.1:" + process.env.BLOOD_PORT
  const page = await browser.newPage({ baseURL, javaScriptEnabled: false })
  await signIn(page, process.env.TEST_MAILBOX, "operator@example.test")
  const reply = await page.goto("/vitals")
  assert.equal(reply.status(), 200)
  await page.getByRole("heading", { name: "Request activity" }).waitFor()
  await page.getByText("GET /health", { exact: true }).waitFor()
  const failures = process.env.FAILURE_REPORTS === "1"
  assert.equal(await page.getByText("Reported failures", { exact: true }).count(), failures ? 1 : 0)
  const health = page.getByRole("row").filter({ has: page.getByText("GET /health", { exact: true }) })
  if (failures) {
    assert.match(await health.innerText(), /Routing 0 · Rejected 1 · Fallback 0/)
    assert.equal(await health.locator('td[data-label="4xx"]').textContent(), "0")
  }
  await appearance(page, "app-vitals", ".be-voyage")
  assert.equal(await page.locator("script").count(), 0)
  assert.equal(await page.locator("a.probe").count(), 0)
  assert.equal(await page.getByRole("progressbar").count(), 8)
  await page.getByRole("link", { name: "Refresh" }).click()
  assert.equal(page.url(), baseURL + "/vitals")
  assert.equal(await page.getByRole("link", {name: "Prometheus"}).getAttribute("href"), "/vitals/metrics")
  const sockets = page.getByRole("link", { name: "Sockets" })
  if (process.env.SOCKET_REPORTS === "1") {
    await sockets.click()
    assert.equal(page.url(), baseURL + "/vitals/sockets")
    await page.getByRole("heading", { name: "Socket inventory" }).waitFor()
    assert.equal(await page.locator("script").count(), 0)
    assert.equal(await page.getByRole("link", { name: "JSON" }).getAttribute("href"), "/vitals/sockets/metrics.json")
    assert.equal(await page.getByRole("link", { name: "Prometheus" }).getAttribute("href"), "/vitals/sockets/metrics")
    await appearance(page, "app-sockets", ".intro .be-illustration")
    await page.getByRole("link", { name: "Requests" }).click()
    assert.equal(page.url(), baseURL + "/vitals")
  } else {
    assert.equal(await sockets.count(), 0)
  }
  await page.getByRole("link", {name: "JSON"}).click()
  assert.equal(page.url(), baseURL + "/vitals/metrics.json")
  const state = JSON.parse(await page.locator("body").innerText())
  assert.ok(state.routes.some(row => row.route === "/vitals" && row.counts.requests >= 2))
  console.log("Generated Vitals in both themes, four widths, no application script and same-origin exports passed")
} finally {
  await browser.close()
}
