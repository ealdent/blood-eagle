import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { appearance } from "../appearance.mjs"

const {chromium} = createRequire(new URL("../../examples/client/package.json", import.meta.url))("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
try {
  const baseURL = "http://127.0.0.1:" + process.argv[2]
  const page = await browser.newPage({javaScriptEnabled: false, baseURL})
  const assets = []
  page.on("request", request => {
    if (request.resourceType() !== "document") assets.push(request.url())
  })
  await page.goto("http://127.0.0.1:" + process.argv[3] + "/")
  await page.locator(".empty .be-illustration").waitFor()
  assert.equal(await page.title(), "Vitals · Request activity")
  await page.getByText("Vitals", {exact: true}).waitFor()
  await appearance(page, "vitals-empty", ".be-voyage")
  await page.setViewportSize({width: 1360, height: 850})
  assert.equal(await page.getByRole("columnheader", {name: "Active / peak"}).count(), 0)
  await page.goto("/")
  assert.equal(await page.getByRole("columnheader", {name: "Active / peak"}).count(), 1)
  const root = page.getByRole("row").filter({has: page.getByText("GET /", {exact: true})})
  assert.equal(await root.locator('td[data-label="Active / peak"]').innerText(), "1 / 1")
  await page.getByRole("link", {name:"Run an 80 ms request"}).click()
  await page.getByText("GET /wait/{ms}", {exact: true}).waitFor()
  await page.getByText("Worker refusals 0", {exact: true}).waitFor()
  await page.setViewportSize({width: 1360, height: 850})
  assert.equal(await page.getByRole("columnheader", {name: "Refused"}).count(), 1)
  const wait = page.getByRole("row").filter({has: page.getByText("GET /wait/{ms}", {exact: true})})
  assert.equal(await wait.locator('td[data-label="Active / peak"]').innerText(), "0 / 1")
  assert.equal(await page.getByRole("progressbar").count(), 8)
  assert.equal(await page.locator("dt svg.be-icon").count(), 4)
  assert.ok(await page.getByRole("heading", {name: "Routes", exact: true}).isVisible())
  assert.equal(await page.locator(".empty").count(), 0)
  assert.equal(await page.getByText("Reported failures", {exact: true}).count(), 0)
  await appearance(page, "vitals", ".be-voyage")
  assert.equal(await page.getByRole("link", {name:"Prometheus"}).getAttribute("href"), "/metrics")
  await page.getByRole("link", {name:"JSON"}).click()
  assert.match(await page.locator("body").innerText(), /"duration"/)
  for (const [path, code, title, name] of [
    ["/unknown", 404, "Page not found", "missing"],
    ["/wait/0", 400, "Bad Request", "bad-request"],
  ]) {
    const response = await page.goto(path + "?private=hide-this")
    assert.equal(response.status(), code)
    assert.ok(!(await response.text()).includes("hide-this"))
    assert.ok(await page.getByRole("heading", {name: `${code} · ${title}`, exact: true}).isVisible())
    await appearance(page, name, ".be-voyage")
    await page.getByRole("link", {name:"Back home"}).click()
    await page.getByRole("heading", {name:"Request activity"}).waitFor()
  }
  await page.goto("http://127.0.0.1:" + process.argv[4] + "/")
  await page.getByText("Expired before dispatch 1", {exact: true}).waitFor()
  await page.getByText("Reported failures", {exact: true}).waitFor()
  assert.equal(await page.locator("small").filter({hasText: "Rejected"}).count(), 0)
  const late = page.locator("tr").filter({has: page.getByText("GET /metrics", {exact: true})})
  assert.equal(await late.locator('td[data-label="Expired"]').textContent(), "1")
  // Exercise the narrowest two-panel and single-panel table layouts.
  await appearance(page, "vitals-expired", ".be-voyage", [1360, 1121, 768, 673, 375, 320])
  await late.locator("code").evaluate(n => {
    n.textContent = "GET /accounts/enterprise/organization-name-with-long-field/{user_id}/vitals/events"
  })
  for (const width of [1360, 1121, 673]) {
    await page.setViewportSize({width, height: 850})
    assert.ok(await page.locator(".scroll").evaluate(n => n.scrollWidth <= n.clientWidth), "long route " + width)
  }
  assert.deepEqual(assets, [])
  console.log("Passed Vitals empty state, probe, histogram, exports, expiry, 400 and 404 recovery and both palettes.")
} finally {
  await browser.close()
}
