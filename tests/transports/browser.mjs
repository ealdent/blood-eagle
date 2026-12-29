import assert from "node:assert/strict"
import {createRequire} from "node:module"

const require = createRequire(new URL("../../examples/client/package.json", import.meta.url))
const {chromium} = require("playwright-core")
const [allowed, other, api] = process.argv.slice(2).map(port => "http://127.0.0.1:" + port)

const browser = await chromium.launch({executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium"})
try {
  const page = await browser.newPage()
  const read = async (path, headers = {}) => page.evaluate(async ({url, headers}) => {
    try {
      const response = await fetch(url, {headers})
      return {code: response.status, text: await response.text(), id: response.headers.get("X-Request-ID")}
    } catch (error) {
      if (error instanceof TypeError) return "blocked"
      throw error
    }
  }, {url: api + path, headers})

  await page.goto(allowed + "/echo/first")
  const result = await read("/echo/book", {"X-Reading-List":"1"})
  assert.equal(result.code, 200)
  assert.equal(result.text, "book")
  assert.match(result.id, /^[0-9]+$/)
  assert.equal(await read("/echo/other", {"X-Missing":"2"}), "blocked")
  assert.equal(await read("/health"), "blocked")
  await page.goto(other + "/echo/second")
  assert.equal(await read("/echo/book"), "blocked")
  assert.equal(await read("/echo/book", {"X-Reading-List":"1"}), "blocked")
  console.log("Chromium allowed the selected origin and response header and blocked the other origin, route and header.")
} finally {
  await browser.close()
}
