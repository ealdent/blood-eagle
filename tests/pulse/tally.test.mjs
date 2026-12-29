import assert from "node:assert/strict"
import { test } from "node:test"
import { board, observe } from "./phoenix-fixture.mjs"

const binary = process.argv[2] ?? "build/tally"

async function form(page) {
  return page.locator("form").evaluate(node => Object.fromEntries(new FormData(node)))
}

async function count(page, n) {
  await page.getByText(String(n), { exact: true }).waitFor()
  assert.equal((await form(page)).version, String(n))
}

async function post(page, origin, values, status) {
  const reply = await page.request.post(origin, { form: values, maxRedirects: 0 })
  assert.equal(reply.status(), status)
  if (status === 303) assert.equal(reply.headers().location, "/")
}

for (const mode of ["native", "socket"]) {
  test("native counting, isolation and stale posts with " + mode + " assets", async t => {
    const { browser, origin, stop } = await board(mode, binary)
    t.after(stop)
    const page = await browser.newPage({ javaScriptEnabled: false })
    page.setDefaultTimeout(10000)
    const first = await page.goto(origin)
    assert.equal(first.status(), 200)
    assert.equal(first.headers()["cache-control"], "no-store")
    assert.equal(await page.locator("script").count(), mode === "native" ? 0 : 1)
    await count(page, 0)
    const old = await form(page)
    await post(page, origin, { version: old.version }, 400)
    const json = await page.request.post(origin, { data: old, maxRedirects: 0 })
    assert.equal(json.status(), 415)
    await post(page, origin, { ...old, _csrf_token: "wrong" }, 403)
    await page.getByRole("button", { name: "Add one" }).click()
    await count(page, 1)
    await post(page, origin, old, 409)
    const other = await browser.newPage({ javaScriptEnabled: false })
    await other.goto(origin)
    await count(other, 0)
    await post(other, origin, old, 403)
    await post(page, origin, await form(page), 303)
    await page.reload()
    await count(page, 2)
    if (mode === "native") {
      assert.equal((await page.request.get(origin + "/start.js")).status(), 404)
    }
  })
}

test("one connected form sends one event and a new join restores the count", async t => {
  const { browser, origin, stop } = await board("socket", binary)
  t.after(stop)
  const page = await browser.newPage()
  page.setDefaultTimeout(12000)
  const failures = [], posts = []
  page.on("pageerror", e => failures.push(e.message))
  page.on("request", request => { if (request.method() === "POST") posts.push(request.url()) })
  const { sent } = observe(page)
  const root = page.locator("#tally.phx-connected")
  await page.goto(origin)
  await root.waitFor()
  await count(page, 0)
  const initial = await root.elementHandle()
  const add = page.getByRole("button", { name: "Add one" })
  await add.click()
  await count(page, 1)
  assert.equal(await initial.evaluate(el => el.isConnected), true)
  assert.equal(sent.filter(p => p[3] === "event" && p[4]?.event === "count").length, 1)
  await post(page, origin, await form(page), 409)
  await page.reload()
  await root.waitFor()
  await count(page, 1)
  await add.click()
  await count(page, 2)
  assert.equal(sent.filter(p => p[3] === "phx_join" && p[2] === "lv:tally").length, 2)
  assert.equal(sent.filter(p => p[3] === "event" && p[4]?.event === "count").length, 2)
  assert.deepEqual(posts, [])
  assert.deepEqual(failures, [])
})
