// The browser receives only its synthetic socket name. Test admin requests
// run in Node, using a different ephemeral credential from peer identities.
import assert from "node:assert/strict"
import {fileURLToPath} from "node:url"
import {chromium} from "playwright-core"

const script = fileURLToPath(new URL("./node_modules/phoenix/priv/static/phoenix.js", import.meta.url))
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})

const a = "http://127.0.0.1:" + process.env.BLOOD_NODE_A
const b = "http://127.0.0.1:" + process.env.BLOOD_NODE_B
async function post(host, path, payload = {}) {
  const res = await fetch(host + path, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  })
  assert.equal(res.status, 202)
  return Number(await res.text())
}

async function receipt(host, payload) {
  const res = await fetch(host + "/receipts/from/local", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  })
  assert.equal(res.status, 200)
  assert.equal(res.headers.get("Cache-Control"), "no-store")
  assert.deepEqual(await res.json(), {delivered: 1, refused: 0, filtered: 0})
}

async function subscription(host, path, expected) {
  const res = await fetch(host + "/subscriptions/0" + path, {
    method: "POST",
    headers: {Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY},
  })
  assert.equal(res.status, expected)
  assert.equal(res.headers.get("Cache-Control"), "no-store")
  return expected === 200 ? res.json() : null
}

async function captured(host, id, node) {
  const item = await subscription(host, "/take/1500", 200)
  assert.deepEqual(item.payload, {id})
  assert.equal(item.node, node)
  assert.equal(item.topic, "room:books")
  assert.equal(item.event, "message")
  assert.equal(item.incarnation === "", node === 0)
}

async function lease(path, status, payload = {}) {
  const res = await fetch(a + "/leases/" + path, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  })
  assert.equal(res.status, status)
  return status === 201 ? res.json() : null
}

async function open(host, poll, original = false) {
  const page = await browser.newPage()
  await page.goto(host + "/health")
  await page.addScriptTag({path: script})
  await page.evaluate(async ({poll, original}) => {
    const socket = new Phoenix.Socket("/socket", {
      params: {name: "sam"}, timeout: 8000, transport: poll ? Phoenix.LongPoll : WebSocket,
      reconnectAfterMs: () => window.reader?.retry ? 180 : 60000,
    })
    const channel = socket.channel("room:books", {subscribe: true})
    const alerts = socket.channel("room:alerts", original ? {original} : {})
    const presence = new Phoenix.Presence(channel)
    const received = []
    const synced = []
    presence.onSync(() => synced.push(presence.list((_, group) =>
      group.metas.map(meta => meta.phx_ref)).flat().sort()))
    const closed = []
    socket.onClose(ev => closed.push(ev.code))
    for (const name of ["message", "updated", "casted", "notice"]) {
      channel.on(name, payload => received.push([name, payload]))
    }
    for (const name of ["headline", "message", "presence_state", "presence_diff"]) {
      alerts.on(name, payload => received.push(["alerts:" + name, payload]))
    }
    function reply(push) {
      return new Promise((resolve, reject) => push.receive("ok", resolve)
        .receive("error", () => reject(new Error("rejected")))
        .receive("timeout", () => reject(new Error("timed out"))))
    }
    socket.connect()
    await reply(channel.join())
    await reply(alerts.join())
    window.reader = {
      socket, closed, received, synced, retry: false,
      joined: () => channel.isJoined() && alerts.isJoined(),
      refs: () => [channel.joinRef(), alerts.joinRef()],
      devices: () => presence.list((_, group) => group.metas).flat().length,
      metas: () => presence.list((_, group) => group.metas).flat(),
      send: name => reply(channel.push(name, {})),
      follow: enable => reply(alerts.push(enable ? "watch_books" : "unwatch_books", {})),
    }
  }, {poll, original})
  return page
}

async function next(page, expected) {
  await page.waitForFunction(() => window.reader.received.length, undefined, {timeout: 8000})
  assert.deepEqual(await page.evaluate(() => window.reader.received.shift()), expected)
}

async function forwarded(host) {
  const socket = await open(host, false, true)
  const poll = await open(host, true, true)
  const custom = await open(host, false)
  const pages = [socket, poll, custom]
  for (const page of pages) await page.evaluate(() => window.reader.follow(true))
  // Both raw followers have the same destination and join reference,
  // while the third subscriber asks for its own headline.
  const refs = await Promise.all(pages.map(page => page.evaluate(() => window.reader.refs()[1])))
  assert.equal(refs[0], refs[1])
  for (const [index, enabled] of [true, false].entries()) {
    if (!enabled) await poll.evaluate(() => window.reader.follow(false))
    const id = index + "-" + "t".repeat(512)
    await post(host, "/publish/local", {id})
    for (const page of pages) {
      await next(page, ["message", {id}])
      if (page === custom) await next(page, ["alerts:headline", {id}])
      else if (page !== poll || enabled) await next(page, ["alerts:message", {id}])
      await page.evaluate(() => window.reader.send("state"))
      assert.deepEqual(await page.evaluate(() => window.reader.received), [])
    }
    await captured(host, id, 0)
  }
  for (const page of pages) await page.evaluate(() => window.reader.socket.disconnect())
  console.log("Mixed WebSocket and poll recipients kept direct, forwarded and personalized posts separate.")
}

async function reconnect(requestHost, targetHost, target, witness, transport, code) {
  const before = await target.evaluate(() => {
    const r = window.reader
    r.retry = true
    return {refs: r.refs(), devices: r.metas().map(m => m.phx_ref).sort()}
  })
  const unchanged = await witness.evaluate(() => {
    window.reader.synced.length = 0
    return window.reader.refs()
  })
  assert.equal(before.devices.length, 2)
  await post(requestHost, "/disconnect/cluster/sam/" + transport)
  // A surviving device must observe one departure and a different
  // replacement, even if both changes arrive before the next check.
  await witness.waitForFunction(prior => {
    const r = window.reader
    const now = r.metas().map(m => m.phx_ref)
    return now.length === 2 && new Set(now).size === 2 && now.filter(ref => prior.includes(ref)).length === 1 &&
      r.synced.some(ids => ids.length === 1 && prior.includes(ids[0]) && now.includes(ids[0]))
  }, before.devices, {timeout: 8000})
  const expected = await witness.evaluate(() => window.reader.metas().map(m => m.phx_ref).sort())
  await target.waitForFunction(({refs, expected}) => {
    const r = window.reader
    const now = r.metas().map(m => m.phx_ref).sort()
    return r.joined() && r.refs().every((v, i) => v && v !== refs[i]) &&
      now.length === expected.length && now.every((v, i) => v === expected[i])
  }, {refs: before.refs, expected}, {timeout: 8000})
  assert.deepEqual(await witness.evaluate(() => window.reader.refs()), unchanged)
  assert.deepEqual(await witness.evaluate(() => window.reader.closed), [])
  const closed = await target.evaluate(() => {
    window.reader.retry = false
    return window.reader.closed.splice(0)
  })
  assert.deepEqual(closed, [code])
  assert.deepEqual(await target.evaluate(() => window.reader.send("state")), {})
  await post(targetHost, "/private/push", {reconnected: transport})
  await next(target, ["notice", {reconnected: transport}])
}

try {
  for (const host of [a, b]) await subscription(host, "", 204)
  const ws = await open(a, false)
  const poll = await open(b, true)
  for (const page of [ws, poll]) {
    await page.waitForFunction(() => window.reader.devices() === 2, undefined, {timeout: 8000})
  }
  for (const [host, page, count] of [[a, ws, 1], [b, poll, 2]]) {
    const snapshot = await fetch(host + "/presence/sam", {
      headers: {Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY},
    })
    assert.equal(snapshot.status, 200)
    const {sam} = await snapshot.json()
    assert.equal(sam.metas.length, 2)
    assert.equal(new Set(sam.metas.map(meta => meta.phx_ref)).size, 2)
    await post(host, "/private/info", {count})
    await next(page, ["updated", {last: {count}}])
    assert.deepEqual(await page.evaluate(() => window.reader.send("state")), {last: {count}})
    const result = await fetch(host + "/private/call", {
      method: "POST",
      headers: {
        Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({source: count}),
    })
    assert.equal(result.status, 200)
    assert.deepEqual(await result.json(), {query: {source: count}, last: {count}})
    await post(host, "/private/cast", {saved: count})
    await next(page, ["casted", {last: {saved: count}}])
    assert.deepEqual(await page.evaluate(() => window.reader.send("state")), {last: {saved: count}})
    const first = await post(host, "/private/later/60000", {superseded: count})
    const last = await post(host, "/private/replace/" + first + "/80", {scheduled: count})
    assert.ok(last > first)
    await next(page, ["updated", {last: {scheduled: count}}])
    assert.deepEqual(await page.evaluate(() => window.reader.send("state")), {last: {scheduled: count}})
    await post(host, "/private/push", {count})
    await next(page, ["notice", {count}])
    await page.evaluate(async () => {
      window.delayed = window.reader.send("delay")
      await window.reader.send("state")
    })
    await post(host, "/private/reply", {count})
    assert.deepEqual(await page.evaluate(() => window.delayed), {count})
  }
  for (const host of [a, b]) await subscription(host, "/take/0", 204)
  const token = await lease("start/sam/30000", 201, {status: "initial"})
  const handle = token.slot + "/" + token.ticket
  for (const page of [ws, poll]) {
    await page.waitForFunction(() => window.reader.devices() === 3 &&
      window.reader.metas().some(meta => meta.status === "initial"), undefined, {timeout: 8000})
  }
  await lease("renew/" + handle + "/30000", 204)
  await lease("update/" + handle + "/30000", 204, {status: "updated"})
  for (const page of [ws, poll]) {
    await page.waitForFunction(() => window.reader.devices() === 3 &&
      window.reader.metas().some(meta => meta.status === "updated" && meta.phx_ref_prev), undefined, {timeout: 8000})
  }
  await lease("release/" + handle, 204)
  for (const page of [ws, poll]) {
    await page.waitForFunction(() => window.reader.devices() === 2, undefined, {timeout: 8000})
  }
  for (const page of [ws, poll]) await page.evaluate(() => window.reader.follow(true))
  // The saved channel and its follower share a transport. A server
  // broadcast on that channel's behalf must still reach the follower.
  for (const [host, sender, otherHost, remote, node] of [[a, ws, b, poll, 1], [b, poll, a, ws, 2]]) {
    const local = {id: "local-from-" + node}
    await post(host, "/publish/from/local", local)
    await next(sender, ["alerts:headline", local])
    await captured(host, local.id, 0)
    await subscription(otherHost, "/take/0", 204)
    const counted = {id: "counted-" + node}
    await receipt(host, counted)
    await next(sender, ["alerts:headline", counted])
    await captured(host, counted.id, 0)
    await subscription(otherHost, "/take/0", 204)
    const cluster = {id: "cluster-from-" + node}
    await post(host, "/publish/from/cluster", cluster)
    await next(sender, ["alerts:headline", cluster])
    await next(remote, ["message", cluster])
    await next(remote, ["alerts:headline", cluster])
    await captured(host, cluster.id, 0)
    await captured(otherHost, cluster.id, node)
  }
  await post(a, "/publish/local", {id: 1})
  await next(ws, ["message", {id: 1}])
  await next(ws, ["alerts:headline", {id: 1}])
  await ws.evaluate(() => window.reader.follow(false))
  await captured(a, 1, 0)
  await subscription(b, "/take/0", 204)
  const peers = await fetch(b + "/destinations", {
    headers: {Authorization: "Bearer " + process.env.BLOOD_PUBLISH_KEY},
  })
  assert.equal(peers.status, 200)
  const [peer] = await peers.json()
  assert.equal(peer.node, "1")
  await post(b, "/destinations/" + peer.node + "/" + peer.incarnation, {id: "direct"})
  await next(ws, ["message", {id: "direct"}])
  await captured(a, "direct", 2)
  await subscription(b, "/take/0", 204)
  await post(b, "/publish/cluster", {id: 2})
  await next(ws, ["message", {id: 2}])
  await next(poll, ["message", {id: 2}])
  await next(poll, ["alerts:headline", {id: 2}])
  await poll.evaluate(() => window.reader.follow(false))
  assert.deepEqual(await ws.evaluate(() => window.reader.received), [])
  await captured(a, 2, 2)
  await captured(b, 2, 0)
  await reconnect(b, a, ws, poll, "ws", 1008)
  await reconnect(a, b, poll, ws, "poll", 3410)
  console.log("Phoenix rejoined both channels after connection loss and synchronized fresh device references.")
  await post(b, "/disconnect/cluster/sam/ws")
  await ws.waitForFunction(() => window.reader.closed.length, undefined, {timeout: 8000})
  await poll.waitForFunction(() => window.reader.devices() === 1, undefined, {timeout: 8000})
  await post(b, "/private/push", {remaining: true})
  await next(poll, ["notice", {remaining: true}])
  assert.deepEqual(await poll.evaluate(() => window.reader.closed), [])
  await post(a, "/disconnect/cluster/sam")
  for (const [page, code] of [[ws, 1008], [poll, 3410]]) {
    await page.waitForFunction(() => window.reader.closed.length, undefined, {timeout: 8000})
    assert.deepEqual(await page.evaluate(() => window.reader.closed), [code])
    await page.evaluate(() => window.reader.socket.disconnect())
  }
  for (const host of [a, b]) await subscription(host, "/take/0", 204)
  console.log("Phoenix clients verified targeted replies, sibling broadcasts, server and channel subscriptions, and group disconnects.")
  await forwarded(a)
} finally {
  await browser.close()
}
