import assert from "node:assert/strict"
import { test } from "node:test"

export function bookmarkCases({ open, link, button, rows, first }) {
  for (const mode of ["native", "socket", "polling"]) {
    test("a bookmark keeps the query and anchor through connection, patch history and reload over " + mode, async t => {
      const live = mode !== "native"
      const { page, origin, sent } = await open(t, mode, { javaScriptEnabled: live })
      const root = (await page.request.get(origin)).url()
      const initial = root + "?source=field%23book&via=a&via=b#name-bird-2"
      const attached = selector => page.locator((live ? "[data-phx-main].phx-connected " : "") + selector).waitFor()
      await page.goto(initial)
      await attached("#name-bird-2")
      assert.equal(page.url(), initial)
      assert.deepEqual(await rows(page), first)
      await link(page, "Starred").click()
      await page.waitForURL(root + "/starred")
      assert.deepEqual(await rows(page), ["Black oystercatcher"])
      await page.goBack()
      await page.waitForURL(initial)
      await attached("#name-bird-1")
      assert.deepEqual(await rows(page), first)
      if (mode === "socket") assert.equal(sent.filter(f => f[3] === "phx_join").length, 1)

      await page.reload()
      await attached("#name-bird-1")
      assert.equal(page.url(), initial)
      await button(page, "Star Brown pelican").click()
      await button(page, "Unstar Brown pelican").waitFor()
      const summary = root + "/summary?ref=all#summary"
      await page.goto(summary)
      await attached("#summary")
      assert.equal(page.url(), summary)
      assert.equal(await page.locator("#summary-stars").innerText(), "2")
      await button(page, "Back to sightings").click()
      await attached("#name-bird-1")
      assert.deepEqual(await rows(page), first)
    })
  }

  test("a slow first join preserves the bookmark history entry after scrolling", async t => {
    const { page, origin, sent } = await open(t, "socket")
    const root = (await page.request.get(origin)).url()
    const initial = root + "?source=field%23book&via=a&via=b#name-bird-2"
    await page.addInitScript(() => {
      // Let the stock 100 ms scroll listener run before the first join can resolve.
      window.WebSocket = class extends window.WebSocket {
        send(payload) {
          if (!window.releaseJoin && typeof payload === "string" && JSON.parse(payload)[3] === "phx_join") {
            window.releaseJoin = () => super.send(payload)
            return
          }
          super.send(payload)
        }
      }
    })
    await page.goto(initial)
    await page.waitForFunction(() => typeof window.releaseJoin === "function")
    await page.evaluate(() => window.dispatchEvent(new Event("scroll")))
    await page.waitForFunction(() => typeof history.state?.scroll === "number")
    const before = await page.evaluate(() => history.state)
    await page.evaluate(() => window.releaseJoin())
    await page.locator("[data-phx-main].phx-connected #name-bird-2").waitFor()
    const id = await page.locator("[data-phx-main]").getAttribute("id")
    const state = await page.evaluate(() => history.state)
    assert.deepEqual(state, { scroll: before.scroll, type: "patch", id, position: 0 })
    assert.equal(page.url(), initial)
    await link(page, "Starred").click()
    await page.waitForURL(root + "/starred")
    await page.goBack()
    await page.waitForURL(initial)
    await page.locator("[data-phx-main].phx-connected #name-bird-1").waitFor()
    assert.deepEqual(await rows(page), first)
    await page.goForward()
    await page.waitForURL(root + "/starred")
    await page.locator("#name-bird-1").waitFor({ state: "detached" })
    assert.deepEqual(await rows(page), ["Black oystercatcher"])
    assert.equal(sent.filter(frame => frame[3] === "phx_join").length, 1)
    assert.equal(sent.filter(frame => frame[3] === "live_patch").length, 3)
  })
}
