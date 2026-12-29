// Run against a Field log build before and after changing template reuse.
// Count only requests made after initial connection and validation.
import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import { basename } from "node:path"
import { board, connected, observe, root } from "../../tests/pulse/phoenix-fixture.mjs"

if (!process.argv[2]) throw new Error("Expected the Field log executable")
const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim()
const checkout = { revision: git("rev-parse", "HEAD"), modified: Boolean(git("status", "--porcelain")) }
const { browser, origin, stop } = await board("socket")
const size = value => Buffer.byteLength(JSON.stringify(value))

function visible(page) {
  return page.locator("[data-live-key^='bird-']").evaluateAll(cards => cards.map(card => ({
    key: card.dataset.liveKey,
    id: Number(card.dataset.phxComponent),
    title: card.querySelector("h2").textContent,
    hidden: card.querySelector("[name=key]").value,
    intent: card.querySelector(".native-mark").value,
  })))
}

async function trial(count, starred) {
  const context = await browser.newContext()
  try {
    const page = await context.newPage()
    const { sent, received } = observe(page)
    const first = await context.request.get(origin)
    assert.equal(first.status(), 200)
    const url = first.url()
    const csrf = (await first.text()).match(/name="csrf-token" content="([0-9a-f]+)"/)?.[1]
    assert.ok(csrf)
    for (let i = 4; i <= count; i++) {
      const response = await context.request.post(url, {
        form: { _csrf_token: csrf, next: String(i), action: "record", species: "Species " + i }, maxRedirects: 0,
      })
      assert.equal(response.status(), 303)
    }
    await connected(page, url)
    const all = await visible(page)
    assert.equal(all.length, count)
    if (starred) {
      await page.getByRole("link", { name: "Starred", exact: true }).click()
      await page.waitForURL(url + "/starred")
      await page.waitForFunction(() => document.querySelectorAll("article").length === 1)
    }
    const mounted = await visible(page)
    assert.equal(mounted.length, starred ? 1 : count)
    const prior = new Map(mounted.map(row => [row.key, row.id]))
    const species = "Marsh harrier & <North>"
    await page.locator("#species").fill(species)
    await page.getByText("Ready to record " + species, { exact: true }).waitFor()
    await page.getByRole("button", { name: "Record", exact: true }).click()
    await page.locator('#status[data-recorded="' + (count + 1) + '"]').waitFor()
    await page.waitForURL(url)
    const rows = await visible(page)
    assert.deepEqual(rows.map(x => x.title), [species, ...all.map(x => x.title)])
    assert.equal(new Set(rows.map(x => x.id)).size, count + 1)
    assert.equal(sent.filter(frame => frame[3] === "phx_join").length, 1)
    const calls = sent.filter(frame => frame[3] === "event" && frame[4].event === "record")
    assert.equal(calls.length, 1)
    const reply = received.find(frame => frame[3] === "phx_reply" && frame[1] === calls[0][1])
    assert.equal(reply[4].status, "ok")
    const cards = []
    for (const item of rows) {
      assert.equal(item.key, item.hidden)
      assert.equal(item.intent, item.key === "bird-2" ? "unstar" : "star")
      if (prior.has(item.key)) {
        assert.equal(item.id, prior.get(item.key))
        continue
      }
      const cell = reply[4].response.diff.c[item.id]
      const source = Array.isArray(cell.s) ? 0 : cell.s
      if (source < 0) assert.ok(mounted.some(x => x.id === -source))
      cards.push({ id: item.id, source, bytes: size(cell) })
    }
    assert.equal(cards.length, count + 1 - mounted.length)
    // Exercise a second sparse change and its ordinary form on an entering card.
    const firstCard = page.locator("#activity-bird-" + (count + 1))
    await firstCard.locator(".pulse-mark").click()
    await firstCard.locator('.native-mark[value="unstar"]').waitFor({ state: "attached" })
    assert.equal((await visible(page))[0].id, cards[0].id)
    const form = await firstCard.evaluate(form => Object.fromEntries(new FormData(form, form.querySelector(".native-mark"))))
    assert.deepEqual(form, { _csrf_token: csrf, key: rows[0].key, action: "unstar" })
    return { count, from: starred ? "starred" : "all", mounted: mounted.length, incoming: cards.length,
      reply_bytes: size(reply), card_bytes: cards.reduce((sum, x) => sum + x.bytes, 0), cards }
  } finally { await context.close() }
}

try {
  const tests = []
  for (const count of [3, 39]) {
    for (const starred of [false, true]) tests.push(await trial(count, starred))
  }
  console.log(JSON.stringify({ checkout, binary: basename(process.argv[2]), browser: browser.version(), tests }, null, 2))
} finally { await stop() }
