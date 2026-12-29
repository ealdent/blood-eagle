// Exercise the optional LiveSocket editor on two tabs of one account.
// The ordinary HTML form remains the fallback for native navigation.
import assert from "node:assert/strict"

export async function checkEditor(page, writer, path, checks) {
  const connected = "[data-phx-main].phx-connected"
  const original = await page.locator(connected).getAttribute("id")
  const articles = page.locator("article")
  const row = (tab, title) => tab.locator("article").filter({ hasText: title }).first()
  const edit = (tab, title) => row(tab, title).getByRole("link", { name: "Edit" }).click()
  const command = (tab, action) => tab.locator('[phx-submit="' + action + '"]')
  const title = form => form.locator('[name$="[title]"]')
  const pin = form => form.locator('[name$="[pin]"]')
  const save = form => form.getByRole("button").click()
  const name = "Marsh <owl> & wren"
  const later = "Evening watch"
  const status = page.locator("#pulse-status")

  await page.getByRole("link", { name: /^Add / }).click()
  const draft = command(page, "create")
  await draft.waitFor()
  const firstRevision = await draft.locator('[name="_pulse_revision"]').inputValue()
  await title(draft).fill("   ")
  await pin(draft).fill("never-reflect-this")
  if (checks) {
    await title(draft).locator("..").getByRole("alert").waitFor()
    assert.equal(await title(draft).getAttribute("aria-invalid"), "true")
    assert.equal(await draft.locator('[name="_pulse_revision"]').inputValue(), firstRevision)
    assert.deepEqual(checks, [{ field: "title", value: "   " }])
    await title(draft).fill("Valid")
    await draft.getByRole("alert").waitFor({ state: "detached" })
    assert.equal(await pin(draft).inputValue(), "never-reflect-this")
    assert.equal(await title(draft).getAttribute("aria-invalid"), null)
    assert.deepEqual(checks[1], { field: "title", value: "Valid" })
    await title(draft).fill("   ")
  }
  await save(draft)
  // An inline check may already have rendered the alert. Wait for the
  // server's write response before reading the replacement form.
  await status.filter({ hasText: "Review the highlighted fields." }).waitFor()
  await draft.getByRole("alert").first().waitFor()
  assert.notEqual(await draft.locator('[name="_pulse_revision"]').inputValue(), firstRevision)
  assert.ok(!(await page.content()).includes("never-reflect-this"))
  await title(draft).fill(name)
  await pin(draft).fill("new-secret")
  await save(draft)
  await row(page, name).waitFor()
  await draft.waitFor({ state: "detached" })
  assert.equal(await articles.locator("owl").count(), 0)
  await status.filter({ hasText: "Saved" }).waitFor()
  assert.equal(await page.locator(connected).getAttribute("id"), original)

  await writer.goto(path)
  await writer.locator(connected).waitFor()
  for (const tab of [page, writer]) {
    await edit(tab, name)
    const form = command(tab, "update")
    await form.waitFor()
    assert.equal(await title(form).inputValue(), name)
    assert.equal(await pin(form).inputValue(), "")
  }
  const stale = command(page, "update")
  await title(stale).fill("Keep this draft")
  await title(command(writer, "update")).fill(later)
  await save(command(writer, "update"))
  await row(writer, later).waitFor()
  await row(page, later).waitFor()
  assert.equal(await title(stale).inputValue(), "Keep this draft")
  assert.equal(await stale.locator('[name="version"]').inputValue(), "1")
  await save(stale)
  await page.getByText("This record changed.", { exact: false }).waitFor()
  await page.getByRole("link", { name: "Dismiss" }).click()
  await edit(page, later)
  const remove = command(page, "delete")
  await remove.waitFor()
  assert.equal(await remove.locator('[name="version"]').inputValue(), "2")
  await save(remove)
  await row(page, later).waitFor({ state: "detached" })
  await row(writer, later).waitFor({ state: "detached" })
  await status.filter({ hasText: "Deleted" }).waitFor()
  assert.equal(await page.locator(connected).getAttribute("id"), original)
}

// Both a history traversal and an ordinary GET must select the same row.
export async function checkBookmarks(page, writer, base, title, other, seen) {
  const connected = "[data-phx-main].phx-connected"
  const root = await page.locator(connected).getAttribute("id")
  const link = page.getByRole("link", { name: title, exact: true })
  const path = await link.getAttribute("href")
  const details = page.locator('[data-pulse-page="show"]')
  const form = page.locator('form[phx-submit="update"]')
  const field = form.locator('[name$="[title]"]')
  const detail = page.locator('[data-pulse-page="show"] dd').first()
  const location = async (tab, local) => {
    await tab.waitForURL(url => url.pathname + url.search === local)
  }
  const before = seen.patches.length
  await link.click()
  await location(page, path)
  await details.getByText(title, { exact: true }).waitFor()
  await details.getByRole("link", { name: /^Edit / }).click()
  const edit = path + "/edit?return_to=show"
  await location(page, edit)
  assert.equal(await field.inputValue(), title)
  await field.fill("Abandon this draft")
  await page.goBack()
  await details.waitFor()
  await location(page, path)
  await page.goForward()
  await location(page, edit)
  assert.equal(await field.inputValue(), title)
  await page.getByRole("link", { name: "Cancel" }).click()
  await location(page, path)
  await details.waitFor()
  assert.equal(await page.locator(connected).getAttribute("id"), root)
  assert.deepEqual(seen.patches.slice(before), [path, edit, path, edit, path])
  assert.equal((await other.request.get(path)).status(), 404)
  assert.equal((await other.request.get(edit)).status(), 404)

  // A rejoin to the new address keeps the same page. An independent
  // GET opens a second editor and committed changes refresh the details.
  const joins = seen.joins
  const rejoined = page.waitForEvent("websocket").then(socket =>
    socket.waitForEvent("framereceived", ({ payload }) => {
      const [, , topic, event, data] = JSON.parse(payload)
      return topic.startsWith("lv:") && event === "phx_reply" && !!data.response?.rendered
    }))
  await page.evaluate(() => window.activeSocket.close())
  await rejoined
  assert.equal(seen.joins, joins + 1)
  assert.equal(await page.locator(connected).getAttribute("id"), root)
  assert.equal((await writer.goto(edit)).status(), 200)
  await writer.locator(connected).waitFor()
  const editor = writer.locator('form[phx-submit="update"]')
  const updated = "New marsh boundary"
  await editor.locator('[name$="[title]"]').fill(updated)
  await editor.locator('[name$="[pin]"]').fill("private-note")
  await editor.getByRole("button").click()
  await location(writer, path)
  await writer.locator('[data-pulse-page="show"]').getByText(updated, { exact: true }).waitFor()
  await detail.filter({ hasText: updated }).waitFor()
  assert.ok(!(await details.innerText()).includes("private-note"))
  await details.getByRole("link", { name: /^Back to / }).click()
  await location(page, base)
  await details.waitFor({ state: "detached" })
  assert.equal(await page.locator(connected).getAttribute("id"), root)
}
