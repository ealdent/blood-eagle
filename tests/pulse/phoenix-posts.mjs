// A script-free client with the same cookie may preview the open log.
// The single connected owner must see every write to its projection.
import assert from "node:assert/strict"
import { test } from "node:test"
import { connected } from "./phoenix-fixture.mjs"

function uploadTypes({ open, button, rows, first }) {
  for (const mode of ["native", "socket", "polling"]) {
    test("the picker and form agree on a final file extension over " + mode, async t => {
      const native = mode === "native"
      const { page, origin, sent } = await open(t, mode, { javaScriptEnabled: !native })
      if (native) await page.goto(origin)
      else await connected(page, origin)
      const picker = page.locator("#sightings")
      assert.equal(await picker.getAttribute("accept"), "text/plain,.txt")
      const unknown = { mimeType: "application/octet-stream", buffer: Buffer.from("Merlin") }
      await picker.setInputFiles({ ...unknown, name: "birds.txt.bak" })
      if (native) await button(page, "Import").click()
      await page.locator('#sightings[aria-invalid="true"]').waitFor()
      assert.equal(await picker.getAttribute("data-phx-active-refs"), "")
      assert.deepEqual(await rows(page), first)
      await picker.setInputFiles({ ...unknown, name: "birds.TXT" })
      if (!native) await page.locator(".transfer").waitFor()
      await button(page, "Import").click()
      await page.getByRole("heading", { name: "Merlin", exact: true }).waitFor()
      assert.deepEqual(await rows(page), ["Merlin", ...first])
      if (mode === "socket") {
        const grants = sent.filter(f => f[3] === "allow_upload")
        assert.equal(grants.length, 1)
        assert.equal(grants[0][4].entries[0].type, unknown.mimeType)
      }
    })
  }

  test("an empty File.type stays empty through preflight and receives a default only on PUT", async t => {
    const { page, origin, sent } = await open(t, "external")
    await connected(page, origin)
    const put = page.waitForResponse(r => r.request().method() === "PUT")
    // A native File with no type avoids the test runner's extension inference.
    await page.locator("#sightings").evaluate(input => {
      const files = new DataTransfer()
      files.items.add(new File(["Swift"], "untyped.TXT"))
      input.files = files.files
      input.dispatchEvent(new Event("input", { bubbles: true }))
    })
    const response = await put
    assert.equal(response.status(), 204)
    assert.equal(response.request().headers()["content-type"], "application/octet-stream")
    const grant = sent.find(f => f[3] === "allow_upload")
    assert.equal(grant[4].entries[0].type, "")
    await page.locator('#sightings:not([data-phx-done-refs=""])').waitFor()
    assert.deepEqual(await rows(page), first)
    await button(page, "Import").click()
    await page.getByRole("heading", { name: "Swift", exact: true }).waitFor()
    assert.deepEqual(await rows(page), ["Swift", ...first])
  })
}

export function competingPosts({ open, button, rows, first }) {
  uploadTypes({ open, button, rows, first })
  for (const mode of ["socket", "polling"]) {
    test("a native edit of an active log cannot bypass the connected writer over " + mode, async t => {
      const { page, origin } = await open(t, mode)
      await connected(page, origin + "/survey")
      await page.locator("#weather[data-linked]").waitFor()
      await page.locator("#species").fill("Tern")
      await page.getByText("Ready to record Tern", { exact: true }).waitFor()
      const log = page.url()
      const other = await page.context().browser().newContext({ javaScriptEnabled: false })
      t.after(() => other.close())
      await other.addCookies(await page.context().cookies())
      const tab = await other.newPage()
      tab.setDefaultTimeout(20000)
      await tab.goto(log)
      const token = await tab.locator('#activity-bird-1 input[name="_csrf_token"]').inputValue()
      const response = tab.waitForResponse(r => r.request().method() === "POST")
      await button(tab, "Star Brown pelican").click()
      assert.equal((await response).status(), 409)
      await tab.getByText(/open in a connected window/).waitFor()
      const post = async (path, form) => (await other.request.post(log + path, {
        form: { _csrf_token: token, ...form }, maxRedirects: 0,
      })).status()
      assert.equal(await post("", { _csrf_token: "other", action: "delete", key: "bird-1" }), 403)
      assert.equal(await post("", { action: "record", next: "4", species: "Sparrow" }), 409)
      assert.equal(await post("/summary", { mark: "star:false:bird-1" }), 409)
      assert.equal(await post("/weather", { revision: "0", sky: "Rain" }), 409)
      assert.equal(await post("/weather", {
        sheet: "print", notes_revision: "0", "survey[site]": "Pier", "survey[recorder]": "Lea",
      }), 409)
      const upload = await other.request.post(log + "/import", {
        multipart: {
          _csrf_token: token, next: "4",
          sightings: { name: "field.txt", mimeType: "text/plain", buffer: Buffer.from("Pelican") },
        },
        maxRedirects: 0,
      })
      assert.equal(upload.status(), 409)
      assert.equal(await page.locator("#species").inputValue(), "Tern")
      assert.deepEqual(await rows(page), first)
      await button(page, "Star Brown pelican").click()
      await button(page, "Unstar Brown pelican").waitFor()
      assert.equal(await page.locator("#species").inputValue(), "Tern")
      await button(page, "Record").click()
      await page.getByRole("heading", { name: "Tern", exact: true }).waitFor()
      assert.deepEqual(await rows(page), ["Tern", ...first])

      // A different log under the same visitor cookie remains fully
      // editable through ordinary form navigation.
      await tab.goto(origin + "/survey")
      assert.notEqual(tab.url(), log)
      await button(tab, "Star Brown pelican").click()
      await button(tab, "Unstar Brown pelican").waitFor()
      assert.deepEqual(await rows(tab), first)
    })
  }
}
