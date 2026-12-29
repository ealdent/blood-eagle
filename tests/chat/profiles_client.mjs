// Use real Phoenix.Presence on a WebSocket and a LongPoll with the same public key.
import assert from "node:assert/strict"
import {fileURLToPath} from "node:url"
import {chromium} from "playwright-core"

const script = fileURLToPath(new URL("./node_modules/phoenix/priv/static/phoenix.js", import.meta.url))
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"]
})
try {
  const page = await browser.newPage()
  await page.goto("http://127.0.0.1:" + process.env.BLOOD_PORT + "/health")
  await page.addScriptTag({path: script})
  const edited = process.env.BLOOD_PROFILE_FOLLOW_METADATA === "1"
  const followKeys = process.env.BLOOD_PROFILE_FOLLOW_KEYS === "1"
  const result = await page.evaluate(async ({edited, followKeys}) => {
    const refs = group => group.metas.map(m => m.phx_ref).sort()
    function open(transport) {
      const socket = new Phoenix.Socket("/socket", {transport, params: {name: "sam"}, timeout: 6000})
      const room = socket.channel("room:books")
      const presence = new Phoenix.Presence(room)
      const updates = []
      const errors = []
      presence.onJoin((key, previous, joined) => {
        // A fresh tab can see a cached label on its first snapshot.
        // A later tab joining also changes the device count. Only a
        // directory refresh alone must preserve the exact references.
        if (!previous || !joined.label || joined.metas.length < 2) return
        if (followKeys && previous.metas.length !== joined.metas.length) return
        updates.push({key, old: refs(previous), now: refs(joined)})
      })
      room.onError(() => errors.push("channel"))
      socket.onError(() => errors.push("transport"))
      const connected = new Promise(resolve => socket.onOpen(resolve))
      socket.connect()
      return {socket, room, presence, updates, errors, connected}
    }
    function reply(request) {
      return new Promise((resolve, reject) => request.receive("ok", resolve)
        .receive("error", () => reject(Error("rejected")))
        .receive("timeout", () => reject(Error("timeout"))))
    }
    async function until(condition) {
      const end = performance.now() + 8000
      while (!condition()) {
        if (performance.now() > end) throw Error("timed out waiting for a Presence profile")
        await new Promise(resolve => setTimeout(resolve, 10))
      }
    }
    const clients = [open(WebSocket), open(Phoenix.LongPoll)]
    const current = client => client.presence.list().map(group => ({
      refs: refs(group), label: group.label ?? null
    }))
    try {
      await Promise.all(clients.map(client => client.connected))
      await Promise.all(clients.map(client => reply(client.room.join())))
      await until(() => clients.every(p => current(p)[0]?.refs.length === 2))
      const initial = clients.map(current)
      if (edited) {
        // Alternate status changes on both devices until a lookup is
        // delivered. Each patch replaces exactly one device reference.
        const end = performance.now() + 8000
        let edits = 0
        while (edits < 2 || !clients.some(p => current(p)[0]?.label)) {
          if (performance.now() > end) throw Error("starved by device edits")
          await reply(clients[edits++ % 2].room.push("reading", {}))
          await new Promise(resolve => setTimeout(resolve, 30))
        }
        await until(() => clients.every(p => p.presence.list()[0].metas.every(m => m.reading)) &&
          JSON.stringify(current(clients[0])) === JSON.stringify(current(clients[1])))
      }
      let tabs = 0
      if (followKeys) {
        const end = performance.now() + 8000
        while (tabs < 3 || !clients.some(p => current(p)[0]?.label)) {
          if (performance.now() > end) throw Error("starved by extra tabs")
          const tab = open(WebSocket)
          try {
            await tab.connected
            await reply(tab.room.join())
            await until(() => clients.every(p => current(p)[0]?.refs.length === 3))
            await reply(tab.room.leave())
            await until(() => clients.every(p => current(p)[0]?.refs.length === 2))
            tabs++
          } finally { tab.socket.disconnect() }
          await new Promise(resolve => setTimeout(resolve, 40))
        }
      }
      await until(() => clients.every(p => current(p)[0]?.label === "Reader sam"))
      const projected = clients.map(current)
      await reply(clients[0].room.leave())
      await until(() => current(clients[1])[0]?.refs.length === 1)
      const remaining = current(clients[1])
      await reply(clients[1].room.leave())
      return {initial, projected, remaining, tabs, updates: clients.map(p => p.updates), errors: clients.flatMap(p => p.errors)}
    } finally { clients.forEach(p => p.socket.disconnect()) }
  }, {edited, followKeys})
  const refs = result.initial[0][0].refs
  const current = result.projected[0][0].refs
  assert.equal(new Set(refs).size, 2)
  assert.equal(new Set(current).size, 2)
  if (edited) assert(current.every(ref => !refs.includes(ref)))
  else assert.deepEqual(current, refs)
  for (let i = 0; i < 2; i++) {
    assert.deepEqual(result.initial[i], [{refs, label: null}])
    assert.deepEqual(result.projected[i], [{refs: current, label: "Reader sam"}])
    assert.equal(result.updates[i].length, 1)
    const [update] = result.updates[i]
    assert.equal(update.key, "sam")
    if (followKeys) {
      assert(result.tabs >= 3 && [2, 3].includes(update.old.length))
      assert(refs.every(ref => update.old.includes(ref)))
    } else assert.equal(update.old.length, 2)
    assert.deepEqual(update.now, update.old)
    if (edited) assert(update.now.every(ref => !refs.includes(ref)))
  }
  assert.deepEqual(result.errors, [])
  assert.equal(result.remaining.length, 1)
  assert.equal(result.remaining[0].refs.length, 1)
  assert(current.includes(result.remaining[0].refs[0]))
  assert.equal(result.remaining[0].label, "Reader sam")
  const mode = followKeys ? `during ${result.tabs} extra tabs` : edited ? "during status edits" : "without edits"
  console.log("Phoenix.Presence kept both devices on both transports", mode)
} finally {
  await browser.close()
}
