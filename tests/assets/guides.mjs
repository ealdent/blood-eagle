import assert from "node:assert/strict"
import {createRequire} from "node:module"

const {chromium} = createRequire(new URL("../chat/package.json", import.meta.url))("playwright-core")
const base = "http://127.0.0.1:" + process.argv[2]
const branch = "/org/Canal%20%2B%20Lake"
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})

try {
  const page = await browser.newPage({javaScriptEnabled: false})
  page.setDefaultTimeout(15_000)
  const errors = []
  page.on("console", message => {
    if (message.type() === "error" && !message.location().url.endsWith("/favicon.ico")) {
      errors.push(message.text())
    }
  })
  const response = await page.goto(base + "/")
  assert.equal(response.status(), 200)
  const sheet = page.locator('link[rel="stylesheet"]')
  const css = await sheet.getAttribute("href")
  assert.ok(css.startsWith(base + "/app-") && css.endsWith(".css?vsn=d"), css)
  const integrity = await sheet.getAttribute("integrity")
  assert.match(integrity, /^sha512-/)
  for (const [label, mount, suffix, title] of [
    ["Canal + Lake", "/guide/en", "", "Contents"],
    ["Continue", "/guide/en", "/chapters/1", "Shorelines"],
    ["Français", "/guide/fr", "/chapters/1", "Les rives"],
    ["Ancienne édition", "/archive/fr", "/chapters/1", "Les rives"],
    ["Continuer", "/archive/fr", "/chapters/2", "Les oiseaux"],
    ["English", "/archive/en", "/chapters/2", "Birds"],
    ["Current edition", "/guide/en", "/chapters/2", "Birds"],
    ["Continue", "/guide/en", "", "Contents"],
  ]) {
    const expected = base + mount + branch + suffix
    await page.getByRole("link", {name: label, exact: true}).click()
    await page.waitForURL(expected)
    await page.getByRole("heading", {name: title, exact: true}).waitFor()
    assert.equal(await page.locator('link[rel="canonical"]').getAttribute("href"), expected)
    assert.equal(await sheet.getAttribute("href"), css)
    assert.equal(await sheet.getAttribute("integrity"), integrity)
    // The browser must have accepted the stylesheet's integrity value.
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor),
      "rgb(250, 246, 236)")
  }
  assert.deepEqual(errors, [])
  console.log("Chromium followed both guide mounts and verified the shared stylesheet without page JavaScript")
} finally {
  await browser.close()
}
