import assert from "node:assert/strict"
import { test } from "node:test"

export function outlineCases({ open, link, button, rows, first, interrupt, captureDisconnect }) {
  for (const mode of ["native", "socket", "polling"]) {
    test("the field index reparents a sighting without losing its open details over " + mode, async t => {
      const live = mode !== "native"
      const { page, origin, sent, received } = await open(t, mode, {
        javaScriptEnabled: live, viewport: { width: 360, height: 740 },
      })
      if (mode === "socket") await captureDisconnect(page)
      const ready = selector => page.locator((live ? "[data-phx-main].phx-connected " : "") + selector).waitFor()
      const entries = () => page.locator(".index-entry h3").allTextContents()
      const item = page.locator('[data-live-key="bird-1"]')
      const cid = () => item.getAttribute("data-phx-component")
      const ancestors = () => item.evaluate(el => [
        el.parentElement.dataset.liveKey, el.parentElement.parentElement.dataset.liveKey,
      ])
      const docs = []
      page.on("request", r => { if (r.isNavigationRequest()) docs.push(r.url()) })
      await page.goto(origin)
      await ready("#name-bird-1")
      const home = page.url()
      const before = docs.length
      await link(page, "Index").click()
      await page.waitForURL(home + "/index")
      await ready("#field-index")
      assert.deepEqual(await entries(), [first[1], first[0], first[2]])
      assert.deepEqual(await ancestors(), ["unmarked", "index"])
      const original = live ? await cid() : null
      if (live) assert.ok(original)
      await button(page, "Details Brown pelican").click()
      await button(page, "Hide details Brown pelican").waitFor()
      assert.equal(await item.locator("p").innerText(), "Log position 1 · Unstarred")
      if (mode === "socket") {
        const message = sent.findLast(f => f[3] === "event" && f[4]?.event === "index-toggle")
        assert.equal(message?.[4].cid, Number(original))
        const result = received.findLast(f => f[1] === message[1] && f[3] === "phx_reply")
        assert.deepEqual(Object.keys(result[4].response.diff.c), [original])
        const delta = JSON.stringify(result[4].response.diff.c[original])
        assert.match(delta, /Hide details/)
        assert.doesNotMatch(delta, /_csrf_token|<form|Brown pelican/)
      }
      await button(page, "Group by species").click()
      await button(page, "Group by star").waitFor()
      await button(page, "Hide details Brown pelican").waitFor()
      assert.deepEqual(await entries(), first)
      assert.deepEqual(await ancestors(), ["species-0", "index"])
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      if (mode === "socket") {
        const request = sent.findLast(f => f[3] === "event" && f[4]?.event === "index-toggle")
        const response = received.findLast(f => f[1] === request[1] && f[3] === "phx_reply")
        const cells = response[4].response.diff.c
        const parent = key => page.locator('[data-live-key="' + key + '"]').getAttribute("data-phx-component")
        const anchor = await parent("species-0")
        assert.ok(Array.isArray(cells[anchor].s))
        for (const key of ["species-1", "species-2"]) {
          assert.equal(cells[await parent(key)].s, Number(anchor))
        }
        assert.equal(response[4].response.diff[0], undefined)
        assert.equal(cells[original], undefined)
        assert.equal(Object.keys(cells).length, 4)
      }
      if (live) {
        assert.equal(await cid(), original)
        assert.equal(docs.length, before)
        const token = await page.locator("#index-bird-1 [name=_csrf_token]").inputValue()
        const competing = await page.request.post(page.url(), {
          form: { _csrf_token: token, node: "bird-1", action: "hide", source: "0" }, maxRedirects: 0,
        })
        assert.equal(competing.status(), 409)
      }
      if (mode === "socket") await interrupt(page, received, 1)
      else await page.reload()
      await ready("#field-index")
      await button(page, "Hide details Brown pelican").waitFor()
      assert.deepEqual(await ancestors(), ["species-0", "index"])
      if (mode === "socket") {
        const joined = received.findLast(f => f[3] === "phx_reply" && f[4]?.response?.rendered?.c)
        const cells = joined[4].response.rendered.c
        const id = key => page.locator('[data-live-key="' + key + '"]').getAttribute("data-phx-component")
        for (const [first, ...siblings] of [["species-0", "species-1", "species-2"], ["bird-1", "bird-2", "bird-3"]]) {
          const anchor = await id(first)
          assert.ok(Array.isArray(cells[anchor].s))
          for (const key of siblings) assert.equal(cells[await id(key)].s, Number(anchor))
        }
      }
      const prior = live ? await cid() : null
      await button(page, "Collapse Brown pelican").click()
      await button(page, "Expand Brown pelican").waitFor()
      await item.waitFor({ state: "detached" })
      assert.deepEqual(await entries(), first.slice(1))
      await button(page, "Expand Brown pelican").click()
      await button(page, "Details Brown pelican").waitFor()
      assert.equal(await item.locator("p").count(), 0)
      if (live) assert.notEqual(await cid(), prior)
      await button(page, "Group by star").click()
      await button(page, "Reverse order Other sightings").waitFor()
      assert.deepEqual(await entries(), [first[1], first[0], first[2]])
      if (mode === "socket") {
        const request = sent.findLast(f => f[3] === "event" && f[4]?.event === "index-toggle")
        const reply = received.findLast(f => f[1] === request[1] && f[3] === "phx_reply")
        const source = await page.locator('[data-live-key="marked"]').getAttribute("data-phx-component")
        const action = await page.locator('[data-live-key="unmarked"]').getAttribute("data-phx-component")
        const cell = reply[4].response.diff.c[action]
        assert.equal(cell.s, Number(source))
        assert.match(JSON.stringify(cell), /Print group/)
        assert.doesNotMatch(JSON.stringify(cell), /_csrf_token/)
      }
      await button(page, "Reverse order Other sightings").click()
      await button(page, "Restore log order Other sightings").waitFor()
      assert.deepEqual(await entries(), [first[1], first[2], first[0]])
      assert.equal(await page.locator('[data-live-key="marked"] .index-controls button').count(), 0)
      await link(page, "Back to sightings").click()
      await page.waitForURL(home)
      await ready("#name-bird-1")
      assert.deepEqual(await rows(page), first)
    })
  }

  for (const mode of ["native", "socket", "polling"]) {
    test("the field index sends one group action to its visible leaves over " + mode, async t => {
      const live = mode !== "native"
      const { page, origin, received, sent } = await open(t, mode, {
        javaScriptEnabled: live, viewport: { width: 360, height: 740 },
      })
      const start = await page.request.get(origin)
      await page.goto(start.url() + "/index")
      if (live) await page.locator("[data-phx-main].phx-connected #field-index").waitFor()
      const openDetails = () => page.locator(".index-entry p").allTextContents()
      const id = key => page.locator('[data-live-key="' + key + '"]').getAttribute("data-phx-component")
      const affected = live ? [await id("bird-1"), await id("bird-3")].sort() : []
      await button(page, "Show all details Other sightings").click()
      await button(page, "Hide details " + first[2]).waitFor()
      assert.deepEqual(await openDetails(), ["Log position 1 · Unstarred", "Log position 3 · Unstarred"])
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      if (mode === "socket") {
        const requests = sent.filter(f => f[3] === "event" && f[4]?.event === "index-toggle")
        assert.equal(requests.length, 1)
        assert.equal(requests[0][4].cid, Number(await id("unmarked")))
        const reply = received.find(f => f[1] === requests[0][1] && f[3] === "phx_reply")
        assert.deepEqual(Object.keys(reply[4].response.diff.c).sort(), affected)
      }
      const reverse = button(page, "Reverse order Other sightings")
      const restore = button(page, "Restore log order Other sightings")
      const order = () => page.locator('[data-live-key="unmarked"] .index-entry h3').allTextContents()
      await reverse.click()
      await restore.waitFor()
      assert.deepEqual(await order(), [first[2], first[0]])
      assert.deepEqual(await openDetails(), ["Log position 3 · Unstarred", "Log position 1 · Unstarred"])
      if (live) assert.deepEqual([await id("bird-1"), await id("bird-3")].sort(), affected)
      if (mode === "socket") {
        const request = sent.findLast(f => f[3] === "event" && f[4]?.event === "index-toggle")
        const reply = received.findLast(f => f[1] === request[1] && f[3] === "phx_reply")
        const diff = reply[4].response.diff
        assert.equal(diff[0], undefined)
        assert.deepEqual(Object.keys(diff.c), [await id("unmarked")])
        const changes = JSON.stringify(diff.c)
        assert.match(changes, /restore-group/)
        assert.match(changes, /print-reversed/)
        assert.doesNotMatch(changes, /Show all details|Print group|<button/)
      }
      await page.reload()
      if (live) await page.locator("[data-phx-main].phx-connected #field-index").waitFor()
      await restore.waitFor()
      assert.deepEqual(await order(), [first[2], first[0]])
      await restore.click()
      await reverse.waitFor()
      assert.deepEqual(await order(), [first[0], first[2]])
      assert.deepEqual(await openDetails(), ["Log position 1 · Unstarred", "Log position 3 · Unstarred"])
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      await button(page, "Hide all details Other sightings").click()
      await button(page, "Details " + first[2]).waitFor()
      assert.deepEqual(await openDetails(), [])
      await button(page, "Collapse Other sightings").click()
      await button(page, "Expand Other sightings").waitFor()
      assert.equal(await page.locator('[data-group="unmarked"] .index-controls button').count(), 0)
      if (mode === "socket") {
        const request = sent.findLast(f => f[3] === "event" && f[4]?.event === "index-toggle")
        const reply = received.findLast(f => f[1] === request[1] && f[3] === "phx_reply")
        const changed = JSON.stringify(reply[4].response.diff.c)
        assert.match(changed, /Expand/)
        assert.doesNotMatch(changed, /<button|_csrf_token/)
      }
      await button(page, "Expand Other sightings").click()
      await reverse.waitFor()
      assert.equal(await page.locator('[data-group="unmarked"] .index-controls button').count(), 4)
      assert.deepEqual(await order(), [first[0], first[2]])
      await button(page, "Show all details Other sightings").click()
      await button(page, "Hide details " + first[2]).waitFor()
      assert.deepEqual(await openDetails(), ["Log position 1 · Unstarred", "Log position 3 · Unstarred"])
    })
  }

  for (const [mode, enabled] of [["native", false], ["socket", false], ["socket", true], ["polling", true]]) {
    const title = "the current group prints in displayed order over " + mode + (enabled ? "" : " with scripts disabled")
    test(title, async t => {
      const { page, origin, sent, received } = await open(t, mode, {
        javaScriptEnabled: enabled, viewport: { width: 360, height: 760 },
      })
      const root = (await page.request.get(origin)).url()
      const index = root + "/index"
      const ready = async () => {
        await page.locator((enabled ? "[data-phx-main].phx-connected " : "") + "#field-index").waitFor()
      }
      await page.goto(index)
      await ready()
      const group = page.locator('[data-live-key="unmarked"]')
      const print = button(page, "Print group Other sightings")
      assert.equal(await print.getAttribute("form"), "index-unmarked")
      assert.equal(await page.locator("#print-marked").count(), 0)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      // In the native mode the first request can print with no
      // previously retained index. Exercise expiry of the original
      // order in every client that changes the group before printing.
      const reverse = mode !== "native"
      if (reverse) {
        await button(page, "Reverse order Other sightings").click()
        await button(page, "Restore log order Other sightings").waitFor()
      }
      const expected = reverse ? [first[2], first[0]] : [first[0], first[2]]
      assert.deepEqual(await group.locator(".index-entry h3").allTextContents(), expected)
      const owner = enabled ? await group.getAttribute("data-phx-component") : null
      const posts = []
      page.on("request", request => {
        if (request.isNavigationRequest() && request.method() === "POST") {
          posts.push([request.url(), new URLSearchParams(request.postData())])
        }
      })
      await print.click()
      await page.locator("#printed-group").waitFor()
      assert.equal(posts.length, 1)
      const [[target, fields]] = posts
      assert.equal(target, index)
      assert.deepEqual(fields.getAll("node"), ["unmarked"])
      assert.deepEqual(fields.getAll("action"), [reverse ? "print-reversed" : "print-group"])
      assert.deepEqual(await page.locator("#printed-group li span").allTextContents(), expected)
      assert.equal(await page.locator("#print-log h1").innerText(), "Other sightings")
      assert.equal(await page.locator("script, form, [data-phx-main]").count(), 0)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      if (enabled && mode === "socket") {
        const event = sent.findLast(f => f[3] === "event" && f[4]?.event === "index-toggle")
        assert.equal(event[4].cid, Number(owner))
        const reply = received.find(f => f[1] === event[1] && f[2] === event[2] && f[3] === "phx_reply")
        const cells = reply[4].response.diff.c
        assert.deepEqual(Object.keys(cells), [owner])
        assert.deepEqual(Object.keys(cells[owner]), ["2"])
        assert.match(JSON.stringify(cells[owner]), /phx-trigger-action/)
        assert.doesNotMatch(JSON.stringify(cells[owner]), /Snowy egret|Brown pelican/)
      }
      await link(page, "Back to index").click()
      await ready()
      assert.deepEqual(await group.locator(".index-entry h3").allTextContents(), expected)
      assert.equal(await page.locator("[phx-trigger-action]").count(), 0)
      assert.equal(posts.length, 1)
    })
  }

  test("the field index keeps the nested document when the browser blocks scripts", async t => {
    const { page, origin, sent } = await open(t, "socket", { javaScriptEnabled: false })
    const root = (await page.request.get(origin)).url()
    await page.goto(root + "/index")
    const heading = page.locator('[data-live-key="index"]')
    const other = heading.locator(':scope > [data-live-key="unmarked"]')
    assert.equal(await other.locator(":scope > [data-live-key]").count(), 2)
    await button(page, "Show all details Other sightings").click()
    await button(page, "Hide details Brown pelican").waitFor()
    assert.equal(await other.locator(".index-entry p").count(), 2)
    await button(page, "Group by species").click()
    await button(page, "Group by star").waitFor()
    assert.equal(await other.count(), 0)
    assert.equal(await heading.locator('[data-live-key="species-0"] > [data-live-key="bird-1"] p').count(), 1)
    assert.equal(sent.length, 0)
  })

  for (const mode of ["native", "socket"]) {
    test("the field index renders forty escaped species at a small viewport over " + mode, async t => {
      const live = mode !== "native"
      const { page, origin } = await open(t, mode, { javaScriptEnabled: live, viewport: { width: 360, height: 740 } })
      const start = await page.request.get(origin)
      const url = start.url()
      const csrf = (await start.text()).match(/name="_csrf_token" value="([a-f0-9]+)"/)?.[1]
      assert.ok(csrf)
      const extra = Array.from({ length: 37 }, (_, i) => "Tern " + i + " <note>" + "&".repeat(178))
      const response = await page.request.post(url + "/import", {
        multipart: {
          _csrf_token: csrf, next: "4",
          sightings: { name: "field.txt", mimeType: "text/plain", buffer: Buffer.from(extra.join("\n")) },
        },
        maxRedirects: 0,
      })
      assert.equal(response.status(), 303)
      const visit = await page.goto(url + "/index")
      assert.equal(visit.status(), 200)
      if (live) await page.locator("[data-phx-main].phx-connected #field-index").waitFor()
      await button(page, "Group by species").click()
      await button(page, "Group by star").waitFor()
      assert.equal(await page.locator(".index-entry").count(), 40)
      assert.equal(await page.locator(".index-group").count(), 40)
      assert.equal(await page.locator("note").count(), 0)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      await button(page, "Details " + extra[0]).click()
      await button(page, "Hide details " + extra[0]).waitFor()
      await page.reload()
      if (live) await page.locator("[data-phx-main].phx-connected #field-index").waitFor()
      await button(page, "Hide details " + extra[0]).waitFor()
    })
  }
}
