// Exercise released, unmodified LiveSocket assets. This test never constructs
// the rendered tree or applies a DOM patch itself.
import assert from "node:assert/strict"
import { copyFile, mkdir, mkdtemp, readFile, rm } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { after, test } from "node:test"
import { app, board, connected, observe } from "./phoenix-fixture.mjs"
import { censusCases } from "./phoenix-census.mjs"
import { competingPosts } from "./phoenix-posts.mjs"
import { bookmarkCases } from "./phoenix-location.mjs"
import { closeCases } from "./phoenix-closed.mjs"
import { outlineCases } from "./phoenix-outline.mjs"

const servers = new Map()
after(async () => {
  for (const { stop } of servers.values()) await stop()
})

async function open(t, mode, options = {}) {
  if (!servers.has(mode)) servers.set(mode, await board(mode))
  const { browser, origin } = servers.get(mode)
  const context = await browser.newContext(options)
  t.after(() => context.close())
  const page = await context.newPage()
  const problems = []
  const checkUrl = url => {
    const params = new URL(url).searchParams
    if (params.has("_csrf_token")) problems.push("Form token appeared in a URL")
    if (params.has("_resume")) problems.push("Tab hint appeared in a URL")
  }
  page.on("websocket", socket => checkUrl(socket.url()))
  page.on("request", request => checkUrl(request.url()))
  page.on("pageerror", error => problems.push(error.message))
  page.on("console", event => {
    if (/version mismatch|no component for CID|unknown hook|illegal input|duplicate id/i.test(event.text())) {
      problems.push(event.text())
    }
  })
  t.after(() => assert.deepEqual(problems, []))
  page.setDefaultTimeout(20000)
  return { page, origin, ...observe(page) }
}

// A busy browser can resume before a polling assertion sees the temporary
// disconnect class. Wait for the real replacement socket and joins instead.
async function interrupt(page, received, roots) {
  const next = page.waitForEvent("websocket")
  const start = received.length
  await page.evaluate(() => window.disconnect())
  const socket = await next
  const joined = () => received.slice(start).filter(f =>
    f[3] === "phx_reply" && f[4]?.status === "ok" && f[4].response?.rendered,
  ).length >= roots
  if (!joined()) await socket.waitForEvent("framereceived", { predicate: joined, timeout: 30000 })
}

const button = (page, name) => page.getByRole("button", { name, exact: true })
const link = (page, name) => page.getByRole("link", { name, exact: true })
const rows = page => page.locator("article h2").allTextContents()
const first = ["Brown pelican", "Black oystercatcher", "Snowy egret"]

for (const mode of ["socket", "polling"]) {
  test("a stale tracked module offers a manual reload and keeps the current page over " + mode, async t => {
    const { browser, origin, stop } = await board(mode, undefined, { env: { PHXBOARD_RELEASE: "blue-2" } })
    t.after(stop)
    const page = await browser.newPage({ viewport: { width: 360, height: 800 } })
    const { sent, received } = observe(page)
    await captureDisconnect(page)
    await connected(page, origin)
    const active = "/assets/log-blue-2.js"
    const stale = "/assets/log-blue-1.js"
    const module = page.locator("script[phx-track-static]")
    const warning = page.locator("#asset-update")
    assert.equal(await module.getAttribute("src"), active)
    assert.equal(await warning.getAttribute("role"), "status")
    assert.ok(await warning.isHidden())
    assert.equal((await page.request.get(origin + stale)).status(), 404)
    if (mode === "socket") {
      const first = sent.find(f => f[3] === "phx_join")
      const root = page.locator("[data-phx-main]")
      assert.equal(first[2], "lv:" + await root.getAttribute("id"))
      assert.equal(first[4].session, await root.getAttribute("data-phx-session"))
      assert.equal(first[4].url, page.url())
      assert.equal(first[4].static, null)
      assert.equal(first[4].sticky, false)
      assert.deepEqual(first[4].params, {
        _csrf_token: await page.locator('meta[name="csrf-token"]').getAttribute("content"),
        _track_static: [origin + active], _mounts: 0, _mount_attempts: 0,
      })
    }
    // Simulate a document left open across a deploy. Changing a module
    // element's src after execution keeps the current module running.
    await module.evaluate((tag, old) => { tag.src = old }, stale)
    let documents = 0
    page.on("request", req => { if (req.isNavigationRequest()) documents++ })
    if (mode === "socket") {
      await page.locator("#species").fill("Harrier")
      await page.getByText("Ready to record Harrier", { exact: true }).waitFor()
      await interrupt(page, received, 1)
      await warning.waitFor()
      const next = sent.findLast(f => f[3] === "phx_join")
      assert.deepEqual(next[4].params._track_static, [origin + stale])
      assert.equal(await page.locator("#species").inputValue(), "Harrier")
      await button(page, "Record").click()
      await page.getByRole("heading", { name: "Harrier" }).waitFor()
    } else {
      await link(page, "Summary").click()
      await page.locator("[data-phx-main].phx-connected #summary").waitFor()
      await warning.waitFor()
    }
    assert.equal(documents, 0)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    const previous = page.url()
    await Promise.all([page.waitForEvent("load"), button(page, "Reload field log").click()])
    await page.locator("[data-phx-main].phx-connected").waitFor()
    assert.equal(page.url(), previous)
    assert.equal(documents, 1)
    assert.ok(await warning.isHidden())
    assert.equal(await module.getAttribute("src"), active)
    if (mode === "socket") {
      assert.equal((await rows(page))[0], "Harrier")
      const native = await browser.newPage({ javaScriptEnabled: false })
      await native.goto(origin)
      assert.ok(await native.locator("#asset-update").isHidden())
      await native.locator("#species").fill("Swallow")
      await button(native, "Record").click()
      assert.equal((await rows(native))[0], "Swallow")
    } else assert.equal(await page.locator("#summary-all").innerText(), "3")
  })
}

test("a standalone native deployment reads only the configured stylesheet and observer layout", async () => {
  const dir = await mkdtemp(join(tmpdir(), "phxboard-"))
  try {
    const target = join(dir, "assets")
    await mkdir(target)
    for (const name of ["log.css", "observer.html"]) {
      await copyFile(join(app, name), join(target, name))
    }
    const { origin, browser, stop } = await board("native", undefined, {
      cwd: dir, env: { PHXBOARD_ASSETS: target },
    })
    try {
      const page = await browser.newPage({ javaScriptEnabled: false })
      await page.goto(origin)
      assert.deepEqual(await rows(page), first)
      assert.equal(await page.locator("script").count(), 0)
      const css = await page.request.get(origin + "/log.css")
      assert.equal(await css.text(), await readFile(join(target, "log.css"), "utf8"))
    } finally { await stop() }
  } finally { await rm(dir, { recursive: true, force: true }) }
})

test("default mode needs no browser packages and exposes no LiveSocket assets", async t => {
  const { page, origin, sent } = await open(t, "native", { viewport: { width: 360, height: 800 } })
  await page.goto(origin)
  assert.deepEqual(await rows(page), first)
  assert.equal(await page.title(), "All sightings · Field log")
  assert.equal(await page.locator("script, [data-phx-main]").count(), 0)
  assert.equal((await page.request.get(origin + "/log.js")).status(), 404)
  const separate = await page.context().browser().newContext()
  try {
    assert.equal((await separate.request.get(page.url())).status(), 410)
  } finally { await separate.close() }
  const rejected = await page.request.post(page.url(), {
    form: { action: "delete", key: "bird-1", _csrf_token: "other" },
  })
  assert.equal(rejected.status(), 403)
  await button(page, "Star Brown pelican").click()
  await link(page, "Starred").click()
  assert.deepEqual(await rows(page), first.slice(0, 2))
  await page.locator("#species").fill("Tern & <gull>")
  await button(page, "Record").click()
  assert.deepEqual(await rows(page), ["Tern & <gull>", ...first])
  await button(page, "Move Snowy egret to top").click()
  assert.equal((await rows(page))[0], "Snowy egret")
  await button(page, "Remove Brown pelican").click()
  assert.deepEqual(await rows(page), ["Snowy egret", "Tern & <gull>", "Black oystercatcher"])
  assert.equal(sent.length, 0)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
})

test("native forms also work when a browser disables the elected JavaScript", async t => {
  const { page, origin, sent } = await open(t, "socket", { javaScriptEnabled: false })
  await page.goto(origin)
  assert.ok(await page.locator("#sightings-drop .drop-note").isHidden())
  assert.ok(await page.locator("#sightings").isEnabled())
  await page.locator("#species").fill("Sandpiper")
  await button(page, "Record").click()
  assert.equal((await rows(page))[0], "Sandpiper")
  await button(page, "Star Sandpiper").click()
  await link(page, "Starred").click()
  assert.deepEqual(await rows(page), ["Sandpiper", "Black oystercatcher"])
  assert.equal(await page.title(), "Starred sightings · Field log")
  assert.equal(sent.length, 0)
})

test("stock LiveSocket joins, targets one component, moves a retained row and prunes retired CIDs", async t => {
  const { page, origin, sent, received } = await open(t, "socket")
  await connected(page, origin)
  const url = page.url()
  for (const [pkg, file] of [["phoenix", "phoenix.mjs"], ["phoenix_live_view", "phoenix_live_view.esm.js"]]) {
    const served = await (await page.request.get(origin + "/" + file)).body()
    assert.ok(served.equals(await readFile(app + "/node_modules/" + pkg + "/priv/static/" + file)))
  }
  const joined = received.find(frame => frame[4].response?.rendered)?.[4].response
  assert.equal(joined.liveview_version, "1.2.0")
  assert.equal(joined.rendered["0"].k.kc, 8)
  assert.deepEqual(joined.rendered.e, [["field:count", 3]])
  assert.ok(!sent.some(frame => frame[4]?.type === "hook"))
  assert.equal(await page.locator("#status").textContent(), "3 sightings")
  const other = await page.locator("#name-bird-2").elementHandle()
  const article = page.locator('[data-live-key="bird-1"]')
  const cid = Number(await article.getAttribute("data-phx-component"))
  await button(page, "Star Brown pelican").click()
  await button(page, "Unstar Brown pelican").waitFor()
  const mark = sent.find(frame => frame[4].event === "star")
  assert.equal(mark[4].type, "click")
  assert.equal(mark[4].cid, cid)
  const update = received.find(frame => frame[1] === mark[1])?.[4].response.diff
  assert.deepEqual(Object.keys(update.c), [String(cid)])
  assert.deepEqual(Object.keys(update.c[cid]), ["2"])
  const initial = joined.rendered.c[cid]["2"]
  assert.ok(initial.s.length > 2)
  const sibling = Number(await page.locator('[data-live-key="bird-2"]').getAttribute("data-phx-component"))
  assert.equal(joined.rendered.c[sibling].s, cid)
  const values = update.c[cid]["2"]
  assert.equal(typeof values, "object")
  assert.ok(!("s" in values))
  assert.ok(Object.values(values).includes("Unstar"))
  assert.ok(Object.values(values).includes("true"))
  assert.equal(Object.values(values).includes("Brown pelican"), false)
  assert.ok(JSON.stringify(values).length < JSON.stringify(initial).length / 3)
  assert.equal(await article.locator(".native-mark").getAttribute("value"), "unstar")
  assert.ok(!update["0"])
  assert.equal(await other.evaluate(node => node === document.getElementById("name-bird-2")), true)
  await button(page, "Unstar Black oystercatcher").click()
  await button(page, "Star Black oystercatcher").waitFor()
  await button(page, "Unstar Brown pelican").waitFor()
  assert.equal(await page.locator("#activity-bird-2 input[name=key]").inputValue(), "bird-2")
  await button(page, "Move Black oystercatcher to top").click()
  await page.waitForFunction(() => document.querySelector("article h2").id === "name-bird-2")
  assert.equal(await other.evaluate(node => node === document.querySelector("article h2")), true)
  await button(page, "Remove Brown pelican").click()
  await article.waitFor({ state: "detached" })
  await button(page, "Star Snowy egret").click()
  await button(page, "Unstar Snowy egret").waitFor()
  assert.deepEqual(await rows(page), ["Black oystercatcher", "Snowy egret"])
  assert.equal(page.url(), url)
  assert.equal(sent.filter(frame => frame[3] === "phx_join").length, 1)
  assert.ok(sent.some(frame => frame[3] === "cids_destroyed" && frame[4].cids.includes(cid)))
})

for (const mode of ["socket", "polling"]) {
  test("server events bracket removal and preserve keyboard position over " + mode, async t => {
    const { page, origin, received } = await open(t, mode)
    await connected(page, origin)
    const changes = await page.evaluateHandle(() => {
      const seen = []
      for (const step of ["removing", "removed"]) {
        window.addEventListener("phx:field:" + step, ({ detail: key }) => {
          seen.push([step, key, !!document.getElementById("activity-" + key)])
        })
      }
      return seen
    })
    await button(page, "Remove Black oystercatcher").focus()
    await page.keyboard.press("Enter")
    await page.locator("#activity-bird-3 .pulse-mark:focus").waitFor()
    assert.deepEqual(await changes.jsonValue(), [
      ["removing", "bird-2", true], ["removed", "bird-2", false],
    ])
    if (mode === "socket") {
      const reply = received.find(frame => frame[4]?.response?.diff?.e?.some(e => e[0] === "field:removing"))
      assert.deepEqual(reply[4].response.diff.e.slice(0, 2), [
        ["field:removing", "bird-2", true], ["field:removed", "bird-2"],
      ])
    }
    await button(page, "Remove Snowy egret").click()
    await page.locator("#activity-bird-1 .pulse-mark:focus").waitFor()
    await button(page, "Remove Brown pelican").click()
    await page.locator("#species:focus").waitFor()
    assert.deepEqual(await rows(page), [])
    assert.deepEqual((await changes.jsonValue()).slice(2), [
      ["removing", "bird-3", true], ["removed", "bird-3", false],
      ["removing", "bird-1", true], ["removed", "bird-1", false],
    ])
  })
}

test("removing a row from a filter respects a newer focus choice", async t => {
  const { page, origin } = await open(t, "socket")
  await connected(page, origin)
  await button(page, "Star Snowy egret").click()
  await button(page, "Unstar Snowy egret").waitFor()
  await link(page, "Starred").click()
  await page.waitForFunction(() => document.querySelectorAll("article").length === 2)
  await page.evaluate(() => {
    window.addEventListener("phx:field:removing", () => document.getElementById("species").focus(), { once: true })
  })
  await button(page, "Unstar Black oystercatcher").click()
  await page.locator("#activity-bird-2").waitFor({ state: "detached" })
  await page.evaluate(() => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(ok))))
  assert.equal(await page.locator("#species:focus").count(), 1)
  assert.deepEqual(await rows(page), ["Snowy egret"])
})

test("debounced forms, hook events and history round trip through LiveView patches", async t => {
  const { page, origin, sent, received } = await open(t, "socket", { viewport: { width: 380, height: 820 } })
  await connected(page, origin)
  const all = page.url()
  await link(page, "Starred").click()
  await page.waitForURL(all + "/starred")
  assert.deepEqual(await rows(page), ["Black oystercatcher"])
  await page.waitForFunction(() => document.title === "Starred sightings · Field log")
  assert.equal(await page.locator("title").getAttribute("data-suffix"), " · Field log")
  assert.equal(await page.locator("title").getAttribute("data-default"), "All sightings")
  const patch = received.find(frame => frame[4]?.response?.diff?.t === "Starred sightings")
  assert.ok(patch, "the patch should only carry the changing title")
  const species = page.locator("#species")
  await species.fill("   ")
  await page.locator('#species[aria-invalid="true"]').waitFor()
  assert.ok((await page.locator("#hint").textContent()).includes("Enter a species name"))
  const beforeEditing = sent.length
  await species.focus()
  await species.evaluate(node => {
    for (const value of ["K", "Ki", "Kingfisher & <b>"]) {
      node.value = value
      node.dispatchEvent(new InputEvent("input", { bubbles: true }))
    }
  })
  await page.getByText("Ready to record Kingfisher & <b>", { exact: true }).waitFor()
  const changes = sent.slice(beforeEditing).filter(frame => frame[4].event === "check")
  assert.equal(changes.length, 1)
  assert.equal(changes[0][4].meta._target, "species")
  const validation = received.find(frame => frame[1] === changes[0][1])?.[4].response.diff
  const edited = Object.values(validation.c)[0][2]
  assert.ok(!("s" in edited))
  assert.ok(Object.values(edited).some(text => text.includes("Kingfisher &amp; &lt;b&gt;")))
  assert.equal(JSON.stringify(edited).includes("_csrf_token"), false)
  await button(page, "Record").click()
  await page.locator('#status[data-recorded="4"]').waitFor()
  await page.waitForURL(all)
  assert.equal(await species.inputValue(), "")
  await page.waitForFunction(() => document.activeElement.id === "species")
  assert.deepEqual(await rows(page), ["Kingfisher & <b>", ...first])
  assert.equal(await page.locator("article h2 b").count(), 0)
  assert.ok(received.some(frame => frame[4].response?.live_patch?.kind === "push"))
  // The only previously visible sighting can supply the fields for all
  // three entering cards, including the newly recorded species.
  const record = sent.findLast(frame => frame[3] === "event" && frame[4]?.event === "record")
  const inserted = received.findLast(frame => frame[3] === "phx_reply" && frame[1] === record[1])
  const cid = async key => Number(await page.locator('[data-live-key="' + key + '"]').getAttribute("data-phx-component"))
  const source = await cid("bird-2")
  assert.ok(source > 0)
  for (const key of ["bird-4", "bird-1", "bird-3"]) {
    const cell = inserted[4].response.diff.c[await cid(key)]
    assert.equal(cell.s, -source)
    assert.doesNotMatch(JSON.stringify(cell), /_csrf_token|<article/)
    assert.equal(await page.locator("#activity-" + key + " input[name=key]").inputValue(), key)
    assert.equal(await page.locator("#activity-" + key + " .native-mark").getAttribute("value"), "star")
  }
  await page.goBack()
  await page.waitForURL(all + "/starred")
  await page.waitForFunction(() => document.querySelectorAll("article").length === 1)
  await page.goForward()
  await page.waitForURL(all)
  await page.waitForFunction(() => document.querySelectorAll("article").length === 4)
  assert.equal(sent.filter(frame => frame[3] === "phx_join").length, 1)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.reload()
  await page.locator('#status[data-count="4"]').waitFor()
  assert.equal((await rows(page))[0], "Kingfisher & <b>")
})

test("an interrupted component acknowledgement rejoins with the committed render", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          if (window.dropPatch && JSON.parse(event.data)[4]?.response?.diff?.c) {
            event.stopImmediatePropagation()
            window.dropPatch = false
            this.close()
          }
        })
      }
    }
  })
  await connected(page, origin)
  await page.evaluate(() => { window.dropPatch = true })
  await button(page, "Star Brown pelican").click()
  await button(page, "Unstar Brown pelican").waitFor()
  assert.equal(sent.filter(frame => frame[4].event === "star").length, 1)
  assert.ok(sent.filter(frame => frame[3] === "phx_join").length >= 2)
  await link(page, "Starred").click()
  await page.waitForFunction(() => document.querySelectorAll("article").length === 2)
})

test("a missing owner declines the mount and opens the script-free expiry page once", async t => {
  const { page, origin, received } = await open(t, "socket")
  await captureDisconnect(page)
  await connected(page, origin)
  const old = page.url()
  // Establish another ordinary visitor session, as when site data was cleared.
  await page.context().clearCookies()
  const fresh = await page.request.get(origin)
  assert.equal(fresh.status(), 200)
  assert.notEqual(fresh.url(), old)
  assert.equal((await page.request.get(old)).status(), 410)
  let documents = 0
  page.on("request", r => { if (r.isNavigationRequest()) documents++ })
  const response = page.waitForResponse(r => r.url() === origin + "/expired")
  await page.evaluate(() => {
    window.addEventListener("phx:eagle:announce", event => sessionStorage.setItem("last-notice", event.detail.value))
    window.disconnect()
  })
  assert.equal((await response).status(), 410)
  await page.locator("#expired").waitFor()
  assert.equal(await page.title(), "Log expired · Field log")
  assert.equal(await page.locator("script").count(), 0)
  assert.equal(await page.evaluate(() => sessionStorage.getItem("last-notice")), "Log expired")
  assert.equal(documents, 1)
  const denied = received.find(f => f[3] === "phx_reply" && f[4].status === "error" && f[4].response?.redirect)
  assert.deepEqual(denied?.[4].response, {
    redirect: { to: "/expired" }, events: [["eagle:announce", { value: "Log expired" }]],
  })
  await link(page, "Start a new log").click()
  await page.locator("[data-phx-main].phx-connected #status[data-count]").waitFor()
  assert.notEqual(page.url(), old)
  assert.deepEqual(await rows(page), first)
})

test("the same LiveSocket application works with Phoenix LongPoll", async t => {
  const { page, origin, sent } = await open(t, "polling")
  const requests = []
  page.on("request", request => {
    if (request.url().includes("/live/longpoll")) requests.push(request.method())
  })
  await connected(page, origin)
  await button(page, "Star Snowy egret").click()
  await button(page, "Unstar Snowy egret").waitFor()
  await link(page, "Starred").click()
  await page.waitForFunction(() => document.querySelectorAll("article").length === 2)
  assert.deepEqual(await rows(page), ["Black oystercatcher", "Snowy egret"])
  assert.equal(sent.length, 0)
  assert.ok(requests.includes("GET") && requests.includes("POST"))
})

function listFile(text, name = "birds.txt") {
  return { name, mimeType: "text/plain", buffer: Buffer.from(text) }
}

// Two tiny RGB PNGs with distinct dimensions so a moved preview can be
// checked against the actual selected file, independently of its label.
function pngFile(wide = false) {
  const data = wide
    ? "iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAIAAAB7QOjdAAAADUlEQVR4nGNgmNkBRAAG3gJD9johVgAAAABJRU5ErkJggg=="
    : "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgmNkBAAG+ASJvIbLsAAAAAElFTkSuQmCC"
  return { name: wide ? "pair & gull.png" : "nest.png", mimeType: "image/png", buffer: Buffer.from(data, "base64") }
}

for (const mode of ["native", "socket"]) {
  test("a script-free photo check reads multipart PNG dimensions and rejects an invalid group over " + mode, async t => {
    const { page, origin } = await open(t, mode, { javaScriptEnabled: false })
    await page.goto(origin + "/photos")
    const picker = page.getByLabel("Check image dimensions")
    assert.equal(await picker.getAttribute("accept"), "image/png,.png")
    assert.equal(await page.locator("#import img").count(), 0)
    await picker.setInputFiles([pngFile(), { ...pngFile(true), buffer: Buffer.from("invalid") }])
    const invalid = page.waitForResponse(response => response.url().endsWith("/import"))
    await button(page, "Check").click()
    assert.equal((await invalid).status(), 422)
    assert.equal(await picker.getAttribute("aria-invalid"), "true")
    assert.doesNotMatch(await page.locator("#import-note").textContent(), / × /)
    await picker.setInputFiles([pngFile(), listFile("Gull", "wrong & label.txt")])
    await button(page, "Check").click()
    await page.getByText("Choose a PNG instead of wrong & label.txt.", { exact: true }).waitFor()
    await picker.setInputFiles([pngFile(), pngFile(true)])
    await button(page, "Check").click()
    await page.getByText("PNG dimensions · 1 × 1 px · 2 × 1 px", { exact: true }).waitFor()
    assert.equal(await page.locator("#import img").count(), 0)
    assert.deepEqual(await rows(page), first)
  })
}

for (const mode of ["socket", "polling"]) {
  test("stock image previews retain the moved file and release only removed URLs over " + mode, async t => {
    const { page, origin, sent, received, binary } = await open(t, mode, { viewport: { width: 360, height: 790 } })
    if (mode === "socket") await captureDisconnect(page)
    await page.addInitScript(() => {
      const release = URL.revokeObjectURL.bind(URL)
      window.releasedImages = []
      URL.revokeObjectURL = url => { window.releasedImages.push(url); release(url) }
    })
    await connected(page, origin + "/photos")
    const picker = page.getByLabel("Check image dimensions")
    const previews = page.locator("#import img")
    await picker.setInputFiles([pngFile(), pngFile(true)])
    await page.waitForFunction(() => {
      const images = document.querySelectorAll("#import img")
      return images.length === 2 && images[0].naturalWidth === 1 && images[1].naturalWidth === 2
    })
    const urls = await previews.evaluateAll(images => images.map(image => image.src))
    assert.ok(urls.every(url => url.startsWith("blob:" + origin)))
    assert.notEqual(urls[0], urls[1])
    assert.equal(await previews.last().getAttribute("alt"), "Preview of pair & gull.png")
    const other = await previews.last().elementHandle()
    assert.equal(binary.length, 0)
    assert.equal(sent.filter(f => f[3] === "allow_upload").length, 0)
    await picker.setInputFiles(listFile("Gull", "wrong & label.txt"))
    await page.getByText("Choose a PNG instead of wrong & label.txt. Your earlier selection is unchanged.", { exact: true }).waitFor()
    await picker.setInputFiles([pngFile(), pngFile(true)])
    await page.getByText("Choose up to three PNG files. Your earlier selection is unchanged.", { exact: true }).waitFor()
    assert.deepEqual(await previews.evaluateAll(images => images.map(image => image.src)), urls)
    assert.deepEqual(await page.evaluate(() => window.releasedImages), [])
    assert.equal(binary.length, 0)
    await button(page, "Cancel nest.png").click()
    await page.waitForFunction(url => window.releasedImages.includes(url), urls[0])
    assert.equal(await previews.count(), 1)
    assert.ok(await other.evaluate((image, url) => image.isConnected && image.src === url && image.naturalWidth === 2, urls[1]))
    assert.deepEqual(await page.evaluate(() => window.releasedImages), [urls[0]])
    await button(page, "Check").click()
    await page.getByText("PNG dimensions · 2 × 1 px", { exact: true }).waitFor()
    await page.waitForFunction(url => window.releasedImages.includes(url), urls[1])
    assert.deepEqual(await page.evaluate(() => window.releasedImages), urls)
    assert.equal(await previews.count(), 0)
    assert.equal(await picker.getAttribute("data-phx-active-refs"), "")
    if (mode === "socket") {
      assert.equal(binary.length, 1)
      const allowed = sent.find(f => f[3] === "allow_upload")[4].entries
      assert.deepEqual(allowed.map(entry => entry.name), ["pair & gull.png"])
      await picker.setInputFiles(pngFile())
      await page.waitForFunction(() => document.querySelector("#import img")?.naturalWidth === 1)
      const expired = await previews.getAttribute("src")
      await interrupt(page, received, 1)
      await page.getByText("Upload interrupted. Choose the file again.", { exact: true }).waitFor()
      await page.waitForFunction(url => window.releasedImages.includes(url), expired)
      assert.equal(await previews.count(), 0)
      assert.equal(await picker.getAttribute("data-phx-active-refs"), "")
      assert.equal(binary.length, 1)
    }
    assert.deepEqual(await rows(page), first)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })
}

for (const [mode, live] of [["native", false], ["socket", false], ["socket", true], ["polling", true]]) {
  test("quick PNG checks release each finished entry over " + mode + (live ? "" : " with scripts disabled"), async t => {
    const { page, origin, sent, binary } = await open(t, mode, {
      javaScriptEnabled: live, viewport: { width: 360, height: 790 },
    })
    if (live) await connected(page, origin + "/photos/quick")
    else await page.goto(origin + "/photos/quick")
    const check = button(page, "Check")
    const files = page.getByLabel("Check image dimensions")
    const results = page.locator("#photo-checks li")
    const wide = pngFile(true)
    const broken = { name: "bad & note.png", mimeType: "image/png", buffer: Buffer.from("bad") }
    const wideResult = "pair & gull.png · 2 × 1 px"
    const problem = "bad & note.png · Unreadable PNG header"
    assert.match(await page.locator("#file-help").textContent(), /sends it immediately/)
    assert.equal(await check.count(), live ? 0 : 1)
    if (live) {
      // Hold just the wide image's read. The real stock uploader can finish
      // the shorter sibling and receive its progress reply independently.
      await page.evaluate(size => {
        const read = FileReader.prototype.readAsArrayBuffer
        FileReader.prototype.readAsArrayBuffer = function (blob) {
          if (blob.size !== size || window.resumeImage) return read.call(this, blob)
          FileReader.prototype.readAsArrayBuffer = read
          window.resumeImage = () => read.call(this, blob)
        }
      }, wide.buffer.length)
    }
    const posts = []
    page.on("request", r => {
      if (r.method() === "POST" && r.url().endsWith("/import")) posts.push(r.url())
    })
    await files.setInputFiles([wide, broken])
    if (live) {
      await results.filter({ hasText: problem }).waitFor()
      await page.waitForFunction(() => typeof window.resumeImage === "function")
      assert.deepEqual(await results.allTextContents(), [problem])
      assert.equal((await files.getAttribute("data-phx-active-refs")).split(",").filter(Boolean).length, 1)
      assert.equal(await page.locator("#import img").count(), 1)
      assert.equal(await page.locator("#import img").getAttribute("alt"), "Preview of pair & gull.png")
      if (mode === "socket") assert.equal(binary.length, 1)
      await page.evaluate(() => window.resumeImage())
    } else await check.click()
    await results.filter({ hasText: wideResult }).waitFor()
    const start = live ? [problem, wideResult] : [wideResult, problem]
    assert.deepEqual(await results.allTextContents(), start)
    assert.equal(await files.getAttribute("data-phx-active-refs"), "")
    assert.equal(await files.getAttribute("data-phx-preflighted-refs"), "")
    assert.equal(await page.locator("#import img").count(), 0)
    for (const name of ["next.png", "last & new.png"]) {
      await files.setInputFiles({ ...pngFile(), name })
      if (!live) await check.click()
      await results.filter({ hasText: name + " · 1 × 1 px" }).waitFor()
    }
    const latest = [start[1], "next.png · 1 × 1 px", "last & new.png · 1 × 1 px"]
    assert.deepEqual(await results.allTextContents(), latest)
    assert.equal(posts.length, live ? 0 : 3)
    if (live && mode === "socket") {
      assert.equal(binary.length, 4)
      assert.equal(sent.filter(frame => frame[3] === "allow_upload").length, 3)
      assert.ok(!sent.some(frame => frame[4]?.event === "import"))
    }
    await page.reload()
    if (live) await page.locator("[data-phx-main].phx-connected #photos").waitFor()
    assert.deepEqual(await results.allTextContents(), latest)
    assert.deepEqual(await rows(page), first)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })
}

test("a late upload chunk after cancellation cannot interrupt the other active image", async t => {
  const { page, origin, sent, binary } = await open(t, "socket")
  const connectedSocket = page.waitForEvent("websocket")
  await connected(page, origin + "/photos/quick")
  const socket = await connectedSocket
  const files = page.getByLabel("Check image dimensions")
  const wide = pngFile(true)
  const partial = {
    name: "partial.png", mimeType: "image/png",
    buffer: Buffer.concat([pngFile().buffer, Buffer.alloc(2048)]),
  }
  // Pause two real FileReader calls. The small image waits at byte
  // zero while the first image's second chunk is already being read.
  await page.evaluate(size => {
    const read = FileReader.prototype.readAsArrayBuffer
    let chunks = 0
    window.sendImage = {}
    FileReader.prototype.readAsArrayBuffer = function (blob) {
      const key = blob.size === size ? "wide" : blob.size === 1024 && ++chunks === 2 ? "partial" : null
      if (!key) return read.call(this, blob)
      window.sendImage[key] = () => read.call(this, blob)
      if (window.sendImage.wide && window.sendImage.partial) FileReader.prototype.readAsArrayBuffer = read
    }
  }, wide.buffer.length)
  await files.setInputFiles([partial, wide])
  await page.waitForFunction(() => window.sendImage.wide && !!window.sendImage.partial)
  await page.getByText("partial.png · 1024 of " + partial.buffer.length + " bytes", { exact: true }).waitFor()
  const [discarded, retained] = (await files.getAttribute("data-phx-active-refs")).split(",")
  assert.ok(discarded && retained)
  assert.equal(binary.length, 1)
  await button(page, "Cancel partial.png").click()
  await page.locator('#photos[data-phx-active-refs="' + retained + '"]').waitFor()
  // The uploader still has a pending read after LiveSocket removes
  // the row. The server rejects its chunk, then acknowledges the
  // stock client's error report for the inactive reference.
  const ack = socket.waitForEvent("framereceived", { timeout: 20000, predicate: frame => {
    const [, ref, , type] = JSON.parse(String(frame.payload))
    return type === "phx_reply" && sent.some(request =>
      request[1] === ref && request[3] === "progress" &&
      request[4].entry_ref === discarded && typeof request[4].progress?.error === "string"
    )
  } })
  await page.evaluate(() => window.sendImage.partial())
  const response = JSON.parse(String((await ack).payload))[4]
  assert.equal(response.status, "ok")
  assert.deepEqual(response.response, {})
  assert.equal(binary.length, 2)
  assert.equal(await files.getAttribute("data-phx-active-refs"), retained)
  assert.equal(await page.locator("#import-note").innerText(), "")
  assert.equal(await page.locator("#photo-checks li").count(), 0)
  await page.evaluate(() => window.sendImage.wide())
  const label = "pair & gull.png · 2 × 1 px"
  await page.locator("#photo-checks li").filter({ hasText: label }).waitFor()
  assert.deepEqual(await page.locator("#photo-checks li").allTextContents(), [label])
  assert.equal(await files.getAttribute("data-phx-active-refs"), "")
  assert.equal(binary.length, 3)
  assert.deepEqual(await rows(page), first)
})

test("the native multipart form validates the entire file before adding a sighting", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin)
  const picker = page.locator("#sightings")
  await picker.setInputFiles(listFile("Valid first row\nBad\u0000second row"))
  const invalid = page.waitForResponse(response => response.url().endsWith("/import"))
  await button(page, "Import").click()
  assert.equal((await invalid).status(), 422)
  assert.deepEqual(await rows(page), first)
  await picker.setInputFiles(listFile("Puffin\r\nOsprey\nBlack & white <tern>"))
  await button(page, "Import").click()
  assert.deepEqual(await rows(page), ["Puffin", "Osprey", "Black & white <tern>", ...first])
  assert.equal(await page.locator("#import-note").textContent(), "Imported 3 sightings")
})

test("a stock drop area forwards a file to its picker and respects disabled inputs", async t => {
  const { page, origin, sent, binary } = await open(t, "socket")
  await connected(page, origin)
  const note = page.locator("#sightings-drop .drop-note")
  const highlight = page.locator("#sightings-drop.phx-drop-target-active")
  const input = page.locator("#sightings")
  await note.waitFor()
  assert.equal(await page.locator("#sightings-drop").getAttribute("phx-drop-target"), "sightings")
  const dataTransfer = await page.evaluateHandle(() => {
    const files = new DataTransfer()
    files.items.add(new File(["Plover"], "birds.txt", { type: "text/plain", lastModified: 1741234567000 }))
    return files
  })

  await input.evaluate(el => { el.disabled = true })
  await note.dispatchEvent("dragenter", { dataTransfer })
  await highlight.waitFor()
  await note.dispatchEvent("drop", { dataTransfer })
  await highlight.waitFor({ state: "detached" })
  assert.equal(sent.filter(frame => frame[4]?.event === "select").length, 0)
  await input.evaluate(el => { el.disabled = false })

  await note.dispatchEvent("dragenter", { dataTransfer })
  await highlight.waitFor()
  await note.dispatchEvent("drop", { dataTransfer })
  await dataTransfer.dispose()
  await page.getByText("birds.txt · 0 of 6 bytes").waitFor()
  await highlight.waitFor({ state: "detached" })
  const changes = sent.filter(frame => frame[4]?.event === "select")
  assert.equal(changes.length, 1)
  const selection = changes[0][4]
  assert.equal(selection.meta._target, "sightings")
  assert.equal(selection.uploads.sightings[0].last_modified, 1741234567000)
  assert.equal(binary.length, 0)
  await button(page, "Import").click()
  await page.getByText("Imported 1 sighting", { exact: true }).first().waitFor()
  assert.deepEqual(await rows(page), ["Plover", ...first])
  assert.equal(binary.length, 1)
  assert.equal(sent.find(frame => frame[3] === "allow_upload")[4].cid, selection.cid)
})

test("a stock file admission policy preserves the last available place for an earlier selection", async t => {
  const { page, origin, sent, binary } = await open(t, "socket")
  await connected(page, origin)
  const picker = page.locator("#sightings")
  const names = Array.from({ length: 36 }, (_, i) => "Gull " + i)
  await picker.setInputFiles(listFile(names.join("\n")))
  await button(page, "Cancel upload").waitFor()
  await button(page, "Import").click()
  await page.getByText("Imported 36 sightings", { exact: true }).first().waitFor()
  assert.deepEqual(await rows(page), [...names, ...first])

  const before = binary.length
  await picker.setInputFiles(listFile("Tern", "first.txt"))
  await page.getByText("first.txt · 0 of 4 bytes").waitFor()
  const active = await picker.getAttribute("data-phx-active-refs")
  assert.ok(active)
  await picker.setInputFiles(listFile("Harrier", "second.txt"))
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.match(await page.locator("#import-note").innerText(), /Too many sightings/)
  assert.equal(await page.locator(".transfer").count(), 1)
  assert.equal(await picker.getAttribute("data-phx-active-refs"), active)
  const entries = sent.findLast(frame => frame[4]?.event === "select")[4].uploads.sightings
  assert.deepEqual(entries.map(file => file.name), ["first.txt", "second.txt"])
  assert.ok(entries.every(file => Number.isSafeInteger(file.last_modified) && file.relative_path === ""))
  assert.equal(sent.filter(frame => frame[3] === "allow_upload").length, 1)
  assert.equal(binary.length, before)

  await button(page, "Import").click()
  await page.getByText("Imported 1 sighting", { exact: true }).first().waitFor()
  const final = sent.findLast(frame => frame[3] === "allow_upload")[4].entries
  assert.deepEqual(final.map(file => file.ref), [active])
  assert.equal(binary.length, before + 1)
  assert.deepEqual(await rows(page), ["Tern", ...names, ...first])
})

test("an upload with a stale form target cannot start sending chunks", async t => {
  const { page, origin, sent, binary } = await open(t, "socket")
  await connected(page, origin)
  await page.locator("#sightings").setInputFiles(listFile("Heron"))
  await page.locator(".transfer").waitFor()
  const cid = await page.locator("#import").evaluate(form => {
    const target = form.getAttribute("phx-target")
    form.setAttribute("phx-submit", JSON.stringify([
      ["push", { event: "import", target }],
    ]))
    form.removeAttribute("phx-target")
    return Number(form.closest("[data-phx-component]").getAttribute("data-phx-component"))
  })
  await button(page, "Import").click()
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.equal(sent.find(f => f[4]?.event === "select")[4].cid, cid)
  assert.equal("cid" in sent.find(f => f[3] === "allow_upload")[4], false)
  assert.equal(binary.length, 0)
  assert.deepEqual(await rows(page), first)
})

test("an upload with a stale form target cannot commit a completed external PUT", async t => {
  const { page, origin, sent } = await open(t, "external")
  await connected(page, origin)
  const form = page.locator("#import")
  const cid = await form.evaluate(node =>
    Number(node.closest("[data-phx-component]").getAttribute("data-phx-component")),
  )
  await page.route("**/upload", async route => {
    // The grant has arrived. Remove the form's target before the
    // application finishes staging the file and LiveSocket reports it.
    await form.evaluate(node => node.removeAttribute("phx-target"))
    await route.continue()
  }, { times: 1 })
  await page.locator("#sightings").setInputFiles(listFile("Heron"))
  await page.getByText("Upload interrupted. Choose the file again.", { exact: true }).waitFor()
  assert.equal(sent.find(f => f[3] === "allow_upload")[4].cid, cid)
  const progress = sent.find(f => f[3] === "progress" && f[4].progress === 100)
  assert.equal("cid" in progress[4], false)
  assert.equal(await page.locator("#sightings").getAttribute("data-phx-active-refs"), "")
  assert.deepEqual(await rows(page), first)
})

test("stock LiveView reserves, cancels, rejects and finally consumes a multipart list over binary channels", async t => {
  const { page, origin, sent, binary } = await open(t, "socket", { viewport: { width: 360, height: 800 } })
  await connected(page, origin)
  const picker = page.locator("#sightings")
  await picker.setInputFiles(listFile("Tern"))
  await button(page, "Cancel upload").click()
  await page.locator(".transfer").waitFor({ state: "detached" })
  assert.equal(await picker.inputValue(), "")
  assert.equal(binary.length, 0)
  await picker.setInputFiles(listFile("x".repeat(8193)))
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.equal(await picker.getAttribute("data-phx-active-refs"), "")
  assert.equal(binary.length, 0)

  const names = Array.from({ length: 26 }, (_, i) => "Bird " + (i + 1) + " " + "a".repeat(80))
  const file = listFile(names.join("\n"), "birds & hawks.txt")
  await picker.setInputFiles(file)
  await page.getByText("birds & hawks.txt · 0 of " + file.buffer.length + " bytes").waitFor()
  await button(page, "Import").click()
  await page.getByText("Imported 26 sightings", { exact: true }).first().waitFor()
  assert.deepEqual(await rows(page), [...names, ...first])
  assert.equal(binary.length, Math.ceil(file.buffer.length / 1024))
  assert.equal(sent.filter(frame => frame[3] === "allow_upload").length, 1)
  assert.equal(sent.filter(frame => frame[2].startsWith("lvu:") && frame[3] === "phx_join").length, 1)
  assert.equal(sent.filter(frame => frame[3] === "progress").at(-1)[4].progress, 100)
  assert.equal(await picker.inputValue(), "")
  assert.equal(await picker.getAttribute("data-phx-done-refs"), "")
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
})

test("stock long polling carries file chunks and rejects invalid UTF-8 without a partial import", async t => {
  const { page, origin } = await open(t, "polling")
  await connected(page, origin)
  const picker = page.locator("#sightings")
  await picker.setInputFiles(listFile([65, 10, 255]))
  await page.locator(".transfer").waitFor()
  await button(page, "Import").click()
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.deepEqual(await rows(page), first)
  await picker.setInputFiles(listFile("Merlin"))
  await page.locator(".transfer").waitFor()
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "Merlin" }).waitFor()
  assert.deepEqual(await rows(page), ["Merlin", ...first])
})

test("automatic selection transfers bytes before submit and cancellation discards the completed file", async t => {
  const { page, origin, sent, binary } = await open(t, "auto")
  await connected(page, origin)
  const picker = page.locator("#sightings")
  assert.match(await page.locator("#file-help").innerText(), /Selection starts the upload/)
  await picker.setInputFiles(listFile("Tern"))
  await page.locator('#sightings:not([data-phx-done-refs=""])').waitFor()
  assert.deepEqual(await rows(page), first)
  assert.equal(binary.length, 1)
  await button(page, "Cancel upload").click()
  await page.locator(".transfer").waitFor({ state: "detached" })
  await picker.setInputFiles(listFile("Crane"))
  await page.locator('#sightings:not([data-phx-done-refs=""])').waitFor()
  assert.equal(binary.length, 2)
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "Crane" }).waitFor()
  assert.deepEqual(await rows(page), ["Crane", ...first])
  assert.equal(sent.filter(frame => frame[3] === "allow_upload").length, 2)
})

test("a script-free survey form updates only its own field conditions", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin + "/survey")
  assert.equal(await page.locator("[data-phx-parent-id], script").count(), 0)
  await button(page, "Cloudy").click()
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Cloudy")
  assert.deepEqual(await rows(page), first)
  await button(page, "Star Brown pelican").click()
  await link(page, "Starred").click()
  assert.deepEqual(await rows(page), first.slice(0, 2))
  assert.equal(await button(page, "Cloudy").getAttribute("aria-pressed"), "true")
})

function checkChildRender(received, marker) {
  const renders = received.filter(frame => frame[4]?.response?.rendered)
  const main = renders.filter(frame => !frame[2].startsWith("lv:weather-"))
  const child = renders.filter(frame => frame[2].startsWith("lv:weather-"))
  assert.ok(main.length && child.length)
  for (const frame of main) {
    const data = JSON.stringify(frame[4].response.rendered)
    assert.ok(data.includes(marker))
    assert.equal(data.includes("Field conditions</legend>"), false)
  }
  assert.ok(child.every(frame => JSON.stringify(frame[4].response.rendered).includes("Field conditions</legend>")))
}

async function navigationObserver(t, page, origin) {
  const path = await link(page, "Open observer in a new tab").getAttribute("href")
  const context = await page.context().browser().newContext({
    javaScriptEnabled: false, storageState: await page.context().storageState(),
    viewport: { width: 360, height: 780 },
  })
  t.after(() => context.close())
  const tab = await context.newPage()
  const url = origin + path
  tab.setDefaultTimeout(20000)
  const refresh = async () => {
    assert.equal((await tab.goto(url)).status(), 200)
    assert.equal(await tab.locator("script").count(), 0)
    const form = tab.locator("#survey-navigation")
    await form.waitFor()
    assert.ok(await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    return {
      _csrf_token: await form.locator('[name="_csrf_token"]').inputValue(),
      revision: await form.locator('[name="revision"]').inputValue(),
      epoch: await form.locator('[name="epoch"]').inputValue(),
    }
  }
  const send = async name => {
    const next = tab.waitForResponse(r => r.request().method() === "POST" && r.url() === url)
    await button(tab, name).click()
    assert.equal((await next).status(), 202)
    await tab.getByText(/Navigation queued/).waitFor()
    assert.equal(await tab.locator('input[name="_csrf_token"]').count(), 0)
  }
  const post = async form => (await context.request.post(url, { form })).status()
  return { refresh, send, post, tab }
}

for (const mode of ["socket", "polling"]) {
  test("observer navigation pushes patch, replace, rejoin and load a document over " + mode, async t => {
    const { page, origin, received, sent } = await open(t, mode)
    await connected(page, origin + "/survey")
    await page.locator("#weather[data-linked]").waitFor()
    const home = page.url()
    const { refresh, send, post } = await navigationObserver(t, page, origin)
    const before = await refresh()
    assert.equal(await post({ ...before, show: "summary", _csrf_token: "other" }), 403)
    assert.equal(await post({ ...before, show: "/log/other" }), 409)
    assert.equal(await post({ ...before, show: "print", sky: "Clear" }), 409)
    const child = await page.locator("#weather").elementHandle()
    const history = await page.evaluate(() => window.history.length)
    let documents = 0
    page.on("request", req => { if (req.isNavigationRequest()) documents++ })
    await page.locator("#species").click()
    const start = received.length
    await send("Show starred sightings")
    await page.waitForURL(home + "/starred")
    await page.waitForFunction(() => document.title === "Starred sightings · Field log")
    assert.deepEqual(await rows(page), ["Black oystercatcher"])
    assert.equal(await page.evaluate(() => window.history.length), history + 1)
    assert.equal(await post({ ...before, show: "summary" }), 409)
    if (mode === "socket") {
      const packets = received.slice(start).filter(f => ["live_patch", "diff"].includes(f[3]))
      assert.deepEqual(packets.map(f => f[3]), ["live_patch", "diff"])
      assert.deepEqual(packets[0][4], { to: new URL(home).pathname + "/starred", kind: "push" })
      assert.equal(sent.filter(f => f[3] === "live_patch").length, 0)
    }
    await page.goBack()
    await page.waitForURL(home)
    await page.waitForFunction(() => document.querySelectorAll("article").length === 3)
    await page.goForward()
    await page.waitForURL(home + "/starred")
    await page.waitForFunction(() => document.querySelectorAll("article").length === 1)
    await refresh()
    await send("Replace with all sightings")
    await page.waitForURL(home)
    await page.waitForFunction(() => document.title === "All sightings · Field log")
    assert.deepEqual(await rows(page), first)
    assert.equal(await page.evaluate(() => window.history.length), history + 1)
    assert.equal(await child.evaluate(node => node === document.getElementById("weather")), true)
    await refresh()
    await send("Open summary")
    await page.waitForURL(home + "/summary")
    await page.locator("[data-phx-main].phx-connected #summary").waitFor()
    assert.equal(await page.locator("#summary-all").innerText(), "3")
    await page.goBack()
    await page.waitForURL(home)
    await page.locator("#status[data-count]").waitFor()
    await page.locator("#weather[data-linked]").waitFor()
    assert.equal(documents, 0)
    await refresh()
    await send("Open print view")
    await page.waitForURL(home + "/print")
    await page.locator("#print-log").waitFor()
    assert.equal(documents, 1)
    if (mode === "socket") {
      const commands = received.filter(f => ["live_patch", "live_redirect", "redirect"].includes(f[3]))
      assert.deepEqual(commands.map(f => f[3]), ["live_patch", "live_patch", "live_redirect", "redirect"])
      assert.equal(commands[1][4].kind, "replace")
      assert.equal(commands[2][4].kind, "push")
    }
  })
}

test("join events initialize parent and child without extra requests and rejoin with a fresh count", async t => {
  const { page, origin, sent, received } = await open(t, "socket")
  await captureDisconnect(page)
  await page.addInitScript(() => {
    window.mounts = { counts: [], linked: [] }
    window.addEventListener("phx:field:count", ({ detail }) => window.mounts.counts.push(detail))
    window.addEventListener("phx:field:station", ({ detail }) => window.mounts.linked.push(detail))
  })
  await connected(page, origin + "/survey/guide")
  await page.locator("#weather[data-linked]").waitFor()
  const id = await page.locator("#weather").evaluate(form => form.closest("[data-phx-session]").id)
  const check = async counts => {
    const child = received.filter(f => f[2] === "lv:" + id && f[4]?.response?.rendered)
    assert.equal(child.length, counts.length)
    assert.deepEqual(child.at(-1)[4].response.rendered.e, [["field:station", id]])
    assert.deepEqual(await page.evaluate(() => window.mounts), { counts, linked: counts.map(() => id) })
    assert.ok(!sent.some(f => f[4]?.type === "hook"))
  }
  await check([3])
  assert.deepEqual(sent.filter(f => f[2].startsWith("lv:")).map(f => f[3]), ["phx_join", "phx_join"])
  await button(page, "Remove Black oystercatcher").click()
  await page.locator("#activity-bird-2").waitFor({ state: "detached" })
  await interrupt(page, received, 2)
  await page.locator('#status[data-count="2"]').waitFor()
  await page.locator("#weather[data-linked]").waitFor()
  await check([3, 2])
  assert.equal(await page.locator("#status").innerText(), "2 sightings")
})

test("an observer cannot reuse a navigation push form after a survey reconnects", async t => {
  const { page, origin } = await open(t, "socket")
  await connected(page, origin + "/survey")
  await page.locator("#weather[data-linked]").waitFor()
  const { refresh, send, post } = await navigationObserver(t, page, origin)
  const before = await refresh()
  await page.reload()
  await page.locator("#status[data-count]").waitFor()
  await page.locator("#weather[data-linked]").waitFor()
  const after = await refresh()
  assert.equal(after.revision, before.revision)
  assert.notEqual(after.epoch, before.epoch)
  assert.equal(await post({ ...before, show: "summary" }), 409)
  await send("Show starred sightings")
  await page.waitForURL("**/starred")
  await page.waitForFunction(() => document.querySelectorAll("article").length === 1)
})

test("an interrupted server navigation push recovers the committed URL on rejoin", async t => {
  const { page, origin, sent, received } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        let closing = false
        this.addEventListener("message", event => {
          if (closing) return event.stopImmediatePropagation()
          if (window.dropHistory && JSON.parse(event.data)[3] === "live_patch") {
            window.dropHistory = false
            closing = true
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await connected(page, origin + "/survey")
  await page.locator("#weather[data-linked]").waitFor()
  const home = page.url()
  const { refresh, send, post } = await navigationObserver(t, page, origin)
  const original = await refresh()
  await page.evaluate(() => { window.dropHistory = true })
  await send("Show starred sightings")
  await page.waitForURL(home + "/starred")
  await page.locator("#weather[data-linked]").waitFor()
  await page.waitForFunction(() => document.title === "Starred sightings · Field log")
  assert.deepEqual(await rows(page), ["Black oystercatcher"])
  assert.equal(received.filter(f => f[3] === "live_patch").length, 1)
  assert.ok(sent.some(f => f[3] === "phx_join" && f[4].url === home && f[4].params._mounts > 0))
  assert.equal(await post({ ...original, show: "print" }), 409)
  const next = await refresh()
  assert.notEqual(next.epoch, original.epoch)
  await send("Replace with all sightings")
  await page.waitForURL(home)
  await page.waitForFunction(() => document.querySelectorAll("article").length === 3)
})

const guideNames = page => page.locator("#guide-list > li strong").allTextContents()

async function waitForGuide(page, names) {
  await page.waitForFunction(expected => {
    const form = document.getElementById("guide-form")
    const rows = Array.from(document.querySelectorAll("#guide-list > li strong"), row => row.textContent)
    return form?.getAttribute("aria-busy") === "false" &&
      rows.length === expected.length && rows.every((name, i) => name === expected[i])
  }, names)
}

for (const mode of ["native", "socket"]) {
  test("a script-free survey search renders the bounded child list over " + mode, async t => {
    const { page, origin } = await open(t, mode, { javaScriptEnabled: false, viewport: { width: 360, height: 760 } })
    await page.goto(origin)
    await link(page, "Search saved sightings in a survey").click()
    const log = page.url()
    assert.equal(await page.locator("#guide-list").count(), 1)
    assert.equal(await page.locator("#guide-list > li").count(), 0)
    await page.locator("#guide-query").fill("PeLi")
    await button(page, "Search log").click()
    assert.equal(page.url(), log)
    assert.deepEqual(await guideNames(page), ["Brown pelican"])
    await page.locator("#guide-query").fill("")
    await page.locator("#guide-order").selectOption("reverse")
    await button(page, "Search log").click()
    assert.deepEqual(await guideNames(page), first.toReversed())
    assert.equal(await page.locator("#guide-order").inputValue(), "reverse")
    const response = await page.request.post(log + "/weather", {
      form: { _csrf_token: "other", find: "pelican", order: "log" },
    })
    assert.equal(response.status(), 403)
    await button(page, "Cloudy").click()
    assert.deepEqual(await guideNames(page), first.toReversed())
    await page.locator("#guide-query").fill('"><em>absent</em>')
    await button(page, "Search log").click()
    assert.equal(await page.locator("#guide-query").inputValue(), '"><em>absent</em>')
    assert.equal(await page.locator("#guide em").count(), 0)
    assert.equal(await page.locator("#guide-status").innerText(), "No saved sightings matched.")
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })
}

for (const mode of ["socket", "polling"]) {
  test("a survey search updates only its child stream and restores rows after reload over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 360, height: 760 } })
    await connected(page, origin + "/survey/guide")
    await page.locator("#weather[data-linked]").waitFor()
    const home = page.url()
    const query = page.locator("#guide-query")
    const weather = await page.locator("#weather").elementHandle()
    const item = await page.locator("#name-bird-1").elementHandle()
    await page.locator("#species").fill("Kingfisher")
    await page.getByText("Ready to record Kingfisher").waitFor()
    const offset = received.length
    await query.fill("e")
    await waitForGuide(page, first)
    assert.equal(await page.locator("#guide-status").innerText(), "3 saved sightings.")
    assert.equal(await page.evaluate(() => document.activeElement.id), "guide-query")
    const retained = await page.locator("#guide-list-bird-2").elementHandle()
    await page.locator("#guide-order").selectOption("reverse")
    await waitForGuide(page, first.toReversed())
    await query.fill("oyst")
    await waitForGuide(page, ["Black oystercatcher"])
    assert.equal(await retained.evaluate(node => node === document.getElementById("guide-list-bird-2")), true)
    if (mode === "socket") {
      const after = received.slice(offset)
      const privateDiffs = after.filter(frame => frame[3] === "diff")
      assert.ok(privateDiffs.length >= 3 && privateDiffs.every(frame => frame[2].startsWith("lv:weather-")))
      const firstEdit = privateDiffs[0][4]
      assert.ok(JSON.stringify(firstEdit).includes("guide-list-bird-1"))
      assert.equal(JSON.stringify(privateDiffs.at(-1)[4]).includes("Black oystercatcher"), false)
      assert.ok(after.some(frame => JSON.stringify(frame[4]?.response?.diff ?? {}).includes("Searching")))
      assert.ok(sent.filter(frame => frame[4].event === "guide-search").every(frame => frame[2].startsWith("lv:weather-")))
    }
    await query.fill("e")
    await waitForGuide(page, first.toReversed())
    await button(page, "Star Brown pelican").click()
    await button(page, "Unstar Brown pelican").waitFor()
    await button(page, "Search log").click()
    await page.locator("#guide-list-bird-1 span").waitFor()
    assert.equal(await item.evaluate(node => node === document.getElementById("name-bird-1")), true)
    assert.equal(await weather.evaluate(node => node === document.getElementById("weather")), true)
    assert.equal(await page.locator("#species").inputValue(), "Kingfisher")
    assert.equal(page.url(), home)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.reload()
    await page.locator("#weather[data-linked]").waitFor()
    await waitForGuide(page, first.toReversed())
    assert.equal(await query.inputValue(), "e")
    assert.equal(await page.locator("#guide-order").inputValue(), "reverse")
    assert.equal(await page.locator("#guide-list-bird-1 span").innerText(), "Starred")
    await query.fill("No such bird")
    await waitForGuide(page, [])
    assert.equal(await page.locator("#guide-status").innerText(), "No saved sightings matched.")
  })
}

test("a survey search rebuilds the full eight-row window when the page reverses", async t => {
  const { page, origin, received } = await open(t, "socket")
  await connected(page, origin + "/survey/guide")
  await page.locator("#weather[data-linked]").waitFor()
  const imported = Array.from({ length: 12 }, (_, i) => "Tern " + String(i + 1).padStart(2, "0"))
  await page.locator("#sightings").setInputFiles(listFile(imported.join("\n")))
  await button(page, "Import").click()
  await page.locator("#import-note", { hasText: "Imported 12 sightings" }).waitFor()
  await page.locator("#guide-query").fill("tern")
  await waitForGuide(page, imported.slice(0, 8))
  assert.equal(await page.locator("#guide-status").innerText(), "Showing 8 of 12 matches.")
  const before = received.length
  await page.locator("#guide-order").selectOption("reverse")
  await waitForGuide(page, imported.toReversed().slice(0, 8))
  assert.equal(await page.locator("#guide-list > li").count(), 8)
  const reset = received.slice(before).find(packet => packet[3] === "diff")
  const edits = Object.values(reset[4].c).map(item => item[0]?.[0]).find(item => item?.stream?.[0] === "guide-list")
  assert.equal(edits.stream[1].length, 8)
  assert.equal(edits.stream[3], true)
})

test("an interrupted survey search rejoins with the committed rows and sends no duplicate query", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const packet = JSON.parse(event.data)
          if (window.dropSearch && packet[2].startsWith("lv:weather-") &&
              packet[3] === "diff" && event.data.includes("guide-list-bird-3")) {
            window.dropSearch = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await connected(page, origin + "/survey/guide")
  await page.locator("#weather[data-linked]").waitFor()
  await page.evaluate(() => { window.dropSearch = true })
  const reconnect = page.waitForEvent("websocket")
  await page.locator("#guide-query").fill("egret")
  await reconnect
  await page.locator("#weather[data-linked]").waitFor()
  await waitForGuide(page, ["Snowy egret"])
  assert.equal(await page.locator("#guide-query").inputValue(), "egret")
  assert.equal(sent.filter(frame => frame[4].event === "guide-search").length, 1)
  assert.ok(sent.filter(frame => frame[3] === "phx_join" && frame[2].startsWith("lv:weather-")).length >= 2)
})

test("an elected sticky survey supplies current native forms when JavaScript is disabled", async t => {
  const { page, origin, sent } = await open(t, "socket", { javaScriptEnabled: false })
  await page.goto(origin + "/survey/sticky")
  await button(page, "Cloudy").click()
  await link(page, "Summary").click()
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Cloudy")
  await button(page, "Rain").click()
  await page.locator("#report-title").waitFor()
  await page.reload()
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Rain")
  assert.equal(sent.length, 0)
})

test("a nested stock LiveView has an independent channel, revision and form", async t => {
  const { page, origin, sent, received } = await open(t, "socket", { viewport: { width: 365, height: 820 } })
  await connected(page, origin + "/survey")
  const parent = await page.locator("[data-phx-main]").getAttribute("id")
  const child = page.locator("[data-phx-parent-id]")
  assert.equal(await child.getAttribute("data-phx-parent-id"), parent)
  const id = await child.getAttribute("id")
  const channel = "lv:" + id
  assert.equal(sent.filter(frame => frame[2] === channel && frame[3] === "phx_join").length, 1)
  const join = sent.find(frame => frame[2] === channel && frame[3] === "phx_join")[4]
  assert.equal(join.url, undefined)
  assert.equal(join.sticky, false)
  assert.equal(join.session, await child.getAttribute("data-phx-session"))
  checkChildRender(received, "data-phx-parent-id")
  const parentRow = await page.locator("#name-bird-1").elementHandle()
  await button(page, "Rain").click()
  await page.locator('#weather [aria-pressed="true"][value="Rain"]').waitFor()
  const event = sent.find(frame => frame[4].event === "weather")
  assert.equal(event[2], channel)
  const reply = received.find(frame => frame[2] === channel && frame[1] === event[1])[4].response
  assert.deepEqual(Object.keys(reply.diff.c), ["1"])
  assert.equal(await parentRow.evaluate(node => node === document.getElementById("name-bird-1")), true)
  const childForm = await page.locator("#weather").elementHandle()
  await button(page, "Star Brown pelican").click()
  await button(page, "Unstar Brown pelican").waitFor()
  await link(page, "Starred").click()
  await page.waitForFunction(() => document.querySelectorAll("article").length === 2)
  assert.equal(await childForm.evaluate(node => node === document.getElementById("weather")), true)
  assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "1")
  assert.equal(sent.filter(frame => frame[3] === "phx_join").length, 2)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.reload()
  await page.locator("#status[data-count]").waitFor()
  assert.deepEqual(await rows(page), first.slice(0, 2))
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Rain")
})

test("a lost child acknowledgement rejoins both roots without replaying its write", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const [, , topic, , packet] = JSON.parse(event.data)
          if (window.dropChild && topic.startsWith("lv:weather-") && packet?.response?.diff?.c) {
            window.dropChild = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await connected(page, origin + "/survey")
  await button(page, "Star Snowy egret").click()
  await button(page, "Unstar Snowy egret").waitFor()
  await page.evaluate(() => { window.dropChild = true })
  await button(page, "Clear").click()
  await page.locator('#weather [aria-pressed="true"][value="Clear"]').waitFor()
  assert.ok(sent.filter(frame => frame[3] === "phx_join" && frame[2].startsWith("lv:weather-")).length >= 2)
  assert.equal(sent.filter(frame => frame[4].event === "weather").length, 1)
  assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "1")
  await button(page, "Unstar Snowy egret").waitFor()
  await button(page, "Cloudy").click()
  await page.locator('#weather [aria-pressed="true"][value="Cloudy"]').waitFor()
  assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "2")
})

for (const mode of ["socket", "polling"]) {
  test("a script-free observer can replace, cancel and deliver a delayed child update over " + mode, async t => {
    const { page, origin, received, sent } = await open(t, mode)
    await connected(page, origin + "/survey")
    await page.locator("#weather[data-linked]").waitFor()
    const { tab, refresh, post } = await navigationObserver(t, page, origin)
    await refresh()
    const token = await tab.locator('#weather input[name="_csrf_token"]').inputValue()
    const schedule = async (condition, seconds) => {
      await tab.getByLabel("Delivery").selectOption(String(seconds))
      const response = tab.waitForResponse(r => r.request().method() === "POST")
      await button(tab, condition).click()
      assert.equal((await response).status(), 202)
      await tab.getByText("Report scheduled in " + seconds + " seconds.", { exact: false }).waitFor()
      assert.equal(await tab.locator('input[name="_csrf_token"]').count(), 0)
    }
    assert.equal(await post({ _csrf_token: token, revision: "0", delay: "9", sky: "Rain" }), 409)
    await schedule("Clear", 60)
    await refresh()
    const prior = await button(tab, "Cancel report").getAttribute("value")
    await schedule("Cloudy", 60)
    await refresh()
    await tab.getByText(/Scheduled Cloudy/).waitFor()
    const active = await button(tab, "Cancel report").getAttribute("value")
    assert.ok(prior && active && active !== prior)
    assert.equal(await post({ _csrf_token: "wrong", cancel: active }), 403)
    assert.equal(await post({ _csrf_token: token, cancel: prior }), 409)
    await button(tab, "Cancel report").click()
    await tab.getByText("Scheduled report cancelled.").waitFor()
    assert.equal(await post({ _csrf_token: token, cancel: active }), 409)
    await refresh()
    assert.equal(await button(tab, "Cancel report").count(), 0)
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "0")
    const original = await page.locator("#name-bird-1").elementHandle()
    const started = performance.now()
    await schedule("Rain", 5)
    await page.locator('#weather [aria-pressed="true"][value="Rain"]').waitFor()
    assert.ok(performance.now() - started >= 4900, "a delayed report must not take the immediate path")
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "1")
    assert.equal(await original.evaluate(node => node === document.getElementById("name-bird-1")), true)
    if (mode === "socket") {
      assert.equal(sent.filter(frame => frame[4].event === "weather").length, 0)
      const pushes = received.filter(frame => frame[3] === "diff" && frame[2].startsWith("lv:weather-"))
      assert.equal(pushes.length, 1)
      assert.deepEqual(Object.keys(pushes[0][4].c), ["1"])
    }
    await refresh()
    assert.equal(await button(tab, "Cancel report").count(), 0)
    assert.equal(await tab.locator("#weather [role=status]").innerText(), "Recorded Rain")

    // A newer manual report or immediate server diff supersedes the
    // pending timer. Its original cancellation form cannot affect either.
    for (const source of ["manual", "observer"]) {
      await schedule("Clear", 60)
      await refresh()
      const stale = await button(tab, "Cancel report").getAttribute("value")
      const next = source === "manual" ? "Cloudy" : "Rain"
      if (source === "manual") await button(page, next).click()
      else assert.equal(await post({ _csrf_token: token, revision: "2", sky: next }), 202)
      await page.locator('#weather [aria-pressed="true"][value="' + next + '"]').waitFor()
      assert.equal(await post({ _csrf_token: token, cancel: stale }), 409)
      await refresh()
      assert.equal(await button(tab, "Cancel report").count(), 0)
      assert.equal(await tab.locator("#weather [role=status]").innerText(), "Recorded " + next)
    }
  })
}

for (const mode of ["socket", "polling"]) {
  test("a script-free observer sends a server diff to one connected child over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode)
    await connected(page, origin + "/survey")
    await page.locator("#weather[data-linked]").waitFor()
    const location = await link(page, "Open observer in a new tab").getAttribute("href")
    const url = origin + location
    const browser = page.context().browser()
    const other = await browser.newContext({ javaScriptEnabled: false })
    try {
      assert.equal((await other.request.get(url)).status(), 410)
    } finally { await other.close() }
    const observer = await browser.newContext({
      javaScriptEnabled: false, storageState: await page.context().storageState(),
    })
    t.after(() => observer.close())
    const report = await observer.newPage()
    report.setDefaultTimeout(20000)
    assert.equal((await report.goto(url)).status(), 200)
    assert.equal(await report.locator("script").count(), 0)
    assert.equal(await report.title(), "Observer · Field log")
    assert.equal(await report.locator("main[data-report=form] h1").innerText(), "Observer")
    assert.equal(await report.locator("link[rel=stylesheet]").getAttribute("href"), "/log.css")
    const token = await report.locator('#weather input[name="_csrf_token"]').inputValue()
    const badToken = await observer.request.post(url, {
      form: { _csrf_token: "wrong", revision: "0", sky: "Rain" },
    })
    assert.equal(badToken.status(), 403)
    const original = await page.locator("#name-bird-1").elementHandle()
    const response = report.waitForResponse(r => r.request().method() === "POST" && r.url() === url)
    await button(report, "Rain").click()
    assert.equal((await response).status(), 202)
    await report.getByText(/Report queued/).waitFor()
    assert.equal(await report.locator("main[data-report=queued]").count(), 1)
    assert.equal(await report.locator('input[name="_csrf_token"]').count(), 0)
    await page.locator('#weather [aria-pressed="true"][value="Rain"]').waitFor()
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "1")
    assert.equal(await original.evaluate(node => node === document.getElementById("name-bird-1")), true)
    if (mode === "socket") {
      assert.equal(sent.filter(frame => frame[4].event === "weather").length, 0)
      const push = received.find(frame => frame[3] === "diff" && frame[2].startsWith("lv:weather-"))
      assert.deepEqual(Object.keys(push[4].c), ["1"])
    }
    const stale = await observer.request.post(url, {
      form: { _csrf_token: token, revision: "0", sky: "Cloudy" },
    })
    assert.equal(stale.status(), 409)
    await link(report, "Refresh conditions").click()
    assert.equal(await report.locator('#weather input[name="revision"]').inputValue(), "1")
    await button(report, "Clear").click()
    await page.locator('#weather [aria-pressed="true"][value="Clear"]').waitFor()
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "2")
    await page.reload()
    await page.locator("#weather[data-linked]").waitFor()
    assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Clear")
    // A new join has a new publisher address. The observer must send
    // to the new child, even if the prior long poll has not expired.
    await link(report, "Refresh conditions").click()
    assert.equal(await report.locator('#weather input[name="revision"]').inputValue(), "2")
    await button(report, "Cloudy").click()
    await page.locator('#weather [aria-pressed="true"][value="Cloudy"]').waitFor()
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "3")
  })
}

for (const mode of ["socket", "polling"]) {
  test("a competing weather update releases a stale submit and preserves the newer report over " + mode, async t => {
    const { page, origin, sent } = await open(t, mode)
    // Hold the actual serialized form. An unrelated, script-free observer
    // publishes after LiveSocket has locked the form and before the server
    // sees its old revision. Deliver both responses through the real client.
    await page.addInitScript(() => {
      const race = window.weatherRace = {}
      const received = body => {
        if (typeof body !== "string" || !body.includes("lv:weather-")) return
        const wire = JSON.parse(body)
        for (const raw of wire.messages ?? [wire]) {
          const frame = typeof raw === "string" ? JSON.parse(raw) : raw
          const [, tag, topic, event, payload] = frame
          if (!topic.startsWith("lv:weather-")) continue
          if (event === "diff" && JSON.stringify(payload).includes("Recorded Rain")) race.delivered = true
          if (event === "phx_reply" && tag === race.tag) race.status = payload.status
        }
      }
      const seen = new WeakSet()
      for (const transport of [WebSocket, XMLHttpRequest]) {
        const send = transport.prototype.send
        transport.prototype.send = function (body) {
          if (transport === WebSocket && !seen.has(this)) {
            this.addEventListener("message", event => received(event.data))
            seen.add(this)
          } else if (transport === XMLHttpRequest) {
            this.addEventListener("load", () => received(this.response))
          }
          if (race.tag === undefined && typeof body === "string" && body.includes('"event":"weather"')) {
            const form = body.split("\n").map(line => JSON.parse(line)).find(f => f[4]?.event === "weather")
            race.tag = form[1]
            race.release = () => send.call(this, body)
            return
          }
          return send.call(this, body)
        }
      }
    })
    await connected(page, origin + "/survey")
    await page.locator("#weather[data-linked]").waitFor()
    const { tab, refresh } = await navigationObserver(t, page, origin)
    await refresh()
    await page.locator("#species").fill("Tern")
    await page.getByText("Ready to record Tern", { exact: true }).waitFor()
    await button(page, "Clear").click()
    await page.waitForFunction(() => !!window.weatherRace.release)
    assert.ok(await button(page, "Clear").isDisabled())
    const response = tab.waitForResponse(r => r.request().method() === "POST")
    await button(tab, "Rain").click()
    assert.equal((await response).status(), 202)
    await page.waitForFunction(() => window.weatherRace.delivered)
    await page.evaluate(() => window.weatherRace.release())
    await page.waitForFunction(() => window.weatherRace.status !== undefined)
    assert.equal(await page.evaluate(() => window.weatherRace.status), "ok")
    await page.locator('#weather [aria-pressed="true"][value="Rain"]:enabled').waitFor()
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "1")
    await page.locator("#weather [role=status]").filter({ hasText: "Check the latest conditions" }).waitFor()
    assert.equal(await page.locator("#species").inputValue(), "Tern")
    await button(page, "Cloudy").click()
    await page.locator('#weather [aria-pressed="true"][value="Cloudy"]:enabled').waitFor()
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "2")
    assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Cloudy")
    assert.equal(await page.locator("#species").inputValue(), "Tern")
    if (mode === "socket") assert.equal(sent.filter(f => f[3] === "phx_join").length, 2)
  })
}

for (const mode of ["socket", "polling"]) {
  test("previewing the other filter leaves the connected page and component IDs intact over " + mode, async t => {
    const { page, origin, sent } = await open(t, mode)
    await connected(page, origin)
    const home = page.url()
    const starred = new URL(await link(page, "Starred").getAttribute("href"), home).href
    const firstHeading = await page.locator("#name-bird-2").elementHandle()
    const preview = await page.request.get(starred)
    assert.equal(preview.status(), 200)
    const selected = await preview.text()
    assert.ok(selected.includes("Black oystercatcher") && !selected.includes("Brown pelican"))
    assert.equal(page.url(), home)
    assert.deepEqual(await rows(page), first)
    await link(page, "Starred").click()
    await page.waitForURL(starred)
    assert.deepEqual(await rows(page), ["Black oystercatcher"])
    const full = await page.request.get(home)
    assert.ok((await full.text()).includes("Brown pelican"))
    await link(page, "All sightings").click()
    await page.waitForURL(home)
    assert.deepEqual(await rows(page), first)
    assert.ok(await firstHeading.evaluate(el => el.isConnected))
    if (mode === "socket") assert.equal(sent.filter(f => f[3] === "phx_join").length, 1)
    // A full document load must still commit the requested view, even
    // if the previous long poll has yet to expire.
    await connected(page, starred)
    assert.equal(page.url(), starred)
    assert.deepEqual(await rows(page), ["Black oystercatcher"])
  })
}

test("summary visits render all sightings and return to the native filter without scripts", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin + "/survey")
  await button(page, "Rain").click()
  await link(page, "Starred").click()
  assert.deepEqual(await rows(page), [first[1]])
  const filtered = page.url()
  await link(page, "Summary").click()
  assert.equal(await page.locator("#summary-all").innerText(), "3")
  assert.equal(await page.locator("#summary-stars").innerText(), "1")
  assert.equal(await page.locator("#summary-sky").innerText(), "Rain")
  assert.deepEqual(await page.locator("#queue > li span").allTextContents(), first)
  assert.equal(await button(page, "Restore all").count(), 0)
  assert.equal(await page.locator("script, [data-phx-main], #entry").count(), 0)
  await button(page, "Back to sightings").click()
  assert.equal(new URL(page.url()).pathname, new URL(filtered).pathname)
  assert.deepEqual(await rows(page), [first[1]])
})

for (const mode of ["socket", "polling"]) {
  test("summary navigation replaces the main view and restores child state over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 360, height: 720 } })
    await connected(page, origin + "/survey")
    await page.locator("#weather[data-linked]").waitFor()
    await button(page, "Clear").click()
    await page.locator('#weather [aria-pressed="true"][value="Clear"]').waitFor()
    await button(page, "Star Brown pelican").click()
    await button(page, "Unstar Brown pelican").waitFor()
    await link(page, "Starred").click()
    await page.waitForFunction(() => document.querySelectorAll("article").length === 2)
    const filtered = page.url()
    const selected = await page.locator("[data-phx-main]").elementHandle()
    let documents = 0
    page.on("request", request => { if (request.isNavigationRequest()) documents++ })
    await link(page, "Summary").click()
    const report = page.locator("[data-phx-main].phx-connected #summary")
    await report.waitFor()
    await page.waitForURL("**/summary")
    assert.equal(await selected.evaluate(element => element.isConnected), false)
    assert.equal(await page.locator("#summary-all").innerText(), "3")
    assert.equal(await page.locator("#summary-stars").innerText(), "2")
    assert.equal(await page.locator("#summary-sky").innerText(), "Clear")
    assert.equal(await page.locator("#entry, #weather").count(), 0)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    const summary = page.url()
    if (mode === "socket") {
      const join = sent.find(frame => frame[3] === "phx_join" && frame[4]?.redirect === summary)
      assert.ok(join)
      assert.equal(join[4].url, undefined)
    }
    await page.goBack()
    await page.locator("#weather[data-linked]").waitFor()
    assert.equal(page.url(), filtered)
    await page.waitForFunction(() => document.title === "Starred sightings · Field log")
    assert.deepEqual(await rows(page), first.slice(0, 2))
    await page.goForward()
    await report.waitFor()
    assert.equal(page.url(), summary)
    await page.waitForFunction(() => document.title === "Sighting summary · Field log")
    await button(page, "Back to sightings").click()
    await page.locator("#weather[data-linked]").waitFor()
    assert.equal(page.url(), filtered)
    assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Clear")
    if (mode === "socket") {
      const command = received.find(frame => frame[4]?.response?.live_redirect)
      assert.equal(command[4].response.live_redirect.to, new URL(filtered).pathname)
    }
    assert.equal(documents, 0)
    await link(page, "Summary").click()
    await report.waitFor()
    await page.reload()
    await report.waitFor()
    assert.equal(await page.title(), "Sighting summary · Field log")
    assert.equal(await page.locator("#summary-stars").innerText(), "2")
    await button(page, "Back to sightings").click()
    await page.locator("#weather[data-linked]").waitFor()
    await button(page, "Rain").click()
    await page.locator('#weather [aria-pressed="true"][value="Rain"]').waitFor()
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "2")
  })
}

test("summary navigation followed by a lost history change rejoins at the committed filter", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const reply = JSON.parse(event.data)[4]?.response
          if (window.dropHistory && reply?.live_patch?.kind === "push") {
            window.dropHistory = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await connected(page, origin)
  const all = page.url()
  await link(page, "Starred").click()
  await page.waitForURL(all + "/starred")
  await link(page, "Summary").click()
  await button(page, "Back to sightings").click()
  await page.locator("#status[data-count]").waitFor()
  await page.waitForURL(all + "/starred")
  await page.locator("#species").fill("Wood duck")
  await page.getByText("Ready to record Wood duck").waitFor()
  await page.evaluate(() => { window.dropHistory = true })
  await button(page, "Record").click()
  await page.locator('#status[data-count="4"]').waitFor()
  await page.waitForURL(all)
  assert.deepEqual(await rows(page), ["Wood duck", ...first])
  assert.equal(sent.filter(frame => frame[4].event === "record").length, 1)
  assert.ok(sent.some(frame => frame[3] === "phx_join" && frame[4].redirect && frame[4].params._mounts > 0))
})

test("stock form push commands keep typed metadata separate and override the form target", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin)

  // Supply the optional commands on the same forms used by plain HTTP.
  // LiveSocket must read and execute them without a hand-built wire event.
  await page.locator("#entry").evaluate(form => {
    form.setAttribute("phx-value-area", "Coast & marsh")
    form.setAttribute("phx-value-source", "form")
    form.setAttribute("phx-change", JSON.stringify([
      ["push", { event: "check", value: { source: "command", count: 2 } }],
    ]))
  })
  await page.locator("#species").fill("House sparrow")
  await page.getByText("Ready to record House sparrow").waitFor()
  const change = sent.find(f => f[4]?.event === "check")[4]
  assert.equal(change.type, "form")
  assert.deepEqual(change.meta, {
    _target: "species", source: "command", area: "Coast & marsh", count: 2,
  })
  const edited = new URLSearchParams(change.value)
  assert.equal(edited.get("species"), "House sparrow")
  assert.equal(edited.has("source"), false)

  const form = page.locator("#activity-bird-3")
  const expected = await form.evaluate(current => {
    const target = current.getAttribute("phx-target")
    const other = document.getElementById("activity-bird-2").getAttribute("phx-target")
    current.setAttribute("phx-target", other)
    current.setAttribute("phx-value-key", "metadata")
    current.setAttribute("phx-value-source", "form")
    current.setAttribute("phx-submit", JSON.stringify([
      ["push", { event: "change", target, value: { source: "command", flag: true } }],
    ]))
    return Number(current.closest("[data-phx-component]").getAttribute("data-phx-component"))
  })
  await form.locator('button[value="first"]').click()
  await page.waitForFunction(() => document.querySelector("article h2")?.textContent === "Snowy egret")
  const submit = sent.find(f => f[4]?.event === "change")[4]
  assert.equal(submit.type, "form")
  assert.equal(submit.cid, expected)
  assert.deepEqual(submit.meta, { key: "metadata", source: "command", flag: true })
  const fields = new URLSearchParams(submit.value)
  assert.equal(fields.get("key"), "bird-3")
  assert.equal(fields.get("action"), "first")
  assert.equal(fields.has("source"), false)

  // Without a form target the selector still identifies a view. In
  // LiveView 1.2 the submission is addressed to that view itself.
  await page.locator("#entry").evaluate(current => {
    current.setAttribute("phx-submit", JSON.stringify([
      ["push", { event: "record", target: "#activity-bird-2", value: { draft: 2 } }],
    ]))
  })
  await page.locator("#entry button").click()
  await page.getByRole("heading", { name: "House sparrow" }).waitFor()
  const root = sent.find(f => f[4]?.event === "record")[4]
  assert.equal("cid" in root, false)
  assert.equal(root.meta.draft, 2)
})

test("stock submissions resolve live component IDs independently of element selectors", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin)

  // Obtain each target from the current render, including after the move.
  // Both forms retain their original method, action and successful controls.
  for (const [id, title, command] of [
    ["bird-3", "Snowy egret", true], ["bird-2", "Black oystercatcher", false],
  ]) {
    const form = page.locator("#activity-" + id)
    const target = await form.evaluate((el, command) => {
      const cid = Number(el.closest("[data-phx-component]").getAttribute("data-phx-component"))
      if (command) {
        el.removeAttribute("phx-target")
        el.setAttribute("phx-submit", JSON.stringify([
          ["push", { event: "change", target: cid, value: { source: "command" } }],
        ]))
      } else {
        el.setAttribute("phx-target", String(cid))
      }
      return cid
    }, command)
    assert.ok(Number.isSafeInteger(target) && target > 0)
    const start = sent.length
    await form.locator('button[value="first"]').click()
    await page.waitForFunction(text => document.querySelector("article h2")?.textContent === text, title)
    const requests = sent.slice(start).filter(f => f[4]?.event === "change")
    assert.equal(requests.length, 1)
    const message = requests[0][4]
    assert.equal(message.type, "form")
    assert.equal(message.cid, target)
    if (command) assert.equal(message.meta.source, "command")
    assert.equal(new URLSearchParams(message.value).get("key"), id)
  }
})

test("a radio outside the entry form supplies the change and the editor retains its hidden fields", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin)
  await page.evaluate(() => {
    const species = document.getElementById("species")
    const form = species.form
    species.disabled = true
    const first = document.createElement("input")
    first.type = "radio"
    first.name = "species"
    first.value = "Osprey"
    first.setAttribute("phx-change", "alternate")
    form.append(first)
    const other = document.createElement("input")
    other.type = "radio"
    other.name = "species"
    other.value = "Marsh wren"
    other.id = "external-species"
    other.setAttribute("form", form.id)
    document.getElementById("activity-bird-3").after(other)
  })
  await page.locator("#external-species").check()
  await page.getByText("Ready to record Marsh wren").waitFor()
  const changes = sent.filter(frame => ["check", "alternate"].includes(frame[4]?.event))
  assert.equal(changes.length, 1)
  const change = changes[0][4]
  assert.equal(change.event, "check")
  assert.equal("cid" in change, false)
  assert.deepEqual(change.meta, { _target: "species" })
  const fields = new URLSearchParams(change.value)
  assert.deepEqual(fields.getAll("species"), ["Marsh wren"])
  assert.equal(fields.get("action"), "record")
  assert.equal(fields.get("next"), "4")
  assert.ok(fields.get("_csrf_token"))
})

test("the field handler selects a component in the context of the associated form", async t => {
  const { page, origin } = await open(t, "socket")
  const connecting = page.waitForEvent("websocket")
  await connected(page, origin)
  const socket = await connecting
  const cids = await page.evaluate(() => [1, 2, 3].map(n => Number(
    document.getElementById("activity-bird-" + n).closest("[data-phx-component]").dataset.phxComponent,
  )))
  // Each probe is a real field-level change. The app refuses this
  // additional event, so no incomplete submission can edit a sighting.
  for (const [key, formTarget, inputTarget, expected] of [
    ["source", "#activity-bird-1", null, cids[2]],
    ["selector", "#activity-bird-1", "#activity-bird-2", cids[1]],
    ["root", null, "#activity-bird-2", undefined],
    ["numeric", String(cids[0]), "#activity-bird-2", cids[0]],
  ]) {
    const event = "probe-" + key
    await page.evaluate(({ event, formTarget, inputTarget }) => {
      const form = document.createElement("form")
      form.id = "form-" + event
      if (formTarget) form.setAttribute("phx-target", formTarget)
      form.setAttribute("phx-change", "ignored")
      form.setAttribute("phx-value-source", "form")
      const token = document.createElement("input")
      token.type = "hidden"
      token.name = "token"
      token.value = "omit"
      const first = document.createElement("input")
      first.name = "title"
      first.value = "first"
      first.setAttribute("phx-change", "wrong")
      form.append(token, first)
      document.getElementById("entry").after(form)
      const last = document.createElement("input")
      last.id = event
      last.name = "title"
      last.setAttribute("form", form.id)
      last.setAttribute("phx-change", event)
      if (inputTarget) last.setAttribute("phx-target", inputTarget)
      document.getElementById("activity-bird-3").after(last)
    }, { event, formTarget, inputTarget })
    const request = socket.waitForEvent("framesent", {
      predicate: frame => JSON.parse(frame.payload)[4]?.event === event,
    })
    const refusal = socket.waitForEvent("framereceived", {
      predicate: frame => JSON.parse(frame.payload)[4]?.status === "error",
    })
    await page.locator("#" + event).fill("last")
    const sent = JSON.parse((await request).payload)
    const rejected = JSON.parse((await refusal).payload)
    assert.equal(rejected[1], sent[1])
    assert.equal(sent[4].cid, expected)
    assert.equal(sent[4].value, "title=first&title=last")
    assert.deepEqual(sent[4].meta, { _target: "title", source: "form" })
  }
  assert.deepEqual(await rows(page), first)
})

test("a list of targets delivers one click per matched element in display order", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin)
  const expected = await page.evaluate(() => ["bird-1", "bird-3"].map(key =>
    Number(document.getElementById("activity-" + key).closest("[data-phx-component]").getAttribute("data-phx-component"))
  ))
  assert.ok(expected.every(cid => Number.isSafeInteger(cid) && cid > 0))
  assert.notEqual(expected[0], expected[1])
  const source = page.locator("#activity-bird-1 .pulse-mark")
  for (const name of ["star", "unstar"]) {
    await source.evaluate((button, name) => {
      // The client queries once in DOM order. A repeated ID, a missing
      // element and the selector order cannot add extra requests.
      const target = "#activity-bird-3, #removed, #activity-bird-1, #activity-bird-3"
      if (name === "star") {
        button.setAttribute("phx-target", target)
      } else {
        button.setAttribute("phx-target", "#activity-bird-2")
        button.setAttribute("phx-click", JSON.stringify([
          ["push", { event: name, target, value: { source: "command" } }],
        ]))
      }
    }, name)
    const start = sent.length
    await source.click()
    await page.waitForFunction(label => ["bird-1", "bird-3"].every(key => {
      const current = document.querySelector("#activity-" + key + " .pulse-mark")
      return current?.dataset.starred === label && !current.hasAttribute("data-phx-ref-src")
    }), String(name === "star"))
    const requests = sent.slice(start).filter(f => f[4]?.event === name).map(f => f[4])
    assert.deepEqual(requests.map(request => request.cid), expected)
    assert.ok(requests.every(request => request.type === "click"))
    if (name === "unstar") assert.ok(requests.every(request => request.value.source === "command"))
    assert.equal(await page.locator("#activity-bird-2 .pulse-mark").getAttribute("data-starred"), "true")
  }
})

test("a removed form target still affects which component receives a recovered draft", async t => {
  // LiveSocket clones the old form. The incoming form has no target.
  // A numeric target survives. A selector uses the new form's owner.
  for (const numeric of [true, false]) {
    const { page, origin, sent, received } = await open(t, "socket")
    await captureDisconnect(page)
    await connected(page, origin)
    const expected = await page.locator("#species").evaluate((input, numeric) => {
      const cid = el => Number(el.closest("[data-phx-component]").getAttribute("data-phx-component"))
      const other = cid(document.getElementById("activity-bird-2"))
      input.value = "Marsh bird"
      input.form.setAttribute("phx-target", numeric ? String(other) : "#activity-bird-2")
      return numeric ? other : cid(input.form)
    }, numeric)
    const socket = page.waitForEvent("websocket")
    await page.evaluate(() => window.disconnect())
    const next = await socket
    const draft = () => sent.find(frame => frame[4]?.event === "recover-draft")
    const reply = () => draft() && received.find(f => f[1] === draft()[1] && f[3] === "phx_reply")
    if (!reply()) await next.waitForEvent("framereceived", { predicate: () => Boolean(reply()) })
    assert.equal(draft()[4].cid, expected)
    assert.equal(new URLSearchParams(draft()[4].value).get("species"), "Marsh bird")
    // The log accepts draft recovery only on the view, never on a row.
    assert.equal(reply()[4].status, "error")
  }
})

test("form recovery restores an unsent draft and releases the old file selection", async t => {
  const { page, origin, sent, binary } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        window.interrupt = () => this.close()
      }
    }
  })
  await connected(page, origin)
  await page.locator("#sightings").setInputFiles(listFile("Wren"))
  await button(page, "Cancel upload").waitFor()
  // This value has never reached the server's debounced handler.
  await page.locator("#species").evaluate(input => {
    input.value = "House sparrow"
    input.form.setAttribute("phx-value-area", "Coast & marsh")
    window.interrupt()
  })
  await page.getByText("Ready to record House sparrow").waitFor()
  assert.equal(await page.locator("#species").inputValue(), "House sparrow")
  assert.equal(await page.locator("#sightings").inputValue(), "")
  assert.equal(await page.locator(".transfer").count(), 0)
  // Match the native client's replay of an untouched field and the old
  // hidden controls, in document order, on the new channel.
  const recovery = sent.filter(frame => frame[4]?.event === "recover-draft")
  assert.equal(recovery.length, 1)
  const payload = recovery[0][4]
  assert.equal(payload.type, "form")
  assert.equal(payload.meta._target, "species")
  assert.equal(payload.meta.area, "Coast & marsh")
  assert.deepEqual(payload.uploads, {})
  const fields = new URLSearchParams(payload.value)
  assert.deepEqual([...fields.keys()], ["_csrf_token", "next", "action", "_unused_species", "species"])
  assert.ok(fields.get("_csrf_token"))
  assert.equal(fields.get("next"), "4")
  assert.equal(fields.get("action"), "record")
  assert.equal(fields.get("_unused_species"), "")
  assert.equal(fields.get("species"), "House sparrow")
  assert.equal(sent.filter(frame => frame[4]?.event === "select").length, 1)
  assert.equal(binary.length, 0)
  await button(page, "Record").click()
  await page.locator('#status[data-recorded="4"]').waitFor()
  assert.deepEqual(await rows(page), ["House sparrow", ...first])
  const saved = sent.filter(frame => frame[4]?.event === "record")
  assert.equal(saved.length, 1)
  const submitted = new URLSearchParams(saved[0][4].value)
  assert.deepEqual([...submitted.keys()], ["_csrf_token", "next", "action", "species"])
  assert.equal(submitted.get("next"), "4")
  assert.equal(submitted.get("species"), "House sparrow")
})

test("the file example opens and closes without scripts", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin)
  const toggle = page.locator("#format-toggle")
  await toggle.focus()
  await page.keyboard.press("Enter")
  assert.equal(await page.locator("#format-guide pre").innerText(), "Snowy egret\nHouse sparrow\nWood duck")
  assert.equal(await button(page, "Close example").count(), 0)
  await page.keyboard.press("Enter")
  await page.locator("#format-guide:not([open])").waitFor()
})

test("a reusable local command acts only on the closest disclosure and its own controls", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin)
  const count = () => sent.filter(frame => frame[3] === "event").length
  const before = count()
  const guide = page.locator("#format-guide")
  const close = JSON.parse(await guide.getAttribute("data-action-close"))
  assert.deepEqual(close, [
    ["remove_attr", { attr: "open" }],
    ["focus", { to: { inner: ".guide-toggle" } }],
  ])
  // Mount a second copy with different IDs to exercise the same commands
  // on adjacent controls in one view.
  await guide.evaluate(first => {
    const second = first.cloneNode(true)
    second.id = "second-guide"
    second.querySelector("summary").id = "second-toggle"
    first.after(second)
    first.open = true
    second.open = true
  })
  await page.locator("#second-guide button").click()
  await page.locator("#second-guide:not([open]) #second-toggle:focus").waitFor()
  assert.ok(await guide.evaluate(el => el.open))
  await page.keyboard.press("Enter")
  await page.locator("#second-guide[open]").waitFor()
  await page.locator("#format-toggle").focus()
  await page.keyboard.press("Escape")
  await page.locator("#format-guide:not([open]) #format-toggle:focus").waitFor()
  assert.ok(await page.locator("#second-guide").evaluate(el => el.open))
  assert.equal(count(), before)
})

test("the connected file example handles focus, Escape and dismissal locally", async t => {
  const { page, origin, sent } = await open(t, "socket", { viewport: { width: 360, height: 740 } })
  await connected(page, origin)
  const count = () => sent.filter(frame => frame[3] === "event").length
  const before = count()
  const toggle = page.locator("#format-toggle")
  await toggle.focus()
  await page.keyboard.press("Enter")
  await page.locator("#format-guide[open] pre").waitFor()
  await page.keyboard.press("Tab")
  assert.equal(await page.evaluate(() => document.activeElement.textContent), "Close example")
  await page.keyboard.press("Escape")
  await page.locator("#format-guide:not([open]) #format-toggle:focus").waitFor()
  await page.keyboard.press("Enter")
  await button(page, "Close example").click()
  await page.locator("#format-guide:not([open]) #format-toggle:focus").waitFor()
  assert.equal(count(), before)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
})

for (const mode of ["native", "socket"]) {
  test("long escaped species preserve accessible control names over " + mode, async t => {
    const { page, origin } = await open(t, mode, { javaScriptEnabled: mode !== "native" })
    if (mode === "native") await page.goto(origin)
    else await connected(page, origin)
    const species = "Northern " + "&".repeat(96) + " <tern>"
    await page.locator("#species").fill(species)
    await button(page, "Record").click()
    await button(page, "Star " + species).click()
    await button(page, "Unstar " + species).waitFor()
    assert.equal(await button(page, "Move " + species + " to top").count(), 1)
    assert.equal(await page.locator("article h2").first().textContent(), species)
    await button(page, "Remove " + species).click()
    await page.locator("#name-bird-4").waitFor({ state: "detached" })
    assert.deepEqual(await rows(page), first)
  })
}

for (const mode of ["socket", "polling"]) {
  test("a summary stream edits and prunes individual DOM rows over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 360, height: 720 } })
    await connected(page, origin)
    await link(page, "Summary").click()
    await page.locator("[data-phx-main].phx-connected #queue").waitFor()
    const names = () => page.locator("#queue > li span").allTextContents()
    const item = n => page.locator("#queue-bird-" + n)
    const control = (n, name) => button(item(n), name)
    assert.deepEqual(await names(), first)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    const egret = await item(3).elementHandle()
    const review = await page.locator('[data-live-key="review"]').getAttribute("data-phx-component")
    assert.equal(await control(3, "Reviewed").getAttribute("phx-target"), review)
    const firstId = await item(1).getAttribute("id")
    assert.equal(await control(1, "Hide").getAttribute("phx-value-row"), firstId)
    const hide = JSON.parse(await control(1, "Hide").getAttribute("phx-click"))
    assert.equal(hide.find(([name]) => name === "push")[1].target, Number(review))
    await control(3, "Reviewed").click()
    await item(3).locator("[aria-pressed=true]").waitFor()
    assert.equal(await egret.evaluate(node => node === document.querySelector("#queue-bird-3")), true)
    if (mode === "socket") {
      const request = sent.find(frame => frame[4]?.event === "review-mark")
      assert.equal(request[4].cid, Number(review))
      const reply = received.find(frame => frame[1] === request[1] && frame[3] === "phx_reply")
      const diff = reply[4].response.diff
      assert.deepEqual(Object.keys(diff.c), [String(request[4].cid)])
      const edit = diff.c[request[4].cid][0][0]
      assert.deepEqual(edit.stream, ["queue", [["queue-bird-3", -1, null, true]], []])
      assert.equal(edit.k.kc, 1)
      assert.ok(edit.k[0][1].includes("Snowy egret"))
      assert.ok(!JSON.stringify(diff).includes("Brown pelican"))
    }
    await control(3, "Move to top").click()
    await page.locator("#queue > #queue-bird-3:first-child").waitFor()
    assert.deepEqual(await names(), [first[2], first[0], first[1]])
    assert.equal(await egret.evaluate(node => node === document.querySelector("#queue-bird-3")), true)
    assert.equal(await control(3, "Reviewed").getAttribute("aria-pressed"), "true")
    await control(1, "Hide").click()
    await item(1).waitFor({ state: "detached" })
    assert.deepEqual(await names(), [first[2], first[1]])
    await page.locator("#review-reset:focus").waitFor()
    if (mode === "socket") {
      const request = sent.find(frame => frame[4]?.event === "review-hide")
      assert.equal(request[4].cid, Number(review))
      assert.equal(request[4].value.row, firstId)
      assert.equal("key" in request[4].value, false)
      const reply = received.find(frame => frame[1] === request[1] && frame[3] === "phx_reply")
      const edit = reply[4].response.diff.c[request[4].cid][0][0]
      assert.deepEqual(edit.stream, ["queue", [], [firstId]])
      assert.equal(edit.k.kc, 0)
    }
    await button(page, "Show first sighting").click()
    await page.locator("#queue > #queue-bird-1:first-child").waitFor()
    assert.deepEqual(await names(), [first[0], first[2], first[1]])
    await control(2, "Keep two").click()
    await page.locator("#queue > #queue-bird-2:first-child").waitFor()
    await item(3).waitFor({ state: "detached" })
    assert.deepEqual(await names(), [first[1], first[0]])
    // Show first must wait for the mark, even when the reader presses
    // it immediately. Moving the same row twice keeps one checked row.
    const start = sent.length
    const show = button(page, "Show first sighting")
    await control(1, "Reviewed").click()
    for (let i = 0; i < 2; i++) {
      await show.click()
      await page.locator("#review-first:enabled").waitFor()
      await page.locator('#queue > #queue-bird-1:first-child [aria-pressed="true"]').waitFor()
      assert.deepEqual(await names(), [first[0], first[1]])
    }
    if (mode === "socket") {
      const requests = sent.slice(start).filter(frame => frame[4]?.event === "review-first")
      assert.equal(requests.length, 2)
      const component = page.locator('[data-live-key="review"]')
      const cid = Number(await component.getAttribute("data-phx-component"))
      for (const frame of requests) {
        const event = frame[4]
        assert.equal(event.type, "hook")
        assert.deepEqual(event.value, ["bird-1"])
        assert.equal(event.cid, cid)
      }
    }
    // Read the actual loading lifecycle inside its events. A loopback
    // response can finish before a polling assertion sees the pending state.
    await page.evaluate(() => {
      window.reviewLoading = []
      for (const phase of ["start", "stop"]) {
        window.addEventListener("phx:page-loading-" + phase, event => {
          if (event.detail.kind !== "element" || event.detail.target?.id !== "review-reset") return
          const title = document.querySelector("#review-title")
          const trigger = document.querySelector("#review-reset")
          window.reviewLoading.push([
            phase, trigger.textContent, trigger.disabled, title.classList.contains("phx-click-loading"),
          ])
        })
      }
    })
    await button(page, "Restore all").click()
    await item(3).waitFor()
    await page.waitForFunction(() => window.reviewLoading.some(([phase]) => phase === "stop"))
    assert.deepEqual(await page.evaluate(() => window.reviewLoading), [
      ["start", "Restoring…", true, true],
      ["stop", "Restore all", false, false],
    ])
    assert.deepEqual(await names(), first)
    if (mode === "socket") {
      const restore = sent.filter(frame => frame[4]?.event === "review-reset")
      assert.equal(restore.length, 1)
      const component = page.locator('[data-live-key="review"]')
      assert.equal(restore[0][4].cid, Number(await component.getAttribute("data-phx-component")))
      assert.deepEqual(restore[0][4].value, { value: "" })
    }
    assert.equal(await control(3, "Reviewed").getAttribute("aria-pressed"), "false")
    await control(2, "Hide").click()
    await item(2).waitFor({ state: "detached" })
    await page.reload()
    await page.locator("[data-phx-main].phx-connected #queue").waitFor()
    assert.deepEqual(await names(), first)
    await button(page, "Back to sightings").click()
    await page.locator("#status[data-count]").waitFor()
    assert.deepEqual(await rows(page), first)
  })
}

test("a disconnected summary stream re-seeds from the log without replaying temporary edits", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        window.disconnect = () => this.close()
      }
    }
  })
  await connected(page, origin)
  await link(page, "Summary").click()
  await page.locator("[data-phx-main].phx-connected #queue").waitFor()
  await button(page, "Star Snowy egret").click()
  await button(page, "Unstar Snowy egret").waitFor()
  const hide = button(page.locator("#queue-bird-1"), "Hide")
  await hide.click()
  await hide.waitFor({ state: "detached" })
  await page.evaluate(() => window.disconnect())
  await hide.waitFor()
  assert.deepEqual(await page.locator("#queue > li span").allTextContents(), first)
  assert.equal(await page.locator("#summary-stars").innerText(), "2")
  await button(page, "Unstar Snowy egret").waitFor()
  assert.equal(sent.filter(frame => frame[4]?.event === "summary-star").length, 1)
  assert.equal(sent.filter(frame => frame[4]?.event === "review-hide").length, 1)
  assert.ok(sent.some(frame => frame[3] === "phx_join" && frame[4]?.params?._mounts > 0))
})

test("native multipart groups commit in file order and roll back on an invalid later file", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin)
  const input = page.locator("#sightings")
  await input.setInputFiles([listFile("Linnet"), listFile([78, 255], "bad.txt")])
  const rejected = page.waitForResponse(response => response.url().endsWith("/import"))
  await button(page, "Import").click()
  assert.equal((await rejected).status(), 422)
  assert.deepEqual(await rows(page), first)
  await input.setInputFiles([
    listFile("Linnet\nTern", "A.txt"), listFile("Kite & <finch>", "B.txt"), listFile("Snipe", "C.txt"),
  ])
  await button(page, "Import").click()
  assert.deepEqual(await rows(page), ["Linnet", "Tern", "Kite & <finch>", "Snipe", ...first])
})

for (const mode of ["socket", "polling"]) {
  test("component upload channels cancel one file and commit the rest in selection order over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 360, height: 790 } })
    await connected(page, origin)
    const input = page.locator("#sightings")
    const names = Array.from({ length: 13 }, (_, i) => "Sighting " + i + " " + "w".repeat(85))
    const selected = [
      listFile(names.join("\n"), "first.txt"), listFile("Canceled", "second.txt"), listFile("Thrush", "third.txt"),
    ]
    if (mode === "socket") [selected[0], selected[1]] = [selected[1], selected[0]]
    const picker = await input.evaluate(el => {
      const form = el.form
      const fields = Array.from(new FormData(form)).filter(([, value]) => typeof value === "string")
      // A same-name hidden value would reach a multipart route. Connected
      // serialization drops that entire name once it encounters a File.
      const hidden = document.createElement("input")
      hidden.type = "hidden"
      hidden.name = el.name
      hidden.value = "shadow"
      form.append(hidden)
      return { fields, name: el.name, ref: el.dataset.phxUploadRef, event: form.getAttribute("phx-change") }
    })
    await input.setInputFiles(selected)
    const third = await button(page, "Cancel third.txt").elementHandle()
    await button(page, "Cancel second.txt").click()
    await page.locator('.transfer[id^="transfer-"]').nth(2).waitFor({ state: "detached" })
    assert.equal(await page.locator(".transfer").count(), 2)
    assert.ok(await third.evaluate(el => el.isConnected && el.closest(".transfer") === document.querySelectorAll(".transfer")[1]))
    await input.setInputFiles(listFile("Pipit", "last.txt"))
    await button(page, "Cancel last.txt").waitFor()
    assert.equal(await page.locator(".transfer").count(), 3)
    await button(page, "Import").click()
    await page.locator("#import-note").filter({ hasText: "Imported 15 sightings" }).waitFor()
    assert.deepEqual(await rows(page), [...names, "Thrush", "Pipit", ...first])
    assert.equal(await input.getAttribute("data-phx-active-refs"), "")
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    if (mode === "socket") {
      const selection = sent.find(frame => frame[4]?.event === picker.event)
      assert.equal(typeof selection[4].cid, "number")
      assert.equal(selection[4].meta._target, picker.name)
      assert.deepEqual(Array.from(new URLSearchParams(selection[4].value)), picker.fields)
      const offered = selection[4].uploads[picker.ref]
      assert.deepEqual(offered.map(entry => entry.name), selected.map(file => file.name))
      assert.ok(offered.every(entry => entry.path === picker.name))
      const transferChanges = request => {
        const reply = received.find(frame => frame[1] === request[1] && frame[2] === request[2] && frame[3] === "phx_reply")
        const fields = reply[4].response.diff.c?.[selection[4].cid]?.[2]
        return Object.values(fields ?? {}).find(value => value?.k)
      }
      const initial = transferChanges(selection)
      assert.equal(initial.k.kc, 3)
      assert.ok(initial.s.length > 3)
      const cancel = sent.find(frame => frame[4]?.event === "cancel-upload")
      assert.deepEqual(transferChanges(cancel), { k: { kc: 2, 0: 1, 1: 2 } })
      // Several channel workers may have advanced before the first wake-up.
      // Every changed row still carries just the two byte counts.
      const edits = sent.filter(frame => frame[3] === "progress").map(transferChanges).filter(Boolean)
      assert.ok(edits.length > 0)
      for (const delta of edits) {
        assert.equal(delta.s, undefined)
        assert.equal(delta.k.kc, 3)
        for (const [index, row] of Object.entries(delta.k)) {
          if (index === "kc") continue
          const values = Object.values(row)
          assert.equal(values.length, 2)
          assert.equal(values[0], values[1])
          assert.match(values[0], /^[0-9]+$/)
        }
      }
      const grant = sent.find(frame => frame[3] === "allow_upload")
      assert.equal(grant[4].cid, selection[4].cid)
      assert.equal(grant[4].ref, picker.ref)
      assert.ok(grant[4].entries.every(entry => !Object.hasOwn(entry, "path")))
      assert.deepEqual(grant[4].entries.map(entry => entry.name), ["first.txt", "third.txt", "last.txt"])
      const reply = received.find(frame => frame[1] === grant[1] && frame[3] === "phx_reply")
      assert.equal(new Set(Object.values(reply[4].response.entries)).size, 3)
      const joins = sent.filter(frame => frame[2].startsWith("lvu:") && frame[3] === "phx_join")
      assert.equal(new Set(joins.map(frame => frame[2])).size, 3)
      const completed = sent.filter(frame => frame[3] === "progress" && frame[4].progress === 100)
      assert.equal(completed.length, 3)
      assert.ok(completed.every(frame => frame[4].cid === selection[4].cid))
    }
  })
}

test("an oversized set starts no transfers and an invalid second file leaves the log untouched", async t => {
  const { page, origin, binary } = await open(t, "socket")
  await connected(page, origin)
  const input = page.locator("#sightings")
  await input.setInputFiles([listFile("a".repeat(5100)), listFile("b".repeat(3100), "more.txt")])
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.equal(binary.length, 0)
  assert.equal(await input.getAttribute("data-phx-active-refs"), "")
  await input.setInputFiles([listFile("Bittern"), listFile([0, 2, 4], "broken.txt")])
  await button(page, "Cancel broken.txt").waitFor()
  await button(page, "Import").click()
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.deepEqual(await rows(page), first)
  assert.equal(await input.getAttribute("data-phx-active-refs"), "")
})

test("automatic upload preserves completed files across later selections and supports individual cancellation", async t => {
  const { page, origin, binary } = await open(t, "auto")
  await connected(page, origin)
  const input = page.locator("#sightings")
  await input.setInputFiles(listFile("Kite", "early.txt"))
  await page.locator('#sightings:not([data-phx-done-refs=""])').waitFor()
  await input.setInputFiles(listFile("Swan", "late.txt"))
  await page.locator('#sightings[data-phx-done-refs*=","]').waitFor()
  assert.equal(binary.length, 2)
  assert.deepEqual(await rows(page), first)
  await button(page, "Cancel late.txt").click()
  await button(page, "Cancel upload").waitFor()
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "Kite" }).waitFor()
  assert.deepEqual(await rows(page), ["Kite", ...first])
  assert.equal(binary.length, 2)
})

test("native summary stars persist in the selected log filter", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin)
  await link(page, "Starred").click()
  const filtered = page.url()
  await link(page, "Summary").click()
  const summary = page.url()
  const result = page.waitForResponse(input => input.request().method() === "POST" && input.url() === summary)
  await button(page, "Star Snowy egret").click()
  assert.equal((await result).status(), 303)
  assert.equal(page.url(), summary)
  assert.equal(await page.locator("#summary-stars").innerText(), "2")
  await button(page, "Unstar Black oystercatcher").click()
  assert.equal(await page.locator("#summary-stars").innerText(), "1")
  await button(page, "Back to sightings").click()
  assert.equal(new URL(page.url()).pathname, new URL(filtered).pathname)
  assert.deepEqual(await rows(page), [first[2]])
})

for (const mode of ["socket", "polling"]) {
  test("one summary diff changes a saved star and its running count over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 360, height: 790 } })
    await connected(page, origin)
    await link(page, "Starred").click()
    await page.waitForURL("**/starred")
    const filtered = page.url()
    await link(page, "Summary").click()
    const queue = page.locator("[data-phx-main].phx-connected #queue")
    await queue.waitFor()
    const egret = queue.locator("#queue-bird-3")
    const node = await egret.elementHandle()
    await button(egret, "Reviewed").click()
    await egret.locator("[aria-pressed=true]").waitFor()
    await button(egret, "Move to top").click()
    await page.locator("#queue > #queue-bird-3:first-child").waitFor()
    const documents = []
    page.on("request", request => { if (request.isNavigationRequest()) documents.push(request.url()) })
    await button(page, "Star Snowy egret").click()
    await button(page, "Unstar Snowy egret").waitFor()
    assert.equal(await page.locator("#summary-stars").innerText(), "2")
    assert.equal(await button(egret, "Reviewed").getAttribute("aria-pressed"), "true")
    assert.equal(await node.evaluate(item => item === document.querySelector("#queue > li:first-child")), true)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    assert.deepEqual(documents, [])
    if (mode === "socket") {
      const request = sent.find(frame => frame[4]?.event === "summary-star")
      assert.equal(request[4].type, "form")
      const response = received.find(frame => frame[1] === request[1] && frame[3] === "phx_reply")[4].response
      assert.equal(Object.keys(response.diff.c).length, 2)
      const seed = received.map(frame => frame[4].response?.rendered?.c?.[request[4].cid]?.[0]?.[0])
        .find(part => part?.stream?.[0] === "queue")
      assert.ok(seed.p[0].join("").includes("Keep two"))
      assert.equal(seed.k.kc, 3)
      for (let i = 0; i < seed.k.kc; i++) {
        assert.equal(seed.k[i][1].s, 0)
        assert.equal(Object.keys(seed.k[i][1]).length, seed.p[0].length)
      }
      const report = await page.locator('[data-live-key="report"]').getAttribute("data-phx-component")
      assert.deepEqual(Object.values(response.diff.c[report][2]), ["2"])
      const edits = response.diff.c[request[4].cid][0][0]
      assert.equal(typeof edits.k[0][1], "string")
      assert.deepEqual(edits.stream, ["queue", [["queue-bird-3", -1, null, true]], []])
      assert.equal(edits.k.kc, 1)
      assert.ok(!JSON.stringify(response).includes("Black oystercatcher"))
    }
    await page.reload()
    await queue.waitFor()
    assert.equal(await page.locator("#summary-stars").innerText(), "2")
    await button(page, "Unstar Snowy egret").waitFor()
    assert.equal(await button(egret, "Reviewed").getAttribute("aria-pressed"), "false")
    assert.deepEqual(await queue.locator(":scope > li span").allTextContents(), first)
    await button(page, "Unstar Black oystercatcher").click()
    await button(page, "Star Black oystercatcher").waitFor()
    assert.equal(await page.locator("#summary-stars").innerText(), "1")
    await button(page, "Back to sightings").click()
    await page.waitForURL(filtered)
    await page.locator("#status[data-count]").waitFor()
    assert.deepEqual(await rows(page), [first[2]])
  })
}

for (const mode of ["native", "socket", "polling"]) {
  test("review flash arrives once at the selected filter and dismisses over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { javaScriptEnabled: mode !== "native" })
    if (mode === "native") await page.goto(origin)
    else await connected(page, origin)
    await link(page, "Starred").click()
    await page.waitForURL("**/starred")
    const filtered = page.url()
    const summary = link(page, "Summary")
    assert.equal(await summary.getAttribute("id"), "summary-link")
    assert.equal(await summary.getAttribute("data-phx-link"), "redirect")
    assert.equal(await summary.getAttribute("data-phx-link-state"), "push")
    const destination = new URL(await summary.getAttribute("href"), filtered).href
    await summary.click()
    if (mode !== "native") await page.locator(".phx-connected #summary").waitFor()
    await page.waitForURL(destination)
    const updates = []
    page.on("request", request => { if (request.isNavigationRequest()) updates.push(request.url()) })
    await button(page, "Back to sightings").click()
    const notice = page.locator("#review-notice [role=status]")
    await notice.waitFor()
    assert.equal(page.url(), filtered)
    assert.equal(await notice.innerText(), "Review complete. 1 of 3 sightings starred.")
    if (mode !== "native") assert.deepEqual(updates, [])
    if (mode === "socket") {
      const redirect = received.find(frame => frame[4]?.response?.live_redirect)[4].response.live_redirect
      assert.match(redirect.flash, /^[0-9a-f]{64}$/)
      assert.ok(sent.some(frame => frame[3] === "phx_join" && frame[4].redirect === filtered &&
        frame[4].flash === redirect.flash))
    }
    assert.ok(!(await page.context().cookies()).some(cookie => cookie.name === "__phoenix_flash__"))
    if (mode === "native") await link(page, "Dismiss").click()
    else {
      const prefetched = await page.request.get(filtered)
      assert.equal(prefetched.status(), 200)
      assert.ok(!(await prefetched.text()).includes('id="review-notice"'))
      assert.equal(await notice.innerText(), "Review complete. 1 of 3 sightings starred.")
      const dismiss = button(page, "Dismiss")
      assert.equal(await dismiss.getAttribute("id"), "review-dismiss")
      assert.equal(await dismiss.getAttribute("aria-keyshortcuts"), "Escape")
      await dismiss.press("ArrowDown")
      assert.equal(await notice.count(), 1)
      await dismiss.click()
    }
    await notice.waitFor({ state: "detached" })
    if (mode !== "native") {
      assert.deepEqual(updates, [])
      await page.locator("#summary-link:focus").waitFor()
    }
    if (mode === "socket") {
      const clicks = sent.filter(frame => frame[4]?.event === "lv:clear-flash")
      assert.equal(clicks.length, 1)
      assert.equal(clicks[0][4].type, "click")
      assert.deepEqual(clicks[0][4].value, { value: "", key: "review" })
      assert.ok(clicks[0][4].cid)
    }
    if (mode !== "native") {
      await link(page, "Summary").click()
      await page.locator(".phx-connected #summary").waitFor()
      await button(page, "Back to sightings").click()
      await notice.waitFor()
      await button(page, "Dismiss").press("Escape")
      await notice.waitFor({ state: "detached" })
      await page.locator("#summary-link:focus").waitFor()
      assert.deepEqual(updates, [])
      if (mode === "socket") {
        const shortcuts = sent.filter(frame => frame[4]?.event === "dismiss-review")
        assert.equal(shortcuts.length, 1)
        assert.equal(shortcuts[0][4].type, "keydown")
        assert.deepEqual(shortcuts[0][4].value, { key: "Escape", value: "" })
        assert.ok(shortcuts[0][4].cid)
      }
    }
    await link(page, "Summary").click()
    if (mode !== "native") await page.locator(".phx-connected #summary").waitFor()
    await button(page, "Back to sightings").click()
    await notice.waitFor()
    await page.reload()
    if (mode !== "native") await page.locator("#status[data-count]").waitFor()
    assert.equal(await notice.count(), 0)
  })

  test("document flash reaches a script-free printable log once over " + mode, async t => {
    const { page, origin, received } = await open(t, mode, { javaScriptEnabled: mode !== "native" })
    if (mode === "native") await page.goto(origin)
    else await connected(page, origin)
    const root = page.url()
    await link(page, "Summary").click()
    if (mode !== "native") await page.locator(".phx-connected #summary").waitFor()
    await button(page, "Print view").click()
    await page.waitForURL(root + "/print")
    const notice = page.locator("#print-log [role=status]")
    assert.equal(await notice.innerText(), "Review complete. 1 of 3 sightings starred.")
    assert.equal(await page.locator("#print-log li").count(), 3)
    assert.equal(await page.locator("#print-log li strong").count(), 1)
    assert.equal(await page.locator("script, [data-phx-main]").count(), 0)
    assert.ok(!(await page.context().cookies()).some(cookie => cookie.name === "__phoenix_flash__"))
    if (mode === "socket") {
      const redirect = received.find(frame => frame[4]?.response?.redirect)[4].response.redirect
      assert.match(redirect.flash, /^[0-9a-f]{64}$/)
      assert.equal(redirect.to, new URL(page.url()).pathname)
      assert.equal(redirect.kind, undefined)
    }
    await page.emulateMedia({ media: "print" })
    assert.equal(await notice.isVisible(), false)
    await page.emulateMedia({ media: "screen" })
    assert.equal(await notice.isVisible(), true)
    await page.reload()
    assert.equal(await notice.count(), 0)
    await link(page, "Back to summary").click()
    await page.locator("#summary-all").waitFor()
  })
}

test("native sticky survey forms return to the summary and update the original conditions", async t => {
  const { page, origin } = await open(t, "native", { javaScriptEnabled: false })
  await page.goto(origin + "/survey/sticky")
  await button(page, "Rain").click()
  await link(page, "Summary").click()
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Rain")
  assert.equal(await page.locator("[data-phx-sticky], script, #summary-sky").count(), 0)
  const summary = page.url()
  await button(page, "Cloudy").click()
  assert.equal(page.url(), summary)
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Cloudy")
  await button(page, "Back to sightings").click()
  assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Cloudy")
})

for (const mode of ["socket", "polling"]) {
  test("a sticky weather channel keeps its DOM and observer across main navigation over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 375, height: 810 } })
    await connected(page, origin + "/survey/sticky")
    const linked = page.locator("[data-phx-sticky].phx-connected #weather[data-linked]")
    await linked.waitFor()
    const form = await linked.elementHandle()
    const sticky = page.locator("[data-phx-sticky]")
    const child = await sticky.elementHandle()
    assert.equal(await sticky.getAttribute("data-phx-main"), null)
    assert.equal(await sticky.getAttribute("data-phx-parent-id"), null)
    const surveys = () => sent.filter(frame => frame[2].startsWith("lv:weather-") && frame[3] === "phx_join")
    if (mode === "socket") {
      assert.equal(surveys().length, 1)
      assert.equal(surveys()[0][4].sticky, true)
      assert.equal(surveys()[0][4].url, undefined)
      assert.equal(surveys()[0][2], "lv:" + await sticky.getAttribute("id"))
      assert.equal(surveys()[0][4].session, await sticky.getAttribute("data-phx-session"))
    }
    await button(page, "Rain").click()
    await linked.locator('[aria-pressed="true"][value="Rain"]').waitFor()
    const observer = await page.context().newPage()
    await observer.goto(origin + await link(page, "Open observer in a new tab").getAttribute("href"))
    await link(page, "Summary").click()
    await page.locator("#report-title").waitFor()
    await linked.waitFor()
    assert.equal(await page.locator("#summary-sky").count(), 0)
    assert.equal(await child.evaluate(el => el === document.querySelector("[data-phx-sticky]")), true)
    assert.equal(await form.evaluate(el => el === document.getElementById("weather")), true)
    assert.equal(await page.locator("#weather [role=status]").innerText(), "Recorded Rain")
    await button(observer, "Cloudy").click()
    await linked.locator('[aria-pressed="true"][value="Cloudy"]').waitFor()
    await button(page, "Star Snowy egret").click()
    await button(page, "Unstar Snowy egret").waitFor()
    await button(page, "Clear").click()
    await linked.locator('[aria-pressed="true"][value="Clear"]').waitFor()
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await button(page, "Back to sightings").click()
    await page.locator("#status[data-count]").waitFor()
    await linked.waitFor()
    assert.equal(await form.evaluate(el => el === document.getElementById("weather")), true)
    assert.equal(await linked.locator("[role=status]").innerText(), "Recorded Clear")
    assert.equal(await linked.locator('input[name="revision"]').inputValue(), "3")
    await page.goBack()
    await page.locator("#report-title").waitFor()
    await page.goForward()
    await page.locator("#status[data-count]").waitFor()
    assert.equal(await child.evaluate(el => el === document.querySelector("[data-phx-sticky]")), true)
    if (mode === "socket") {
      assert.equal(surveys().length, 1)
      checkChildRender(received, "data-phx-sticky")
      assert.equal(sent.filter(frame => frame[2].startsWith("lv:weather-") && frame[3] === "phx_leave").length, 0)
      assert.ok(received.some(frame => frame[2].startsWith("lv:weather-") && frame[3] === "diff"))
    }
    await link(page, "Summary").click()
    await page.locator("#report-title").waitFor()
    await page.reload()
    await linked.waitFor()
    assert.equal(await linked.locator("[role=status]").innerText(), "Recorded Clear")
    await button(page, "Rain").click()
    await linked.locator('[aria-pressed="true"][value="Rain"]').waitFor()
    assert.equal(await linked.locator('input[name="revision"]').inputValue(), "4")
  })
}

test("a dropped socket restores the sticky root and current summary without a duplicate edit", async t => {
  const { page, origin, sent, received } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        window.disconnect = () => this.close()
      }
    }
  })
  await connected(page, origin + "/survey/sticky")
  const linked = page.locator("[data-phx-sticky].phx-connected #weather[data-linked]")
  await linked.waitFor()
  await link(page, "Summary").click()
  await page.locator(".phx-connected #summary").waitFor()
  await button(page, "Cloudy").click()
  await linked.locator('[aria-pressed=true][value="Cloudy"]').waitFor()
  let documents = 0
  page.on("request", request => { if (request.isNavigationRequest()) documents++ })
  const before = sent.length
  const start = received.length
  await interrupt(page, received, 2)
  await linked.waitFor({ timeout: 30000 })
  await page.locator(".phx-connected #summary").waitFor()
  assert.equal(documents, 0)
  assert.equal(await linked.locator("[role=status]").innerText(), "Recorded Cloudy")
  const rejoins = sent.slice(before).filter(frame => frame[3] === "phx_join")
  assert.ok(rejoins.some(frame => frame[4].sticky === true))
  assert.ok(rejoins.some(frame => frame[4].redirect?.endsWith("/summary")))
  assert.equal(sent.filter(frame => frame[4].event === "weather").length, 1)
  assert.equal(received.slice(start).filter(frame => frame[3] === "phx_reply" && frame[4].status === "error").length, 0)
  await button(page, "Rain").click()
  await linked.locator('[aria-pressed=true][value="Rain"]').waitFor()
  assert.equal(await linked.locator('input[name="revision"]').inputValue(), "2")
})

for (const mode of ["native", "socket", "polling"]) {
  test("species count groups saved sightings independently of review choices over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, {
      viewport: { width: 360, height: 780 }, javaScriptEnabled: mode !== "native",
    })
    if (mode === "native") await page.goto(origin)
    else await connected(page, origin)
    await page.locator("#species").fill("BROWN PELICAN")
    await button(page, "Record").click()
    await page.getByRole("heading", { name: "BROWN PELICAN", exact: true }).waitFor()
    await link(page, "Summary").click()
    const tally = page.locator("#species-counts")
    await tally.waitFor()
    if (mode !== "native") {
      await page.locator("[data-phx-main].phx-connected #summary").waitFor()
      await page.locator("#queue-bird-1").getByRole("button", { name: "Hide", exact: true }).click()
      await page.locator("#queue-bird-1").waitFor({ state: "detached" })
    }
    await link(page, "Species counts").click()
    assert.equal(await page.locator("#species-counts:target").count(), 1)
    const seen = received.length
    let documents = 0
    page.on("request", request => { if (request.isNavigationRequest()) documents++ })
    await button(page, "Count species").click()
    await tally.locator("tbody").waitFor()
    assert.equal(await tally.getByRole("status").innerText(), "3 distinct species across 4 sightings.")
    assert.equal(await button(tally, "Restart count").count(), 0)
    assert.equal(await tally.locator("tbody tr").count(), 3)
    const repeated = tally.locator("tbody tr").filter({ hasText: /brown pelican/i })
    assert.equal(await repeated.locator("td").innerText(), "2")
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    if (mode === "native") {
      assert.equal(documents, 1)
      assert.equal(sent.length, 0)
    } else {
      assert.equal(documents, 0)
      assert.equal(await page.locator("#queue-bird-1").count(), 0)
      if (mode === "socket") {
        const jobs = sent.filter(frame => frame[4]?.event === "count-species")
        assert.equal(jobs.length, 1)
        const replies = received.slice(seen)
        const pending = replies.findIndex(frame => frame[1] === jobs[0][1] && frame[3] === "phx_reply")
        const done = replies.findIndex(frame => frame[3] === "diff" && JSON.stringify(frame[4]).includes("distinct species"))
        assert.ok(pending >= 0 && done > pending)
        const progress = JSON.stringify(replies[pending][4])
        assert.ok(progress.includes("Counting species") && progress.includes("Restart count"))
        assert.deepEqual(Object.keys(replies[done][4].c), [String(jobs[0][4].cid)])
        assert.equal(replies.filter(frame => frame[3] === "species-counted").length, 0)
      }
      await button(page, "Star Snowy egret").click()
      await button(page, "Unstar Snowy egret").waitFor()
      assert.equal(await repeated.locator("td").innerText(), "2")
      await button(page, "Count species").click()
      await tally.locator('[name="attempt"][value="2"]').waitFor({ state: "attached" })
      await tally.locator("tbody").waitFor()
      assert.equal(await repeated.locator("td").innerText(), "2")
    }
    await button(page, "Back to sightings").click()
    await link(page, "Summary").click()
    await tally.waitFor()
    assert.equal(await tally.locator("tbody").count(), 0)
  })
}

test("a survey handoff keeps external controls and omits a submitter outside the component", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin + "/survey")
  await page.locator("#weather[data-linked]").waitFor()
  const endpoint = page.url() + "/weather"
  // Observe the HTTP fields in isolation. The normal print handler
  // requires the sheet value from the in-component print button.
  await page.route(endpoint, route => route.fulfill({ status: 204 }))
  await page.getByLabel("Site", { exact: true }).fill("North")
  await page.getByLabel("Recorder", { exact: true }).fill("Lea")
  await page.evaluate(() => {
    const bar = document.createElement("div")
    bar.innerHTML = '<input form="survey-notes" name="submit" type="hidden" value="outside">' +
      '<button form="survey-notes" type="submit" name="sheet" value="print">Print from toolbar</button>'
    document.querySelector("#weather").after(bar)
  })
  const post = page.waitForRequest(request => request.url() === endpoint && request.method() === "POST")
  await button(page, "Print from toolbar").click()
  const fields = new URLSearchParams((await post).postData())
  const message = sent.find(frame => frame[4]?.event === "save-notes")
  const live = new URLSearchParams(message[4].value)
  assert.deepEqual(live.getAll("sheet"), ["print"])
  assert.deepEqual(fields.getAll("sheet"), [])
  assert.deepEqual(live.getAll("submit"), ["outside"])
  assert.deepEqual(fields.getAll("submit"), ["outside"])
  assert.deepEqual(fields.getAll("survey[site]"), ["North"])
})

for (const mode of ["native", "socket", "polling"]) {
  test("a validated survey hands a single save and print to HTTP over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, {
      javaScriptEnabled: mode !== "native", viewport: { width: 360, height: 780 },
    })
    if (mode === "native") await page.goto(origin + "/survey")
    else {
      await connected(page, origin + "/survey")
      await page.locator("#weather[data-linked]").waitFor()
    }
    const log = page.url()
    const posts = []
    page.on("request", request => {
      if (!request.isNavigationRequest() || request.method() !== "POST") return
      const data = new URLSearchParams(request.postData())
      posts.push([request.url(), data.getAll("sheet"), data.getAll("notes_revision")])
    })
    const details = page.locator("#survey-notes")
    const save = button(details, "Save and print")
    await page.getByLabel("Site", { exact: true }).fill("North & <south>")
    await save.click()
    await page.locator("#f-survey-recorder--errors").waitFor()
    assert.equal(posts.length, mode === "native" ? 1 : 0)
    assert.equal(await details.getAttribute("phx-trigger-action"), null)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    posts.length = 0
    await page.getByLabel("Recorder", { exact: true }).fill("Lea")
    if (mode !== "native") {
      // This patch has already replaced the form. Install overrides on
      // the actual submitter just before LiveSocket submits through HTTP.
      await page.evaluate(() => {
        document.addEventListener("phx:update", () => {
          const submitter = document.querySelector("#survey-notes[phx-trigger-action] button[name=sheet]")
          if (!submitter) return
          submitter.formAction = "/unexpected-submit"
          submitter.formEnctype = "text/plain"
          submitter.formMethod = "dialog"
          sessionStorage.setItem("print-button", submitter.formMethod)
        })
      })
    }
    await save.click()
    await page.waitForURL("**/print")
    if (mode !== "native") {
      assert.equal(await page.evaluate(() => sessionStorage.getItem("print-button")), "dialog")
    }
    const saved = "Saved North & <south> · Lea"
    assert.equal(await page.locator("#printed-survey").innerText(), saved)
    assert.equal(await page.locator("#printed-survey south, script").count(), 0)
    assert.deepEqual(posts, [[log + "/weather", ["print"], ["0"]]])
    if (mode === "socket") {
      const submits = sent.filter(frame => frame[4]?.event === "save-notes")
      assert.equal(submits.length, 2)
      const replies = submits.map(request => received.find(frame =>
        frame[2] === request[2] && frame[1] === request[1] && frame[3] === "phx_reply",
      )[4].response.diff.c[2][0])
      assert.ok(!replies[0].includes("phx-trigger-action"))
      assert.ok(replies[1].includes('phx-trigger-action="true"'))
    }
    await page.reload()
    await page.goto(log)
    if (mode !== "native") await page.locator("#weather[data-linked]").waitFor()
    assert.equal(await page.locator("#survey-status").innerText(), saved)
    assert.equal(await details.locator('input[name="notes_revision"]').inputValue(), "1")
    assert.equal(await details.getAttribute("phx-trigger-action"), null)
    assert.equal(posts.length, 1)
  })
}

for (const mode of ["native", "socket", "polling"]) {
  test("discarding survey edits restores the saved fields over " + mode, async t => {
    const native = mode === "native"
    const { page, origin, sent } = await open(t, native ? "socket" : mode, {
      javaScriptEnabled: !native,
      viewport: { width: native ? 700 : 372, height: 820 },
    })
    if (native) {
      await page.goto(origin + "/survey/sticky")
      await link(page, "Summary").click()
    } else {
      await connected(page, origin + "/survey")
      await page.locator("#weather[data-linked]").waitFor()
    }
    const url = page.url()
    const form = page.locator("#survey-notes")
    const site = form.getByLabel("Site", { exact: true })
    const recorder = form.getByLabel("Recorder", { exact: true })
    const revision = form.locator('input[name="notes_revision"]')
    const discard = button(page, "Discard changes")
    assert.equal(await discard.count(), 1)
    assert.equal(await discard.getAttribute("type"), native ? "submit" : "reset")
    await site.fill(" ")
    if (native) await button(page, "Save details").click()
    await page.locator("#f-survey-site--errors").waitFor()
    await discard.click()
    await page.getByText("Cleared the unsaved details.", { exact: true }).waitFor()
    assert.equal(await site.inputValue(), "")
    assert.equal(await recorder.inputValue(), "")
    assert.equal(await revision.inputValue(), "1")
    assert.equal(await form.locator("[role=alert]").count(), 0)

    await site.fill("Cove · South")
    await recorder.fill("Lee")
    await button(page, "Save details").click()
    await page.getByText("Saved Cove · South · Lee", { exact: true }).waitFor()
    assert.equal(await revision.inputValue(), "2")
    await site.fill("Temporary")
    await recorder.fill("")
    if (native) await button(page, "Save details").click()
    await page.locator("#f-survey-recorder--errors").waitFor()
    await discard.click()
    await page.getByText("Discarded changes. Restored saved details.", { exact: true }).waitFor()
    assert.equal(await site.inputValue(), "Cove · South")
    assert.equal(await recorder.inputValue(), "Lee")
    assert.equal(await revision.inputValue(), "3")
    assert.equal(await form.locator("[role=alert]").count(), 0)
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "0")
    assert.equal(page.url(), url)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    if (native) assert.equal(sent.length, 0)
    if (mode === "socket") {
      const resets = sent.filter(frame => frame[4]?.meta?._target === "discard_notes")
      assert.equal(resets.length, 2)
      for (const [i, frame] of resets.entries()) {
        const message = frame[4]
        assert.equal(message.type, "form")
        assert.equal(message.event, "check-notes")
        const fields = new URLSearchParams(message.value)
        assert.deepEqual(fields.getAll("discard_notes"), ["yes"])
        assert.equal(fields.get("notes_revision"), String(i * 2))
        assert.ok(fields.has("survey[_unused_site]"))
        assert.ok(fields.has("survey[_unused_recorder]"))
        assert.ok(!fields.has("sheet"))
      }
    }
    await page.reload()
    if (!native) await page.locator("#weather[data-linked]").waitFor()
    assert.equal(await site.inputValue(), "Cove · South")
    assert.equal(await recorder.inputValue(), "Lee")
    assert.equal(await revision.inputValue(), "3")
  })
}

test("form reset reports the first reset control even when the user clicks another one", async t => {
  const { page, origin } = await open(t, "socket")
  const connecting = page.waitForEvent("websocket")
  await connected(page, origin)
  const socket = await connecting
  const site = "_unused_site=&site=Lake"
  // Each temporary form uses an unregistered, read-only probe event.
  // The browser must raise the actual reset followed by an input event.
  const cases = [
    ['<input type="reset" name="undo" value="omit">', "undo", site],
    ['<button type="reset" disabled name="undo" value="first">First</button>', "undo", "undo=first&" + site],
    ['<fieldset disabled><button type="reset" name="undo" value="first">First</button></fieldset>', "undo", site],
    ['<button type="reset">First</button>', "undefined", site],
    ['<button type="reset" phx-change="own">First</button>', "undefined", ""],
  ]
  for (const [html, target, value] of cases) {
    const event = html.includes("phx-change") ? "own" : "probe"
    const request = socket.waitForEvent("framesent", {
      predicate: frame => JSON.parse(frame.payload)[4]?.event === event,
    })
    await page.evaluate(html => {
      const form = document.createElement("form")
      form.setAttribute("phx-change", "probe")
      form.innerHTML = html + '<input name="site" value="Lake"><button type="reset" name="later">Second</button>'
      document.getElementById("entry").after(form)
      form.lastElementChild.click()
    }, html)
    const message = JSON.parse((await request).payload)[4]
    assert.deepEqual(message.meta, { _target: target })
    assert.equal(message.value, value)
  }
})

test("native survey details submit validation and return to the sticky summary", async t => {
  const { page, origin, sent } = await open(t, "socket", { javaScriptEnabled: false })
  await page.goto(origin + "/survey/sticky")
  await link(page, "Summary").click()
  const url = page.url()
  assert.equal(await page.locator("#survey-notes [role=alert]").count(), 0)
  await page.getByLabel("Site", { exact: true }).fill("North & <south>")
  await button(page, "Save details").click()
  await page.locator("#report-title").waitFor()
  assert.equal(page.url(), url)
  const recorder = page.getByLabel("Recorder", { exact: true })
  assert.equal(await recorder.getAttribute("aria-invalid"), "true")
  assert.equal(await page.locator("#survey-notes [role=alert]").innerText(), "Enter the recorder’s name.")
  await recorder.fill("Mara")
  await button(page, "Save details").click()
  await page.getByText("Saved North & <south> · Mara", { exact: true }).waitFor()
  assert.equal(page.url(), url)
  await button(page, "Rain").click()
  assert.equal(await page.locator("#survey-status").innerText(), "Saved North & <south> · Mara")
  assert.equal(await page.locator("#survey-notes south, #survey-notes script").count(), 0)
  assert.equal(sent.length, 0)
})

for (const mode of ["socket", "polling"]) {
  test("survey details show only edited errors and save independently of weather over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, { viewport: { width: 372, height: 820 } })
    await connected(page, origin + "/survey")
    await page.locator("#weather[data-linked]").waitFor()
    const site = page.getByLabel("Site", { exact: true })
    const recorder = page.getByLabel("Recorder", { exact: true })
    const save = button(page, "Save details")
    const weather = await page.locator("#weather").elementHandle()
    await site.fill(" ")
    await page.locator("#f-survey-site--errors").waitFor()
    assert.equal(await page.locator("#survey-notes [role=alert]").count(), 1)
    assert.equal(await recorder.getAttribute("aria-invalid"), null)
    if (mode === "socket") {
      const event = sent.find(frame => frame[4].event === "check-notes")
      assert.equal(event[4].meta._target, "survey[site]")
      const fields = new URLSearchParams(event[4].value)
      assert.ok(fields.has("survey[_unused_recorder]"))
      assert.ok(!fields.has("survey[_unused_site]"))
      const reply = received.find(frame => frame[2] === event[2] && frame[1] === event[1])[4].response
      assert.deepEqual(Object.keys(reply.diff.c), ["2"])
    }
    await site.fill("Tide pools")
    await page.locator("#f-survey-site--errors").waitFor({ state: "detached" })
    await save.click()
    await page.locator("#f-survey-recorder--errors").waitFor()
    assert.equal(await recorder.getAttribute("aria-describedby"), "f-survey-recorder--errors")
    await recorder.fill("Lea")
    await page.locator("#f-survey-recorder--errors").waitFor({ state: "detached" })
    await save.click()
    await page.getByText("Saved Tide pools · Lea", { exact: true }).waitFor()
    assert.equal(await weather.evaluate(el => el === document.getElementById("weather")), true)
    assert.equal(await page.locator('#weather input[name="revision"]').inputValue(), "0")
    await button(page, "Clear").click()
    await page.locator('#weather [aria-pressed="true"][value="Clear"]').waitFor()
    assert.equal(await page.locator('#survey-notes input[name="notes_revision"]').inputValue(), "1")
    await page.reload()
    await page.locator("#weather[data-linked]").waitFor()
    assert.equal(await page.locator("#survey-status").innerText(), "Saved Tide pools · Lea")
    assert.equal(await site.inputValue(), "Tide pools")
    assert.equal(await recorder.inputValue(), "Lea")
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })
}

test("a stock form push can override the survey target with a literal path", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await connected(page, origin + "/survey")
  await page.locator("#weather[data-linked]").waitFor()
  await page.locator("#survey-notes").evaluate(form => {
    form.setAttribute("phx-change", JSON.stringify([
      ["push", { event: "check-notes", value: { _target: ["survey", "site"] } }],
    ]))
  })
  const site = page.getByLabel("Site", { exact: true })
  await site.fill(" ")
  await page.locator("#f-survey-site--errors").waitFor()
  const change = sent.find(frame => frame[4]?.event === "check-notes")[4]
  assert.deepEqual(change.meta._target, ["survey", "site"])
  const fields = new URLSearchParams(change.value)
  assert.equal(fields.get("survey[site]"), " ")
  assert.equal(fields.has("_target"), false)
  assert.equal(fields.has("survey[_unused_recorder]"), true)
  assert.equal(await page.locator("#survey-notes [role=alert]").count(), 1)
  assert.equal(await page.locator('#survey-notes input[name="notes_revision"]').inputValue(), "0")
  await site.fill("Creek")
  await page.locator("#f-survey-site--errors").waitFor({ state: "detached" })
  await page.getByLabel("Recorder", { exact: true }).fill("Robin")
  await button(page, "Save details").click()
  await page.getByText("Saved Creek · Robin", { exact: true }).waitFor()
  assert.equal(sent.filter(frame => frame[4]?.event === "save-notes").length, 1)
})

test("a lost survey details reply reconnects without a duplicate save or a stale observer", async t => {
  const { page, origin, sent } = await open(t, "socket")
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        this.addEventListener("message", event => {
          const [, , topic, , packet] = JSON.parse(event.data)
          const details = packet?.response?.diff?.c?.["2"]?.["0"]
          if (topic.startsWith("lv:weather-") && details?.includes("Saved Beach") && !window.detailsDropped) {
            window.detailsDropped = true
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  })
  await connected(page, origin + "/survey")
  await page.locator("#weather[data-linked]").waitFor()
  const observer = await page.context().newPage()
  await observer.goto(origin + await link(page, "Open observer in a new tab").getAttribute("href"))
  await page.getByLabel("Site", { exact: true }).fill("Beach")
  await page.getByLabel("Recorder", { exact: true }).fill("Jo")
  await button(page, "Save details").click()
  await page.getByText("Saved Beach · Jo", { exact: true }).waitFor()
  await page.locator("#weather[data-linked]").waitFor()
  assert.equal(await page.evaluate(() => window.detailsDropped), true)
  assert.equal(sent.filter(frame => frame[4].event === "save-notes").length, 1)
  assert.ok(sent.filter(frame => frame[3] === "phx_join" && frame[2].startsWith("lv:weather-")).length >= 2)
  assert.equal(await page.locator('#survey-notes input[name="notes_revision"]').inputValue(), "1")
  await button(observer, "Rain").click()
  await page.locator('#weather [aria-pressed="true"][value="Rain"]').waitFor()
  assert.equal(await page.locator("#survey-status").innerText(), "Saved Beach · Jo")
})

test("automatic import handles split UTF-8 and commits no files when a later entry is invalid", async t => {
  const { page, origin, binary } = await open(t, "auto")
  await connected(page, origin)
  const input = page.locator("#sightings")
  const completed = page.locator('#sightings[data-phx-done-refs*=","]')
  const split = " ".repeat(1023) + "雪鵜\r\nTern"
  await input.setInputFiles([listFile(split, "birds.txt"), listFile([65, 10, 255], "invalid.txt")])
  await completed.waitFor()
  await button(page, "Import").click()
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.deepEqual(await rows(page), first)
  assert.equal(binary.length, 3)
  await input.setInputFiles([listFile(split, "retry.txt"), listFile("Gull", "last.txt")])
  await completed.waitFor()
  assert.deepEqual(await rows(page), first)
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "雪鵜" }).waitFor()
  assert.deepEqual(await rows(page), ["雪鵜", "Tern", "Gull", ...first])
  assert.equal(binary.length, 6)
})

async function captureDisconnect(page) {
  await page.addInitScript(() => {
    const NativeSocket = window.WebSocket
    window.WebSocket = class extends NativeSocket {
      constructor(...args) {
        super(...args)
        window.disconnect = () => this.close()
      }
    }
  })
}

async function importedSummary(page, origin) {
  const start = await page.request.get(origin)
  const url = start.url()
  const csrf = (await start.text()).match(/name="_csrf_token" value="([a-f0-9]+)"/)?.[1]
  assert.ok(csrf)
  const extra = Array.from({ length: 17 }, (_, i) => i ? "Species " + (20 - i) : "A & <report>")
  const response = await page.request.post(url + "/import", {
    multipart: {
      _csrf_token: csrf, next: "4",
      sightings: { name: "field.txt", mimeType: "text/plain", buffer: Buffer.from(extra.join("\n")) },
    },
    maxRedirects: 0,
  })
  assert.equal(response.status(), 303)
  return { url, extra }
}

for (const mode of ["socket", "polling"]) {
  test("the local section picker contains focus and navigates a long review over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, {
      viewport: { width: 360, height: 740 },
      reducedMotion: mode === "polling" ? "reduce" : "no-preference",
    })
    const { url } = await importedSummary(page, origin)
    if (mode === "socket") await captureDisconnect(page)
    await page.goto(url + "/summary")
    const openPicker = button(page, "Jump to section")
    await openPicker.waitFor()
    const toolbar = page.locator("#review-shortcuts > #portal-review-jump")
    assert.equal(await toolbar.count(), 1)
    assert.equal(await page.locator("[data-phx-main] template#review-jump").count(), 1)
    assert.equal(await page.locator("[data-phx-main] #section-trigger").count(), 0)
    assert.equal(await toolbar.getAttribute("data-phx-teleported-src"), "review-jump")
    const sends = () => sent.filter(frame => frame[3] === "event").length
    const before = sends()
    const picker = page.getByRole("dialog", { name: "Jump to a section" })
    const firstControl = picker.locator("#section-buttons > button:first-of-type:focus")
    const cancel = picker.locator("form button:focus")
    // A portal can command its own dialog without triggering global listeners.
    await page.locator("#section-dialog").evaluate(node => {
      window.sectionEvents = { local: [], bubbled: [] }
      for (const event of ["field:open", "field:close"]) {
        node.addEventListener(event, e => window.sectionEvents.local.push([event, e.detail.dispatcher.textContent]))
        window.addEventListener(event, () => window.sectionEvents.bubbled.push(event))
      }
    })
    // Record a short-lived client-side transition even on a busy runner.
    const motion = await page.locator("#section-buttons").evaluateHandle(node => {
      const observed = { started: false }
      const watch = new MutationObserver(changes => {
        if (node.classList.contains("sections-enter") || changes.some(c => c.oldValue?.includes("sections-enter"))) {
          observed.started = true
          watch.disconnect()
        }
      })
      watch.observe(node, { attributes: true, attributeOldValue: true, attributeFilter: ["class"] })
      return observed
    })
    await openPicker.click()
    await firstControl.waitFor()
    assert.equal(await picker.evaluate(node => node.matches(":modal")), true)
    await page.keyboard.press("Shift+Tab")
    await cancel.waitFor()
    await page.keyboard.press("Tab")
    await firstControl.waitFor()
    await page.keyboard.press("Escape")
    await page.locator("#section-trigger:focus").waitFor()
    await openPicker.click()
    await button(page, "Cancel").click()
    await page.locator("#section-trigger:focus").waitFor()
    await openPicker.click()
    await button(page, "Species counts").click()
    await page.locator("#count-heading:focus").waitFor()
    assert.equal(await picker.count(), 0)
    assert.equal(sends(), before)
    assert.deepEqual(await page.evaluate(() => window.sectionEvents), {
      local: [
        ["field:open", "Jump to section"], ["field:open", "Jump to section"],
        ["field:open", "Jump to section"], ["field:close", "Species counts"],
      ],
      bubbled: [],
    })
    await page.waitForFunction(observed => observed.started, motion)
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    if (mode === "socket") {
      await openPicker.click()
      await firstControl.waitFor()
      await interrupt(page, received, 1)
      await page.locator("[data-phx-main].phx-connected #section-dialog:not([open])").waitFor({ state: "attached" })
      await openPicker.click()
      await button(page, "Review sightings").click()
      await page.locator("#review-title:focus").waitFor()
    }

    // Events from the layout still go to the owning review component.
    const firstItem = page.locator("#queue > li").first()
    const id = await firstItem.getAttribute("id")
    await firstItem.getByRole("button", { name: "Hide" }).click()
    await page.locator("#" + id).waitFor({ state: "detached" })
    const start = sent.length
    await toolbar.getByRole("button", { name: "Show first sighting" }).click()
    await page.locator("#queue > #" + id + ":first-child").waitFor()
    if (mode === "socket") {
      const delivered = sent.slice(start).find(frame => frame[4].event === "review-first")
      assert.ok(Number.isInteger(delivered[4].cid))
      assert.equal(delivered[4].type, "hook")
      assert.deepEqual(delivered[4].value, [])
    }
    await button(page, "Back to sightings").click()
    await page.locator("[data-phx-main].phx-connected #status[data-count]").waitFor()
    await toolbar.waitFor({ state: "detached" })
    await link(page, "Summary").click()
    await openPicker.waitFor()
    assert.equal(await toolbar.count(), 1)
  })
}

for (const mode of ["native", "socket", "polling"]) {
  test("large counts page and restore a bounded species window over " + mode, async t => {
    const { page, origin, sent, received } = await open(t, mode, {
      javaScriptEnabled: mode !== "native", viewport: { width: 385, height: 780 },
    })
    const { url, extra } = await importedSummary(page, origin)
    if (mode === "socket") await captureDisconnect(page)
    await page.goto(url + "/summary")
    if (mode !== "native") await page.locator("[data-phx-main].phx-connected #summary").waitFor()
    await link(page, "Species counts").click()
    await button(page, "Count species").click()
    const list = page.locator("#species-list > li")
    const earlier = button(page, "Previous species")
    const later = button(page, "Next species")
    async function check(start, end) {
      await page.waitForFunction(expected => document.querySelector("#species-range")?.textContent.trim() === expected,
        "Species " + start + "–" + end + " of 20")
      assert.equal(await list.count(), end + 1 - start)
      assert.equal(await earlier.isDisabled(), start === 1)
      assert.equal(await later.isDisabled(), end === 20)
      const names = extra.concat(first)
      assert.deepEqual(await list.locator("span").allTextContents(), names.slice(start - 1, end))
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    }
    await check(1, 6)
    assert.equal(await list.locator("report").count(), 0)
    await later.click()
    await check(7, 12)
    await earlier.click()
    await check(1, 6)
    if (mode === "native") {
      assert.equal(await page.locator("script, #section-dialog, #section-trigger").count(), 0)
      return
    }

    const pane = page.locator('[data-live-key="groups"]')
    // Rejoining can restore a different scroll position. A write of
    // scrollTop = 0 at the top fires no event. Expose the pane and start
    // inside the list so the stock hook observes a real change of direction.
    const scroll = async (end = true) => {
      await pane.scrollIntoViewIfNeeded()
      await pane.evaluate(async (node, end) => {
        const max = node.scrollHeight - node.clientHeight
        if (max <= 0) throw new Error("The species pane is not scrollable")
        node.scrollTop = Math.round(max / 2)
        await new Promise(resolve => requestAnimationFrame(resolve))
        node.scrollTop = end ? max : 0
      }, end)
    }
    const firstAnchor = await list.last().elementHandle()
    await scroll()
    await check(1, 12)
    assert.ok(await firstAnchor.evaluate(el => el.isConnected))
    if (mode === "socket") {
      const event = sent.find(f => f[4]?.event === "later-species")
      assert.equal(event[4].type, "js")
      assert.equal(event[4].cid, Number(await pane.getAttribute("data-phx-component")))
      assert.deepEqual(event[4].value, { id: "species-list-a1-r5" })
      const diff = received.find(f => f[1] === event[1] && f[3] === "phx_reply")[4].response.diff
      const stream = diff.c[event[4].cid]["0"]["0"].stream
      assert.equal(stream[1].length, 6)
      assert.deepEqual(stream[1][0], ["species-list-a1-r6", -1, -12, false])
    }
    await scroll()
    await check(7, 18)
    assert.equal(await firstAnchor.evaluate(el => el.isConnected), false)
    if (mode === "socket") {
      await interrupt(page, received, 1)
      await page.locator("[data-phx-main].phx-connected #summary").waitFor()
      await check(7, 18)
      // Exercise a page restored at the top. While #summary is visible
      // LiveSocket treats upward motion as a reset to the first page.
      await page.evaluate(() => window.scrollTo(0, 0))
    }
    const mark = sent.length
    await scroll(false)
    await check(1, 12)
    if (mode === "socket") {
      const edge = sent.slice(mark).find(f => f[4]?.event === "earlier-species")
      assert.equal(edge?.[4].type, "js")
      assert.equal(edge[4].cid, Number(await pane.getAttribute("data-phx-component")))
      assert.deepEqual(edge[4].value, { id: "species-list-a1-r6" })
    }
    await scroll()
    await check(7, 18)
    await scroll()
    await check(9, 20)
    await earlier.click()
    await check(3, 8)
    await earlier.click()
    await check(1, 2)
    await later.click()
    await check(3, 8)
    const currentList = await page.locator("#species-list").elementHandle()
    await button(page, "Count species").click()
    await page.locator("#species-list-a2-r0").waitFor()
    await check(1, 6)
    assert.ok(await currentList.evaluate(el => el.isConnected))
    if (mode === "socket") {
      const refresh = sent.filter(f => f[4]?.event === "count-species").at(-1)
      const pending = received.find(f => f[1] === refresh[1] && f[3] === "phx_reply")
      const diff = pending[4].response.diff
      assert.deepEqual(Object.keys(diff.c), [String(refresh[4].cid)])
      assert.ok(JSON.stringify(diff).includes("Counting species"))
    }
  })
}

test("an application uploader stages a verified PUT before final browser acknowledgement", async t => {
  const { page, origin, sent, received, binary } = await open(t, "external")
  await connected(page, origin)
  const input = page.locator("#sightings")
  const put = page.waitForEvent("request", request => request.method() === "PUT")
  const upload = page.waitForResponse(response => response.request().method() === "PUT")
  const invalid = []
  await page.route("**/upload", async route => {
    const request = route.request()
    const headers = request.headers()
    const post = async (token, data) => {
      const reply = await page.request.put(request.url(), {
        headers: {
          "x-csrf-token": token, "x-upload-permit": headers["x-upload-permit"],
          "x-upload-entry": headers["x-upload-entry"], "content-type": headers["content-type"],
        },
        data,
      })
      invalid.push(reply.status())
    }
    await post("bad", request.postDataBuffer())
    await post(headers["x-csrf-token"], Buffer.from("x"))
    await route.continue()
  }, { times: 1 })
  await input.setInputFiles(listFile("Čáp\nKite", "first.txt"))
  const request = await put
  assert.equal((await upload).status(), 204)
  assert.deepEqual(invalid, [403, 409])
  const permit = request.headers()["x-upload-permit"]
  assert.equal(permit.length, 64)
  assert.equal(request.url(), page.url() + "/upload")
  assert.ok(!(await page.content()).includes(permit))
  await page.locator('#sightings:not([data-phx-done-refs=""])').waitFor()
  const repeated = await page.request.fetch(request)
  assert.equal(repeated.status(), 409)
  await input.setInputFiles(listFile("Heron", "next.txt"))
  await page.locator('#sightings[data-phx-done-refs*=","]').waitFor()
  assert.deepEqual(await rows(page), first)
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "Čáp" }).waitFor()
  assert.deepEqual(await rows(page), ["Čáp", "Kite", "Heron", ...first])
  assert.equal(binary.length, 0)
  assert.equal(sent.filter(frame => frame[2]?.startsWith("lvu:")).length, 0)
  const grants = received.filter(frame => frame[4]?.response?.entries)
  assert.equal(grants.length, 2)
  assert.equal(Object.values(grants[0][4].response.entries)[0].uploader, "FieldLog")
  assert.equal(sent.filter(frame => frame[3] === "progress" && frame[4].progress === 100).length, 2)
})

test("the external uploader stages one batch in order and retries an explicit busy refusal only once", async t => {
  const { page, origin, sent } = await open(t, "external")
  await connected(page, origin)
  const input = page.locator("#sightings")
  const attempts = [], priorProgress = []
  const progress = () => sent.filter(frame => frame[3] === "progress")
  const busy = route => route.fulfill({ status: 503, headers: { "Retry-After": "1" } })
  let refusing = false
  await page.route("**/upload", async route => {
    attempts.push(route.request().headers()["x-upload-entry"])
    if (attempts.length === 1 || refusing) return busy(route)
    priorProgress.push(progress().length)
    await route.continue()
  })
  await input.setInputFiles([listFile("Kestrel", "a.txt"), listFile("Merlin", "b.txt")])
  await page.locator('#sightings[data-phx-done-refs*=","]').waitFor()
  assert.deepEqual(priorProgress, [0, 0])
  assert.equal(attempts.length, 3)
  assert.equal(attempts[0], attempts[1])
  assert.notEqual(attempts[1], attempts[2])
  assert.equal(progress().filter(frame => frame[4].progress === 100).length, 2)
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "Kestrel" }).waitFor()
  assert.deepEqual(await rows(page), ["Kestrel", "Merlin", ...first])
  refusing = true
  await input.setInputFiles(listFile("Unavailable"))
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.equal(attempts.length, 5)
  assert.equal(attempts[3], attempts[4])
  const failure = progress().at(-1)[4]
  assert.equal(failure.entry_ref, attempts[4])
  assert.deepEqual(failure.progress, { error: "rejected" })
  assert.equal(await page.locator("#import-note").innerText(), "Storage unavailable. Choose the files again.")
  assert.equal(await input.getAttribute("data-phx-active-refs"), "")
  assert.deepEqual(await rows(page), ["Kestrel", "Merlin", ...first])
})

test("an application uploader ignores a cancelled reservation and rejects an invalid group", async t => {
  const { page, origin } = await open(t, "external")
  await connected(page, origin)
  const input = page.locator("#sightings")
  const held = Promise.withResolvers()
  await page.route("**/upload", route => { held.resolve(route) }, { times: 1 })
  const staging = page.waitForRequest(r => r.method() === "PUT")
  await input.setInputFiles(listFile("Cancelled"))
  await staging
  const route = await held.promise
  await button(page, "Cancel upload").click()
  await page.locator('#sightings[data-phx-active-refs=""]').waitFor()
  const response = page.waitForResponse(r => r.request() === route.request())
  await route.continue()
  assert.equal((await response).status(), 409)
  await input.setInputFiles([listFile("Valid", "a.txt"), listFile("x".repeat(241), "b.txt")])
  await page.locator('#sightings[data-phx-done-refs*=","]').waitFor()
  await button(page, "Import").click()
  await page.locator('#sightings[aria-invalid="true"]').waitFor()
  assert.deepEqual(await rows(page), first)
  await input.setInputFiles(listFile("Recovered"))
  await page.locator('#sightings:not([data-phx-done-refs=""])').waitFor()
  await button(page, "Import").click()
  await page.getByRole("heading", { name: "Recovered" }).waitFor()
  assert.deepEqual(await rows(page), ["Recovered", ...first])
})

test("an application uploader preserves the script-free multipart path and requires opt-in", async t => {
  const { page, origin } = await open(t, "external", { javaScriptEnabled: false })
  await page.goto(origin)
  await page.locator("#sightings").setInputFiles(listFile("Tern"))
  await button(page, "Import").click()
  assert.deepEqual(await rows(page), ["Tern", ...first])
  const normal = await open(t, "socket")
  assert.equal((await normal.page.request.get(normal.origin + "/external.js")).status(), 404)
})

censusCases({ open, button, interrupt, captureDisconnect })
competingPosts({ open, button, rows, first })
bookmarkCases({ open, link, button, rows, first })
closeCases({ open, link, button, rows, first })
outlineCases({ open, link, button, rows, first, interrupt, captureDisconnect })
