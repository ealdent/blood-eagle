// The participants have independent browser contexts, cookies and
// LiveView roots. The only shared state is the published swift count.
import assert from "node:assert/strict"
import { test } from "node:test"
import { board, connected, observe } from "./phoenix-fixture.mjs"

const displayed = (page, revision) => page.locator('#tally[data-revision="' + revision + '"]').waitFor()
const status = (page, text) => page.locator("#tally-status").getByText(text).waitFor()
const number = page => page.getByLabel("Swifts seen")
const note = page => page.getByLabel("Team note")
const base = page => page.locator('input[name="tally_base"]').inputValue()

async function edit(page, count, text) {
  await number(page).fill(String(count))
  await note(page).fill(text)
}

export function censusCases({ open, button, interrupt, captureDisconnect }) {
  test("the shared census needs explicit opt-in", async t => {
    const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
    assert.equal((await page.request.get(origin + "/survey/team")).status(), 404)
    await page.goto(origin + "/survey")
    assert.equal(await page.locator("#tally-draft").count(), 0)
  })

  for (const mode of ["native", "socket", "polling"]) {
    test("the shared census preserves a private draft through two competing updates over " + mode, async t => {
      const { browser, origin, stop } = await board(mode, undefined, { env: { PHXBOARD_TEAM: "1" } })
      t.after(stop)
      const errors = []
      const active = mode !== "native"
      async function participant(script = active, path = "/survey/team") {
        const page = await browser.newPage({
          javaScriptEnabled: script, viewport: { width: 360, height: 790 },
        })
        const wire = observe(page)
        page.on("pageerror", error => errors.push(error.message))
        if (script) {
          if (mode === "socket") await captureDisconnect(page)
          await connected(page, origin + path)
          await page.locator("#weather[data-linked]").waitFor()
        } else {
          await page.goto(origin + path)
          if (!active) assert.equal(await page.locator("script").count(), 0)
        }
        return { page, ...wire }
      }
      async function submit(page, name, code = 303, native = !active) {
        const sent = native && page.waitForResponse(r =>
          r.request().method() === "POST" && new URL(r.url()).pathname.endsWith("/weather"),
        )
        await button(page, name).click()
        if (sent) assert.equal((await sent).status(), code)
      }
      const { page: first, received: receivedByFirst } = await participant()
      const { page: next, received: receivedByNext } = await participant()
      assert.notEqual(first.url(), next.url())
      await displayed(next, 0)
      const form = next.locator("#tally-draft")
      const token = await form.locator('input[name="_csrf_token"]').inputValue()
      const target = await first.locator("#tally-draft").getAttribute("action")
      const unauthorized = await first.request.post(origin + target, {
        form: { _csrf_token: token, tally_base: "0", swifts: "800", tally_note: "forged" },
      })
      assert.equal(unauthorized.status(), 403)
      await edit(next, 23, "Mine only")
      if (active) await status(next, "Private draft")
      const focused = await note(next).elementHandle()
      await edit(first, 11, "North & <West>")
      await submit(first, "Publish count")
      await displayed(first, 1)
      assert.equal(await first.locator("#tally-note").textContent(), "North & <West>")
      if (active) {
        await displayed(next, 1)
        assert.equal(await focused.evaluate(input => input === document.activeElement), true)
        assert.equal(await next.locator("#tally-note").textContent(), "North & <West>")
      }
      if (mode === "socket") {
        const pushes = receivedByNext.filter(f => f[3] === "diff" && f[2].startsWith("lv:weather-"))
        assert.equal(pushes.length, 1)
        assert.deepEqual(Object.keys(pushes[0][4].c), ["3"])
        assert.ok(!JSON.stringify(pushes).includes("Mine only"))
        await interrupt(next, receivedByNext, 2)
        await next.locator("#weather[data-linked]").waitFor()
        await displayed(next, 1)
      }
      assert.equal(await note(next).inputValue(), "Mine only")
      assert.equal(await number(next).inputValue(), "23")
      assert.equal(await base(next), "0")
      await submit(next, "Publish count", 409)
      await status(next, "published count changed")
      await displayed(next, 1)
      assert.equal(await note(next).inputValue(), "Mine only")
      assert.ok(!JSON.stringify(receivedByFirst).includes("Mine only"))

      // A second save while comparing invalidates the first comparison.
      await edit(first, 12, "East river")
      await submit(first, "Publish count")
      await displayed(first, 2)
      if (active) await displayed(next, 2)
      await submit(next, "Keep my draft", 409)
      await form.locator('[name="tally_seen"][value="2"]').waitFor({ state: "attached" })
      assert.equal(await base(next), "0")
      await submit(next, "Keep my draft")
      await status(next, "Draft retained")
      assert.equal(await base(next), "2")
      await displayed(next, 2)
      assert.equal(await note(next).inputValue(), "Mine only")
      await submit(next, "Publish count")
      await displayed(next, 3)
      await status(next, "Count published")
      if (active) await displayed(first, 3)
      await submit(first, "Use latest count")
      await status(first, "Loaded the latest count")
      assert.equal(await base(first), "3")
      assert.equal(await number(first).inputValue(), "23")
      assert.equal(await note(first).inputValue(), "Mine only")
      assert.equal(await first.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
      if (active) {
        const { page: ordinary, received } = await participant(true, "/survey")
        const { page: offline } = await participant(false)
        await displayed(offline, 3)
        await edit(offline, 7, "From HTTP")
        await submit(offline, "Publish count", 303, true)
        await displayed(offline, 4)
        await displayed(first, 4)
        await displayed(next, 4)
        assert.equal(await next.locator("#tally-note").textContent(), "From HTTP")
        assert.equal(await ordinary.locator("#tally").count(), 0)
        assert.ok(!JSON.stringify(received).includes("From HTTP"))
      }
      assert.deepEqual(errors, [])
    })
  }
}
