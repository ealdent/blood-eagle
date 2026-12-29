import assert from "node:assert/strict"
import { test } from "node:test"
import { connected } from "./phoenix-fixture.mjs"

export function closeCases({ open, link, button, rows, first }) {
  test("closing one log requires explicit confirmation and keeps other script-free logs", async t => {
    const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
    await page.goto(origin + "/survey")
    const log = page.url()
    await button(page, "Star Brown pelican").click()
    const other = (await page.request.get(origin)).url()
    await link(page, "Summary").click()
    await link(page, "Close this log").click()
    assert.equal(page.url(), log + "/close")
    assert.equal(await page.locator("script").count(), 0)
    await link(page, "Keep this log").click()
    assert.equal(await page.locator("#summary-stars").innerText(), "2")
    await link(page, "Close this log").click()
    await button(page, "Close this log").click()
    await page.waitForURL(origin + "/closed")
    await page.locator("#closed").waitFor()
    assert.equal((await page.goto(log)).status(), 410)
    await page.locator("#expired").waitFor()
    await page.goto(other)
    assert.deepEqual(await rows(page), first)
    await button(page, "Star Brown pelican").click()
    await button(page, "Unstar Brown pelican").waitFor()
  })

  for (const mode of ["socket", "polling"]) {
    test("closing one log from a second tab ends its connected visit over " + mode, async t => {
      const { page, origin, received } = await open(t, mode)
      const nested = mode === "polling"
      await connected(page, nested ? origin + "/survey/guide" : origin)
      const log = page.url()
      if (nested) await page.locator("#weather[data-linked]").waitFor()
      const closing = await page.context().browser().newContext({ javaScriptEnabled: false })
      t.after(() => closing.close())
      assert.equal((await closing.request.get(log + "/close")).status(), 410)
      await closing.addCookies(await page.context().cookies())
      const tab = await closing.newPage()
      tab.setDefaultTimeout(20000)
      await tab.goto(log + "/summary")
      await link(tab, "Close this log").click()
      const token = await tab.locator('#confirm-close input[name="_csrf_token"]').inputValue()
      const send = async form => (await closing.request.post(log + "/close", {
        form, maxRedirects: 0,
      })).status()
      assert.equal(await send({ _csrf_token: "wrong", confirm: "close" }), 403)
      assert.equal(await send({ _csrf_token: token }), 400)
      assert.equal(await send({ _csrf_token: token, confirm: "close", action: "delete" }), 400)
      await button(page, "Star Brown pelican").click()
      await button(page, "Unstar Brown pelican").waitFor()

      // Exercise both the listing and a replacement main membership.
      if (mode === "polling") {
        await link(page, "Summary").click()
        await page.locator("[data-phx-main].phx-connected #summary").waitFor()
        assert.equal(await page.locator("#summary-stars").innerText(), "2")
      }
      await button(tab, "Close this log").click()
      await tab.waitForURL(origin + "/closed")
      await page.waitForURL(origin + "/closed")
      await page.locator("#closed").waitFor()
      if (mode === "socket") {
        assert.equal(received.filter(f => f[3] === "redirect" && f[4]?.to === "/closed").length, 1)
      }
      assert.equal(await send({ _csrf_token: token, confirm: "close" }), 410)
      assert.equal((await page.request.get(log + "/observer")).status(), 410)
      assert.equal((await page.goto(log + "/summary")).status(), 410)
      await page.locator("#expired").waitFor()
      await link(page, "Start a new log").click()
      await page.locator("[data-phx-main].phx-connected #name-bird-1").waitFor()
      assert.deepEqual(await rows(page), first)
    })
  }
}
