// Install a subscriber on the test page. The generated app itself supplies no script.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { once } from "node:events"

const { chromium } = createRequire(new URL("../../examples/client/package.json", import.meta.url))("playwright-core")
const [app, feed] = process.argv.slice(2)
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
try {
  const page = await browser.newPage()
  const generations = []
  await page.exposeFunction("seen", (value, revision, origin) => {
    generations.push({ value, revision, origin })
    console.log("page", generations.length, value, revision)
  })
  await page.addInitScript(url => {
    window.addEventListener("DOMContentLoaded", () => {
      const source = new EventSource(url)
      source.addEventListener("ready", event => {
        window.seen(document.body.innerText.trim(), event.lastEventId, performance.timeOrigin)
      })
      source.addEventListener("reload", () => {
        source.close()
        location.reload()
      })
    })
  }, "http://127.0.0.1:" + feed + "/__eagle/reload")
  const done = once(process.stdin, "end")
  process.stdin.resume()
  await page.goto("http://127.0.0.1:" + app + "/health")
  await done
  assert.deepEqual(generations.map(x => x.value), ["ok", "latest", "latest", "latest"])
  assert.equal(new Set(generations.map(x => x.revision)).size, 4)
  assert.equal(new Set(generations.map(x => x.origin)).size, 4)
} finally {
  await browser.close()
}
