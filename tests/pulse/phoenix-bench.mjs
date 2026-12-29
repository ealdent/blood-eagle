// Run one real stock LiveSocket. Time the click through the resulting DOM
// change, independently measuring the bytes charged to mount and to the edit.
import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import { basename } from "node:path"
import { cpus } from "node:os"
import { board, root } from "./phoenix-fixture.mjs"

const samples = Number(process.argv[3] ?? 100)
if (!Number.isSafeInteger(samples) || samples < 1) throw new Error("Expected positive sample count")
const summary = process.argv[4] === "--summary"
const guide = process.argv[4] === "--guide"
const species = process.argv[4] === "--species"
const regroup = species || process.argv[4] === "--regroup"
const reorder = process.argv[4] === "--reorder"
const collapse = process.argv[4] === "--collapse"
const outline = regroup || reorder || collapse || process.argv[4] === "--index"
if (process.argv[4] && !summary && !guide && !outline) throw new Error("Expected --guide, --index, --regroup, --species, --reorder, --collapse, --summary or no fourth argument")
const warmup = 10
const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim()
const checkout = { revision: git("rev-parse", "HEAD"), modified: Boolean(git("status", "--porcelain")) }

async function toggle({ samples, warmup, summary, outline, regroup, reorder, collapse, count: rows }) {
  const target = collapse ? "#verb-unmarked" : reorder ? "#order-unmarked" : regroup ? "#verb-index" : outline ? "#verb-bird-1" :
    summary ? '#queue-bird-1 [name="mark"]' : '[data-live-key="bird-1"] .pulse-mark'
  const sightings = () => [...document.querySelectorAll('[data-live-key^="bird-"]')]
  const members = () => [...document.querySelectorAll('[data-live-key="unmarked"] > [data-live-key]')]
    .map(el => el.dataset.liveKey)
  const initial = (reorder || collapse) && members()
  if (initial && initial.length !== rows - 1) throw new Error("Expected one marked sighting outside this group")
  const ids = (regroup || initial) && new Map(sightings().map(el => [el.dataset.liveKey, el.dataset.phxComponent]))
  if (ids && (ids.size !== rows || new Set(ids.values()).size !== rows || ids.has(undefined) || [...ids.values()].some(v => !v))) {
    throw new Error("Missing initial sighting or duplicate component")
  }
  // IDs remain unavailable after removal, even to another row on a later reopen.
  const seen = collapse && new Set(ids.values())
  const state = mark => (summary || outline) ? mark.value : mark.dataset.starred
  const count = () => Number(document.querySelector("#summary-stars").textContent)
  const latencies = []
  for (let i = -warmup; i < samples; i++) {
    const mark = document.querySelector(target)
    const before = state(mark)
    const expected = summary && count() + (before.startsWith("unstar:") ? -1 : 1)
    const start = performance.now()
    await new Promise((resolve, reject) => {
      const observer = new MutationObserver(() => {
        const after = document.querySelector(target)
        if (after && !after.hasAttribute("data-phx-ref-src") && state(after) !== before &&
          (!outline || !after.form.hasAttribute("data-phx-ref-src")) &&
          (!summary || (!after.form.hasAttribute("data-phx-ref-src") && count() === expected))) {
          observer.disconnect()
          clearTimeout(timer)
          resolve()
        }
      })
      const timer = setTimeout(() => { observer.disconnect(); reject(new Error("Missing stock update")) }, 10000)
      observer.observe(document.querySelector("main"), { subtree: true, childList: true, attributes: true })
      mark.click()
    })
    if (i >= 0) latencies.push(performance.now() - start)
    // Check the resulting order and identities outside the timed interval.
    // Opening a collapsed group mounts fresh children under the same group.
    if (ids) {
      const active = sightings()
      const groups = [...document.querySelectorAll(".index-group")].map(el => el.dataset.group)
      if (initial) {
        const current = members()
        const desired = before === "fold" ? [] : before === "reverse-group" ? [...initial].reverse() : initial
        if (current.length !== desired.length || current.some((key, i) => key !== desired[i])) {
          throw new Error("Wrong order in the updated group")
        }
      }
      if (collapse) {
        const outside = document.querySelector('[data-live-key="marked"] > [data-live-key]')
        if (!outside || ids.get(outside.dataset.liveKey) !== outside.dataset.phxComponent) {
          throw new Error("The other group's child changed")
        }
        if (before === "open") {
          for (const el of active) {
            const { liveKey, phxComponent } = el.dataset
            if (el === outside) continue
            if (seen.has(phxComponent)) throw new Error("Reused a retired sighting ID")
            seen.add(phxComponent)
            ids.set(liveKey, phxComponent)
          }
        }
      }
      const visible = before === "fold" ? 1 : rows
      const expected = before === "names" ? Array.from({ length: rows }, (_, i) => "species-" + i) : ["marked", "unmarked"]
      if (groups.length !== expected.length || groups.some((id, i) => expected[i] !== id) ||
          active.length !== visible || new Set(active.map(el => el.dataset.liveKey)).size !== visible ||
          new Set(active.map(el => el.dataset.phxComponent)).size !== visible ||
          active.some(el => !el.dataset.phxComponent || ids.get(el.dataset.liveKey) !== el.dataset.phxComponent)) {
        throw new Error("Lost a sighting or component identity during group update")
      }
    }
  }
  return latencies
}

// A query returns a busy reply, then a separate asynchronous child diff.
// Wait for the complete row order and the child to settle after each submit.
async function search({ samples, warmup, count }) {
  const keys = Array.from(document.querySelectorAll('[data-live-key^="bird-"]'), node => node.dataset.liveKey)
  if (keys.length !== count) throw new Error("Missing saved sightings")
  const latencies = []
  for (let i = -warmup; i < samples; i++) {
    const reverse = i % 2 !== 0
    const expected = (reverse ? keys.toReversed() : keys).slice(0, 8).map(key => "guide-list-" + key)
    const order = document.getElementById("guide-order")
    order.value = reverse ? "reverse" : "log"
    const start = performance.now()
    await new Promise((resolve, reject) => {
      const observer = new MutationObserver(() => {
        const form = document.getElementById("guide-form")
        if (form?.getAttribute("aria-busy") !== "false" || form.hasAttribute("data-phx-ref-src")) return
        const rows = document.querySelectorAll("#guide-list > li")
        if (rows.length !== expected.length || !expected.every((id, i) => id === rows[i].id)) return
        observer.disconnect()
        clearTimeout(timer)
        resolve()
      })
      const timer = setTimeout(() => { observer.disconnect(); reject(new Error("Missing search rows")) }, 10000)
      observer.observe(document.querySelector("main"), { subtree: true, childList: true, attributes: true })
      order.form.requestSubmit()
    })
    if (i >= 0) latencies.push(performance.now() - start)
  }
  return latencies
}

async function measure(browser, origin, count) {
  const context = await browser.newContext()
  try {
    const page = await context.newPage()
    const session = await context.request.get(guide ? origin + "/survey/guide" : origin)
    assert.equal(session.status(), 200)
    const url = session.url()
    const csrf = (await session.text()).match(/name="csrf-token" content="([0-9a-f]+)"/)?.[1]
    assert.ok(csrf)
    for (let i = 4; i <= count; i++) {
      const saved = await context.request.post(url, {
        form: { _csrf_token: csrf, action: "record", next: String(i), species: "Species " + i }, maxRedirects: 0,
      })
      assert.equal(saved.status(), 303)
    }
    if (species) {
      // Establish one group per species through ordinary HTTP before the
      // measured document or socket exists. Read the current revision.
      const index = await context.request.get(url + "/index")
      assert.equal(index.status(), 200)
      const revision = (await index.text()).match(/name="source" value="([0-9]+)"/)?.[1]
      assert.ok(revision)
      const grouped = await context.request.post(url + "/index", {
        form: { _csrf_token: csrf, source: revision, node: "index", action: "names" }, maxRedirects: 0,
      })
      assert.equal(grouped.status(), 303)
    }
    const joins = [], changes = [], targets = [], results = []
    const mount = { requests: 0, request_bytes: 0, replies: 0, reply_bytes: 0 }
    let mounting = true
    let fields = 0
    let retainedHTML = 0
    page.on("websocket", socket => {
      socket.on("framesent", ({ payload }) => {
        if (!mounting) return
        const [, , topic] = JSON.parse(String(payload))
        if (!topic.startsWith("lv:")) return
        mount.requests++
        mount.request_bytes += Buffer.byteLength(payload)
      })
      socket.on("framereceived", ({ payload }) => {
        const [, , topic, name, packet] = JSON.parse(String(payload))
        if (guide && topic.startsWith("lv:weather-") && name === "diff") {
          results.push(Buffer.byteLength(payload))
        }
        if (!topic.startsWith("lv:") || name !== "phx_reply") return
        const bytes = Buffer.byteLength(payload)
        if (mounting) {
          mount.replies++
          mount.reply_bytes += bytes
        }
        if (packet.response?.rendered) {
          joins.push(bytes)
          // A structured component keeps one escaped body and a pair of
          // byte offsets per substitution in its server-side projection.
          const cells = packet.response.rendered.c
          for (const component of Object.values(cells)) {
            const anchor = typeof component.s === "number" ? cells[component.s] : null
            const value = { ...anchor?.[2], ...component[2] }
            if (!Array.isArray(value.s) || typeof value[0] !== "string") continue
            fields += value.s.length - 1
            for (const fragment of value.s) retainedHTML += Buffer.byteLength(fragment)
            for (let i = 0; i < value.s.length - 1; i++) {
              const field = value[i]
              if (typeof field === "string") {
                retainedHTML += Buffer.byteLength(field)
                continue
              }
              // A keyed field shares one set of literal fragments on
              // the wire. The server retains each complete sealed row.
              assert.ok(Array.isArray(field.s) && Number.isInteger(field.k?.kc))
              const staticBytes = field.s.reduce((sum, part) => sum + Buffer.byteLength(part), 0)
              for (let row = 0; row < field.k.kc; row++) {
                retainedHTML += staticBytes
                fields += field.s.length // one row boundary plus its dynamic fields
                for (let k = 0; k < field.s.length - 1; k++) retainedHTML += Buffer.byteLength(field.k[row][k])
              }
            }
          }
        }
        if (packet.response?.diff?.c) {
          if (guide) assert.ok(topic.startsWith("lv:weather-"))
          changes.push(bytes)
          if (summary || outline) targets.push(Object.keys(packet.response.diff.c).length)
        }
      })
    })
    const doc = await page.goto(outline ? url + "/index" : summary ? url + "/summary" : url)
    if (outline) {
      await page.locator("[data-phx-main].phx-connected #field-index").waitFor()
      assert.equal(await page.locator(".index-entry").count(), count)
      if (species) assert.equal(await page.locator(".index-group").count(), count)
    } else if (summary) {
      const total = page.locator("[data-phx-main].phx-connected #summary-all")
      await total.waitFor()
      assert.equal(Number(await total.textContent()), count)
      assert.equal(await page.locator("#queue > li").count(), count)
    } else await page.locator('#status[data-count="' + count + '"]').waitFor()
    if (guide) await page.locator("#weather[data-linked]").waitFor()
    mounting = false
    assert.ok(mount.requests >= joins.length && mount.replies >= joins.length)
    const assets = await page.evaluate(() => performance.getEntriesByType("resource")
      .filter(entry => entry.initiatorType === "script")
      .map(({ name, decodedBodySize }) => ({ path: new URL(name).pathname, bytes: decodedBodySize })))
    const latency = await page.evaluate(guide ? search : toggle, { samples, warmup, summary, outline, regroup, reorder, collapse, count })
    assert.equal(joins.length, guide ? 2 : 1)
    if (guide) assert.equal(results.length, samples + warmup)
    assert.equal(changes.length, samples + warmup)
    if (summary) assert.ok(targets.every(count => count === 2), "Expected report and review changes together")
    if (regroup) {
      const star = species ? 0 : 1
      assert.ok(targets.every((size, i) => size === (i % 2 === star ? 3 : count + 1)), "Expected all new groups and the heading")
    } else if (collapse) assert.ok(targets.every((size, i) => size === (i % 2 ? count : 1)), "Expected one folded group or one group with remounted children")
    else if (reorder) assert.ok(targets.every(size => size === 1), "Expected just the reordered group")
    else if (outline) assert.ok(targets.every(count => count === 1), "Expected one addressed index leaf")
    const ordered = [...latency].sort((a, b) => a - b)
    const quantile = q => ordered[Math.ceil(samples * q) - 1]
    const patch = changes.slice(warmup)
    const pushes = results.slice(warmup)
    return {
      rows: count, samples, median_ms: quantile(.5), p95_ms: quantile(.95),
      mean_reply_bytes: patch.reduce((a, b) => a + b, 0) / samples,
      ...(guide && { mean_result_bytes: pushes.reduce((a, b) => a + b, 0) / samples }),
      projected_html_bytes: retainedHTML, projected_offset_pairs: fields,
      mount, first_document_bytes: (await doc.body()).length, join_bytes: joins.reduce((sum, size) => sum + size, 0), scripts: assets,
      raw: latency.map((ms, i) => ({
        ms, bytes: patch[i], ...(guide && { result_bytes: pushes[i] }),
        ...((regroup || reorder || collapse) && { components: targets[warmup + i] }),
      })),
    }
  } finally { await context.close() }
}

const { browser, origin, stop } = await board("socket")
try {
  const results = []
  for (const rows of [3, 40]) results.push(await measure(browser, origin, rows))
  console.log(JSON.stringify({
    ...(outline && { scenario: collapse ? "Collapse and remount one group of sightings" :
      reorder ? "Reverse and restore one group of sightings" :
      species ? "Open one group per species, then regroup by star and species" :
      regroup ? "Regroup the same sightings by species and star" :
      "Toggle one detail under the same recursively loaded group" }),
    ...(summary && { scenario: "Saved star in review and updated summary total" }),
    ...(guide && { scenario: "Search all saved sightings, alternating original and reverse order in the survey child" }),
    checkout, binary: basename(process.argv[2] ?? "phxboard"), browser: browser.version(), warmup,
    cpu: cpus()[0]?.model, driver: (guide ? "Synthetic form submit" : "Synthetic click") + " to patched DOM in Chromium using the released LiveSocket client. Response text excludes transport framing. Mount includes all LiveView requests and replies through hook readiness. The document, scripts and join-only response size are listed separately.",
    results,
  }, null, 2))
} finally { await stop() }
