// One same-origin page per process, each using the published Phoenix client.
import assert from "node:assert/strict"
import {fileURLToPath} from "node:url"
import {chromium} from "playwright-core"

const script = fileURLToPath(new URL("./node_modules/phoenix/priv/static/phoenix.js", import.meta.url))
const errors = []
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})

async function join(port, name, poll, delivery) {
  const page = await browser.newPage()
  page.on("pageerror", error => errors.push(error.message))
  await page.goto("http://127.0.0.1:" + port + "/health")
  await page.addScriptTag({path: script})
  await page.evaluate(async ({name, poll, delivery}) => {
    const socket = new Phoenix.Socket("/socket", {
      params: {name}, timeout: 10000, transport: poll ? Phoenix.LongPoll : WebSocket,
    })
    const channel = socket.channel("room:books", {delivery})
    const presence = new Phoenix.Presence(channel)
    const events = []
    for (const event of ["message", "addressed", "typing", "chapter_end", "recommend", "unread"]) {
      channel.on(event, data => {
        const payload = data instanceof ArrayBuffer ? [...new Uint8Array(data)] : data
        events.push([event, payload])
      })
    }
    const reply = push => new Promise((resolve, reject) => push
      .receive("ok", resolve)
      .receive("error", () => reject(new Error("push rejected")))
      .receive("timeout", () => reject(new Error("push timed out"))))
    socket.connect()
    await reply(channel.join())
    window.reader = {
      profiles: () => presence.list((name, group) => ({
        name, display: group.display, library: group.library,
      })).sort((left, right) => left.name.localeCompare(right.name)),
      names: () => presence.list(name => name).sort().join(","),
      devices: key => presence.list((name, group) => name === key ? group.metas : []).flat(),
      leave: () => reply(channel.leave()),
      events, channel, socket, reply,
      push: (event, value) => reply(channel.push(event, value)),
    }
  }, {name, poll, delivery})
  return page
}

async function drain(page, expected) {
  await page.waitForFunction(n => window.reader.events.length >= n, expected.length, {timeout: 10000})
  const events = await page.evaluate(() => window.reader.events.splice(0))
  assert.deepEqual(events, expected)
}

async function countMessages(ws, poll) {
  for (const page of [ws, poll]) {
    await page.evaluate(async () => {
      const r = window.reader
      await r.push("preferences", {delivery: "summary"})
      await r.reply(r.alerts.push("preferences", {delivery: "summary"}))
    })
  }
  // Only the receiving owner's panel sees the first recommendation.
  // The next two messages count independently in each socket's room.
  await poll.evaluate(() => window.reader.push("recommend_local", {book: 21}))
  await drain(poll, [["panel:recommendations", {count: 1}]])
  for (const count of [1, 2]) {
    const book = {book: count}
    await ws.evaluate(async data => {
      await window.reader.push("message", {body: "omitted from both totals"})
      await window.reader.push("recommend", data)
    }, book)
    await drain(ws, [["unread", {count}], ["panel:recommendations", {count}]])
    await drain(poll, [["unread", {count}], ["recommend", book], ["panel:recommendations", {count: count + 1}]])
  }
  // Reset one private rule on the WebSocket without changing the panel
  // or the independently accumulated channel on the LongPoll owner.
  await ws.evaluate(() => window.reader.push("preferences", {delivery: "summary"}))
  await poll.evaluate(() => window.reader.push("message", new Uint8Array([0, 2, 255]).buffer))
  await drain(ws, [["unread", {count: 1}]])
  await drain(poll, [["unread", {count: 3}]])
  await ws.evaluate(() => window.reader.push("preferences", {delivery: "private"}))
  await poll.evaluate(() => window.reader.push("preferences", {delivery: "muted"}))
  console.log("Outgoing room and panel counters stayed private across WebSocket and LongPoll owners.")
}

async function siblingDelivery(ws, poll) {
  for (const page of [ws, poll]) {
    await page.evaluate(async () => {
      const r = window.reader
      r.alerts = r.socket.channel("alerts:books")
      for (const name of ["recommend", "typing", "message", "presence_state", "presence_diff", "recommendations"]) {
        r.alerts.on(name, data => {
          const value = data instanceof ArrayBuffer ? [...new Uint8Array(data)] : data
          r.events.push(["panel:" + name, value])
        })
      }
      await r.reply(r.alerts.join())
    })
  }
  const book = {title: "New reading list 🦅"}
  await ws.evaluate(async data => {
    window.reader.channel.push("typing", {})
    await window.reader.push("recommend", data)
  }, book)
  await drain(ws, [["panel:recommend", book]])
  await drain(poll, [["typing", {}], ["panel:typing", {}],
    ["recommend", book], ["panel:recommend", book]])
  // A change on the poll reader's panel must leave its own room
  // membership and the sending WebSocket's panel untouched.
  await poll.evaluate(() => {
    const r = window.reader
    return r.reply(r.alerts.push("include_typing", {enabled: false}))
  })
  await ws.evaluate(async data => {
    window.reader.channel.push("typing", {})
    await window.reader.push("recommend", data)
  }, book)
  await drain(ws, [["panel:recommend", book]])
  await drain(poll, [["typing", {}], ["recommend", book], ["panel:recommend", book]])
  // Keep one recommendation on the poll owner's listener. The binary
  // recommendation that follows is a barrier for the remote WebSocket.
  const local = {title: "This branch"}
  await poll.evaluate(data => window.reader.push("recommend_local", data), local)
  await drain(poll, [["panel:recommend", local]])
  const bytes = [47, 0, 254, 255]
  await poll.evaluate(data => window.reader.push("recommend", Uint8Array.from(data).buffer), bytes)
  await drain(ws, [["recommend", bytes], ["panel:recommend", bytes]])
  await drain(poll, [["panel:recommend", bytes]])
  await countMessages(ws, poll)
  for (const page of [ws, poll]) {
    await page.evaluate(() => window.reader.reply(window.reader.alerts.leave()))
  }
  console.log("WebSocket and LongPoll kept sibling alerts while excluding only the recommending channel.")
}

// Both targets are on the second owner. A room on the same connection
// proves this was a channel exit, including for long-poll transports.
async function endChapter(sender, observer, closePoll) {
  const port = process.env.BLOOD_NODE_B
  const closed = await join(port, "short", closePoll, "once")
  const renewed = await join(port, "renew", !closePoll, "refresh")
  const targets = [closed, renewed]
  const everyone = [sender, observer, ...targets]
  await Promise.all(everyone.map(page => page.waitForFunction(
    () => window.reader.names() === "first,renew,second,short", undefined, {timeout: 10000})))
  const old = await sender.evaluate(() => window.reader.devices("renew")[0].phx_ref)
  await Promise.all(targets.map(page => page.evaluate(async () => {
    const {channel, socket, reply} = window.reader
    const transport = socket.conn
    const prior = channel.joinRef()
    const other = socket.channel("room:books:8")
    await reply(other.join())
    const unaffected = other.joinRef()
    let closes = 0
    let errors = 0
    channel.onClose(() => closes++)
    channel.onError(reason => {
      if (reason?.reason === "channel_crash") errors++
    })
    window.finished = () => closes === 1 && errors === 0 && channel.isClosed()
    window.renewed = () => closes === 0 && errors === 1 && channel.isJoined() && channel.joinRef() !== prior
    window.leaveOther = () => reply(other.leave())
    window.checkOther = async () => {
      await reply(other.push("sync", {}))
      return transport === socket.conn && other.isJoined() && other.joinRef() === unaffected
    }
  })))
  await sender.evaluate(() => window.reader.push("finish_chapter", {}))
  await Promise.all([
    closed.waitForFunction(() => window.finished(), undefined, {timeout: 10000}),
    renewed.waitForFunction(() => window.renewed(), undefined, {timeout: 10000}),
    drain(sender, [["chapter_end", {}]]),
    drain(observer, [["chapter_end", {}]]),
  ])
  const survivors = [sender, observer, renewed]
  await Promise.all(survivors.map(page => page.waitForFunction(previous => {
    const devices = window.reader.devices("renew")
    return window.reader.names() === "first,renew,second" &&
      devices.length === 1 && devices[0].phx_ref !== previous
  }, old, {timeout: 10000})))
  const current = await Promise.all(survivors.map(page => page.evaluate(() => window.reader.devices("renew")[0].phx_ref)))
  assert.equal(new Set(current).size, 1)

  const message = {body: "after chapter"}
  await sender.evaluate(message => window.reader.push("message", message), message)
  await Promise.all([
    drain(sender, [["message", message]]),
    drain(observer, [["addressed", {reader: "second", message}]]),
    drain(renewed, [["message", message]]),
  ])
  for (const page of targets) assert.equal(await page.evaluate(() => window.checkOther()), true)
  assert.equal(await closed.evaluate(() => window.finished() && !window.reader.events.length), true)
  assert.equal(await renewed.evaluate(() => window.renewed() && !window.reader.events.length), true)
  await renewed.evaluate(() => window.reader.leave())
  for (const page of targets) {
    await page.evaluate(() => window.leaveOther())
    await page.evaluate(() => window.reader.socket.disconnect())
    await page.close()
  }
  await Promise.all([sender, observer].map(page => page.waitForFunction(
    () => window.reader.names() === "first,second", undefined, {timeout: 10000})))
}

try {
  const a = await join(process.env.BLOOD_NODE_A, "first", false, "private")
  const b = await join(process.env.BLOOD_NODE_B, "second", true, "muted")
  await Promise.all([a, b].map(page => page.waitForFunction(
    () => window.reader.names() === "first,second", undefined, {timeout: 10000})))
  for (const [page, library] of [[a, "branch-1"], [b, "branch-2"]]) {
    const data = await page.evaluate(() => window.reader.profiles())
    assert.deepEqual(data, [
      {name: "first", display: "Reader first", library},
      {name: "second", display: "Reader second", library},
    ])
  }
  await siblingDelivery(a, b)
  await a.evaluate(() => window.reader.push("message", {body: "Shared"}))
  await a.evaluate(() => { window.reader.channel.push("typing", {}) })
  await drain(a, [["addressed", {reader: "first", message: {body: "Shared"}}]])
  await drain(b, [["typing", {}]])
  await a.evaluate(() => window.reader.push("preferences", {delivery: "normal"}))
  await b.evaluate(() => window.reader.push("preferences", {delivery: "private"}))
  const nested = {body: 'Return "quoted" 🦅', info: {tags: ["café", "line\nbreak"], page: 4.5, open: true}, note: null}
  await b.evaluate(value => window.reader.push("message", value), nested)
  await drain(a, [["message", nested]])
  await drain(b, [["addressed", {reader: "second", message: nested}]])
  await a.evaluate(() => window.reader.push("message", new Uint8Array([0, 2, 255]).buffer))
  await drain(a, [["message", [0, 2, 255]]])
  await drain(b, [["addressed", [0, 2, 255]]])
  // Two devices for the same public name are owned by separate nodes.
  // An update replaces one reference. Its departure must leave the other.
  const original = await a.evaluate(() => window.reader.devices("first")[0].phx_ref)
  const other = await join(process.env.BLOOD_NODE_B, "first", false, "normal")
  const readers = [a, b, other]
  await Promise.all(readers.map(page => page.waitForFunction(
    () => window.reader.devices("first").length === 2, undefined, {timeout: 10000})))
  const added = await a.evaluate(ref => window.reader.devices("first")
    .find(meta => meta.phx_ref !== ref).phx_ref, original)
  assert.match(added, /^2\./)
  await other.evaluate(() => window.reader.push("away", {}))
  await Promise.all(readers.map(page => page.waitForFunction(({original, added}) => {
    const devices = window.reader.devices("first")
    return devices.length === 2 && devices.some(meta => meta.phx_ref === original)
      && devices.some(meta => meta.status === "away" && meta.phx_ref_prev === added && meta.phx_ref !== added)
  }, {original, added}, {timeout: 10000})))
  await other.evaluate(() => window.reader.push("hide", {}))
  await Promise.all(readers.map(page => page.waitForFunction(ref => {
    const devices = window.reader.devices("first")
    return devices.length === 1 && devices[0].phx_ref === ref
  }, original, {timeout: 10000})))
  await other.evaluate(() => window.reader.push("reveal", {}))
  await Promise.all(readers.map(page => page.waitForFunction(
    () => window.reader.devices("first").length === 2, undefined, {timeout: 10000})))
  await b.evaluate(() => window.reader.push("sync", {}))
  await other.evaluate(() => window.reader.leave())
  await Promise.all([a, b].map(page => page.waitForFunction(ref => {
    const devices = window.reader.devices("first")
    return devices.length === 1 && devices[0].phx_ref === ref
  }, original, {timeout: 10000})))
  await other.evaluate(() => window.reader.socket.disconnect())
  await other.close()
  await endChapter(a, b, false)
  await endChapter(a, b, true)
  assert.deepEqual(errors, [])
  console.log("Per-reader closes and fresh joins kept other channels on the original WebSocket and LongPoll.")
  await b.evaluate(() => window.reader.socket.disconnect())
  await a.evaluate(() => window.reader.socket.disconnect())
  console.log("Phoenix clients verified grouped presence, private deliveries, suppression and binary relay across nodes.")
} finally {
  await browser.close()
}
