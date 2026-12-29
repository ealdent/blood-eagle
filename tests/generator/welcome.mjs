// The default app must be usable without a JS runtime or an asset server.
import assert from "node:assert/strict"
import {createRequire} from "node:module"
import {appearance} from "../appearance.mjs"

const {chromium} = createRequire(new URL("../../examples/client/package.json", import.meta.url))("playwright-core")
const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
try {
  const [, , port, name, source] = process.argv
  const baseURL = "http://127.0.0.1:" + port
  const page = await browser.newPage({javaScriptEnabled: false, baseURL})
  const resources = []
  page.on("request", req => {
    if (!req.isNavigationRequest()) resources.push(req.url())
  })
  const home = await page.goto("/")
  assert.equal(home.status(), 200)
  const keys = (await home.headerValues("vary")).flatMap(line => line.split(",").map(key => key.trim()))
  assert.deepEqual(keys.sort(), ["Accept", "Accept-Encoding"])
  assert.equal(home.headers()["content-encoding"], "gzip")
  assert.equal(home.headers()["cache-control"], "no-cache")
  assert.ok(home.headers().etag)
  assert.equal(await page.getByRole("heading", {level: 1}).innerText(), "Welcome to " + name)
  assert.equal(await page.locator("code").first().innerText(), source)
  assert.equal(await page.getByRole("link", {name: "Documentation"}).getAttribute("href"),
               "https://github.com/ealdent/blood-eagle#readme")
  await appearance(page, name + "-welcome", ".be-voyage")
  await page.getByRole("link", {name: "Health check"}).click()
  assert.equal((await page.locator("body").innerText()).trim(), "ok")
  const missing = await page.goto("/missing?private=value")
  assert.equal(missing.status(), 404)
  await appearance(page, name + "-404", ".be-voyage")
  await page.getByRole("link", {name: "Back home"}).click()
  assert.equal(page.url(), baseURL + "/")
  assert.deepEqual(resources, [])
  console.log("Passed script-free welcome, health, missing page and recovery for " + name)
} finally {
  await browser.close()
}
