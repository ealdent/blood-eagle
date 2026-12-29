// A test reverse proxy sends every resumed request to the other owner.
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
  const result = await page.evaluate(async () => {
    function open(name) {
      const socket = new Phoenix.Socket("/socket", {
        transport: Phoenix.LongPoll, params: {name}, timeout: 6000
      })
      const room = socket.channel("room:books")
      const presence = new Phoenix.Presence(room)
      const messages = []
      const errors = []
      room.on("message", body => messages.push(body))
      room.onError(() => errors.push("channel"))
      socket.onError(() => errors.push("transport"))
      socket.connect()
      return {socket, room, presence, messages, errors}
    }
    function reply(request) {
      return new Promise((resolve, reject) => request.receive("ok", resolve)
        .receive("error", () => reject(Error("rejected")))
        .receive("timeout", () => reject(Error("timeout"))))
    }
    async function until(condition) {
      const end = performance.now() + 7000
      while (!condition()) {
        if (performance.now() > end) throw Error("unexpected wait for a relayed poll")
        await new Promise(resolve => setTimeout(resolve, 10))
      }
    }
    const clients = [open("first"), open("second")]
    try {
      await Promise.all(clients.map(p => reply(p.room.join())))
      await until(() => clients.every(p => p.presence.list().length === 2))
      const [a, b] = clients
      await reply(a.room.push("message", {body: "mixed owners 🌱"}))
      await until(() => clients.every(p => p.messages.length === 1))
      const binary = new Uint8Array([0, 3, 127, 255]).buffer
      await reply(b.room.push("message", binary))
      await until(() => clients.every(p => p.messages.length === 2))
      await reply(a.room.leave())
      await until(() => b.presence.list().length === 1)
      await reply(b.room.leave())
      return clients.map(p => ({
        body: p.messages[0].body, bytes: Array.from(new Uint8Array(p.messages[1])), errors: p.errors
      }))
    } finally { clients.forEach(p => p.socket.disconnect()) }
  })
  for (const peer of result) {
    assert.deepEqual(peer, {body: "mixed owners 🌱", bytes: [0, 3, 127, 255], errors: []})
  }
  console.log("Unmodified Phoenix 1.8.19 carried text, binary, Presence and leave across relayed GETs and POSTs")
} finally {
  await browser.close()
}
