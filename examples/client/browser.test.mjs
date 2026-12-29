import assert from "node:assert/strict"
import { once } from "node:events"
import { createServer } from "node:http"
import { before, after, test } from "node:test"
import { chromium } from "playwright-core"
import fixtures from "./fixtures.json" with { type: "json" }
import { bloodPort, clientServer } from "./server.mjs"

const migration = process.argv.includes("--migration")
const api = migration || process.argv.includes("--api")
const blood = `http://127.0.0.1:${bloodPort}`
const settings = { backend: "reference" }
const server = clientServer(settings)
let browser, origin

async function listen(listener) {
  listener.listen(0, "127.0.0.1")
  await once(listener, "listening")
  return listener.address().port
}

before(async () => {
  origin = `http://127.0.0.1:${await listen(server)}`
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium" })
})

after(async () => {
  await browser?.close()
  server.close()
})

// Identical reference and Blood responses alone cannot prove that the proxy switched.
test("the selected upstream receives only the book request", async t => {
  const calls = []
  const upstream = createServer((request, response) => {
    calls.push(request.url)
    response.writeHead(503).end("Unavailable")
  })
  const proxy = clientServer({ backend: "blood" }, await listen(upstream))
  t.after(() => { proxy.close(); upstream.close() })
  const url = `http://127.0.0.1:${await listen(proxy)}`
  assert.equal((await fetch(url + "/api/collection")).status, 200)
  assert.equal((await fetch(url + "/api/books/7")).status, 503)
  assert.deepEqual(calls, ["/api/books/7"])
})

async function verifyClient(page) {
  page.setDefaultTimeout(10000)
  for (const { id, status, body } of fixtures) {
    if (id !== "42") await page.getByLabel("Book ID").fill(id)
    const [response] = await Promise.all([
      page.waitForResponse(`${origin}/api/books/${id}`),
      id === "42" ? page.goto(origin) : page.getByRole("button", { name: "Find book" }).click()
    ])
    assert.equal(response.request().method(), "GET")
    assert.equal(response.status(), status, `${settings.backend} book ${id}`)
    assert.match(response.headers()["content-type"], /^application\/json\b/)
    assert.deepEqual(await response.json(), body)
    const heading = page.getByRole("heading", { level: 1 })
    const expected = body.title ?? (status === 400 ? "Invalid book ID" : "Book not found")
    assert.equal(await heading.textContent(), expected)
    assert.ok(await heading.isVisible())
  }
  await page.getByRole("link", { name: /Secret Garden/ }).click()
  assert.equal(await page.locator("h1").textContent(), "The Secret Garden")
}

test("React renders the captured contract", async () => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  await verifyClient(page)
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth))
  await page.close()
})

if (api) test("move one route, then roll back without changing React or the collection", async () => {
  const page = await browser.newPage()
  const bundle = await (await fetch(origin + "/catalog.js")).text()
  const collection = await (await fetch(origin + "/api/collection")).text()
  assert.deepEqual(JSON.parse(collection).map(book => book.id), [42, 7])
  for (const backend of ["blood", "reference"]) {
    settings.backend = backend
    assert.equal(await (await fetch(origin + "/catalog.js")).text(), bundle)
    assert.equal(await (await fetch(origin + "/api/collection")).text(), collection)
    await verifyClient(page)
  }
  await page.close()
})

if (migration) {
  test("a slow edition request cannot accumulate more updates", async t => {
    const page = await browser.newPage()
    page.setDefaultTimeout(10000)
    const release = Promise.withResolvers()
    t.after(async () => {
      release.resolve()
      await page.close()
    })
    const requests = []
    const fragment = `${origin}/books/42/edition?edition=hardcover`
    await page.route(fragment, async route => {
      requests.push(route.request().url())
      await release.promise
      await route.continue()
    })
    await page.goto(origin)
    await page.getByRole("link", { name: /Choose edition/ }).click()
    const select = page.locator("select[name=edition]")
    await select.selectOption("hardcover")
    await Promise.all([
      page.waitForRequest(fragment),
      page.getByRole("button", { name: "Update edition" }).click()
    ])
    assert.ok(await select.isDisabled())
    await page.evaluate(() => {
      for (let i = 0; i < 20; i++) document.querySelector("form").requestSubmit()
    })
    release.resolve()
    await page.waitForURL(`${origin}/books/42?edition=hardcover`)
    assert.ok(await select.isEnabled())
    assert.deepEqual(requests, [fragment])
  })

  for (const live of [false, true]) {
    test(live ? "live fragment keeps the document and survives reload" : "edition form works without JavaScript", async () => {
      const page = await browser.newPage({ javaScriptEnabled: live })
      page.setDefaultTimeout(10000)
      const response = await page.goto(`${blood}/books/42`)
      assert.equal(response.status(), 200)
      assert.match(response.headers()["content-type"], /^text\/html\b/)
      assert.ok((await page.locator("body").textContent()).includes(fixtures[0].body.title))
      const details = page.locator("#edition-details")
      const select = page.locator("select[name=edition]")
      assert.match(await details.innerText(), /Paperback/)
      if (live) await page.evaluate(() => window.initialDocument = true)
      await select.selectOption("hardcover")
      const [updated] = await Promise.all([
        page.waitForResponse(live ? `${blood}/books/42/edition?edition=hardcover`
          : `${blood}/books/42?edition=hardcover`),
        page.getByRole("button", { name: "Update edition" }).click()
      ])
      assert.equal(updated.status(), 200)
      await page.waitForURL(`${blood}/books/42?edition=hardcover`)
      assert.match(await details.innerText(), /Hardcover/)
      if (live) assert.ok(await page.evaluate(() => window.initialDocument))
      await page.reload()
      assert.equal(await select.inputValue(), "hardcover")
      assert.match(await details.innerText(), /Hardcover/)
      const missing = await page.goto(`${blood}/books/99`)
      assert.equal(missing.status(), 404)
      assert.match(missing.headers()["content-type"], /^text\/html\b/)
      await page.close()
    })
  }
}
