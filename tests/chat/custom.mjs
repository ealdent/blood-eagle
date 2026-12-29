// Exercise Phoenix's application encode/decode callbacks with an unmodified
// Phoenix socket, channel, push and Presence implementation.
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
  const outcome = await page.evaluate(async ({ranges, shared, recovery}) => {
    // Phoenix 1.8.19 forces default encoding when passed Phoenix.LongPoll
    // itself. Supplying a transport adapter selects the public callbacks.
    class CompactPoll extends Phoenix.LongPoll {}
    function encode({join_ref, ref, topic, event, payload}, send) {
      const body = payload instanceof ArrayBuffer ? btoa(String.fromCharCode(...new Uint8Array(payload))) : payload
      send(JSON.stringify({j: join_ref ?? null, r: ref ?? null, t: topic, e: event, p: body}))
    }
    function decode(frame, receive) {
      const {j, r, t, e, p, s} = JSON.parse(frame)
      const body = typeof p === "string" ? Uint8Array.from(atob(p), b => b.charCodeAt(0)).buffer : p
      receive({join_ref: j, ref: r, topic: t, event: e, payload: s ? {status: s, response: body} : body})
    }
    function open(name, transport, custom, delivery) {
      const options = custom ? {vsn: ranges ? "3.0.24" : "3.0.0", encode, decode} :
        (ranges ? {vsn: "2.1.6"} : {})
      const socket = new Phoenix.Socket("/socket", {params: {name}, transport, timeout: 4000, rejoinAfterMs: () => 100, ...options})
      const channel = socket.channel("room:books", delivery ? {delivery} : {})
      const presence = new Phoenix.Presence(channel)
      const messages = []
      channel.on("message", payload => messages.push(payload))
      const events = []
      if (shared) {
        for (const event of ["message", "tagged", "attachment", "typing"]) {
          channel.on(event, payload => {
            events.push([event, payload instanceof ArrayBuffer ? Array.from(new Uint8Array(payload)) : payload])
          })
        }
      }
      socket.connect()
      return {socket, channel, presence, messages, name, events}
    }
    function reply(push, want = "ok") {
      return new Promise((resolve, reject) => {
        for (const status of ["ok", "error", "timeout"]) {
          push.receive(status, value => status === want ? resolve(value) : reject(new Error(status + " " + JSON.stringify(value))))
        }
      })
    }
    async function waitUntil(test) {
      const end = performance.now() + 5000
      while (!test()) {
        if (performance.now() > end) throw new Error("socket delivery deadline")
        await new Promise(resolve => setTimeout(resolve, 10))
      }
    }
    // In the limited application codec only common binary broadcasts
    // over 4 KiB fail. Private replacements still use the ordinary path.
    async function recover(active, sender) {
      const failing = active.filter(p => ["socket", "compact1", "compact2"].includes(p.name))
      for (const peer of active) {
        peer.events.length = 0
        peer.errors = []
        peer.channel.onError(details => peer.errors.push(details))
        peer.connection = peer.socket.conn
        peer.ref = peer.channel.joinRef()
        peer.device = () => peer.presence.list((key, group) =>
          key === peer.name ? group.metas[0]?.phx_ref : null).find(Boolean)
        peer.before = peer.device()
      }
      for (const peer of failing) {
        peer.side = peer.socket.channel("room:other")
        await reply(peer.side.join())
        peer.sideRef = peer.side.joinRef()
      }
      await reply(sender.push("attachment", new Uint8Array(8192).buffer))
      await waitUntil(() => failing.every(p =>
        p.errors.length === 1 && p.channel.isJoined() && p.channel.joinRef() !== p.ref &&
        p.device() && p.device() !== p.before))
      // Every view must agree on the replacement device references,
      // including unaffected readers that received a leave and a join.
      const devices = new Map(active.map(p => [p.name, p.device()]))
      await waitUntil(() => active.every(p => {
        const matches = p.presence.list((key, group) =>
          group.metas.length === 1 && group.metas[0].phx_ref === devices.get(key))
        return matches.length === active.length && matches.every(Boolean)
      }))
      for (const peer of failing) {
        if (!peer.side.isJoined() || peer.side.joinRef() !== peer.sideRef) throw new Error("side join changed")
        await reply(peer.side.push("away", {}))
      }
      await reply(sender.push("message", {body: "after recovery"}))
      sender.push("typing", {})
      await waitUntil(() => active.every(p => p.channel === sender
        ? p.events.length === 2 : p.events.at(-1)?.[0] === "typing"))
      return active.map(p => ({
        name: p.name, reasons: p.errors.map(error => error.reason),
        sameTransport: p.connection === p.socket.conn, sameJoin: p.channel.joinRef() === p.ref,
        sameDevice: p.before === p.device(), events: p.events.map(([name]) => name),
        binary: p.events.flatMap(([, data]) => Array.isArray(data) ? [data.length] : [])
      }))
    }
    const peers = [
      open("socket", WebSocket, true), open("poll", CompactPoll, true),
      open("default", WebSocket, false), open("regular", Phoenix.LongPoll, false)
    ]
    const extra = []
    try {
      await Promise.all(peers.map(p => reply(p.channel.join())))
      await waitUntil(() => peers.every(p => p.presence.list().length === peers.length))
      const replies = []
      for (const p of peers) {
        const body = "hi 🌱\n" + p.name
        await reply(p.channel.push("message", {body}))
        const bytes = new Uint8Array([0, 1, 127, 128, 255])
        const echo = await reply(p.channel.push("echo", bytes.buffer))
        replies.push(Array.from(new Uint8Array(echo)))
      }
      await waitUntil(() => peers.every(p => p.messages.length === peers.length))
      const rejection = await reply(peers[1].socket.channel("other").join(), "error")
      await reply(peers[1].channel.leave())
      await waitUntil(() => peers[0].presence.list().length === peers.length - 1)
      const result = {rejection, replies, messages: peers.map(p => p.messages.slice())}
      if (shared) {
        extra.push(open("regular2", Phoenix.LongPoll, false), open("compact1", CompactPoll, true),
          open("compact2", CompactPoll, true), open("personal", Phoenix.LongPoll, false, "tagged"),
          open("compact3", CompactPoll, true, "tagged"), open("quiet", Phoenix.LongPoll, false, "muted"))
        await Promise.all(extra.map(p => reply(p.channel.join())))
        const active = [peers[0], ...peers.slice(2), ...extra]
        await waitUntil(() => active.every(p => p.presence.list().length === active.length))
        for (const p of active) p.events.length = 0
        const sender = peers[2].channel
        const body = 'book "🌱"\\\n'.repeat(100)
        const data = Uint8Array.from({length: 1025}, (_, i) => i & 255)
        await reply(sender.push("message", {body}))
        await reply(sender.push("attachment", data.buffer))
        sender.push("typing", {})
        await waitUntil(() => active.every(p => p.channel === sender
          ? p.events.length === 2 : p.events.at(-1)?.[0] === "typing"))
        result.delivery = {body, data: Array.from(data), events: active.map(p => [p.name, p.events.slice()])}
        if (recovery) result.recovery = await recover(active, sender)
      }
      return result
    } finally { for (const peer of [...peers, ...extra]) peer.socket.disconnect() }
  }, {ranges: process.argv.includes("--versions"), shared: process.argv.includes("--shared"),
    recovery: process.argv.includes("--recovery")})
  assert.equal(outcome.rejection.reason, "unknown room")
  for (const echo of outcome.replies) assert.deepEqual(echo, [0, 1, 127, 128, 255])
  for (const actual of outcome.messages) {
    assert.deepEqual(actual, ["socket", "poll", "default", "regular"].map(author => ({author, body: "hi 🌱\n" + author})))
  }
  if (process.argv.includes("--shared")) {
    const {body, data, events} = outcome.delivery
    const post = {author: "default", body}
    for (const [name, actual] of events) {
      const expected = ["personal", "compact3"].includes(name)
        ? [["tagged", {reader: name, post}], ["tagged", data]]
        : name === "quiet" ? [] : [["message", post], ["attachment", data]]
      if (name !== "default") expected.push(["typing", {author: "default"}])
      assert.deepEqual(actual, expected, name)
    }
    console.log("Mixed Phoenix WebSocket and paged long-poll deliveries with private and muted readers passed")
  }
  if (process.argv.includes("--recovery")) {
    assert.equal(outcome.recovery.length, 9)
    for (const {name, reasons, sameTransport, sameJoin, sameDevice, events, binary} of outcome.recovery) {
      const failed = ["socket", "compact1", "compact2"].includes(name)
      assert.deepEqual(reasons, failed ? ["channel_crash"] : [], name)
      assert.ok(sameTransport, name)
      assert.equal(sameJoin, !failed, name)
      assert.equal(sameDevice, !failed, name)
      assert.deepEqual(binary, failed || name === "quiet" ? [] : [8192], name)
      const expected = failed ? ["message"] : ["personal", "compact3"].includes(name)
        ? ["tagged", "tagged"] : name === "quiet" ? [] : ["attachment", "message"]
      if (name !== "default") expected.push("typing")
      assert.deepEqual(events, expected, name)
    }
    console.log("Phoenix rejoined only affected custom channels on the same WebSocket and poll transports")
  }
  const mode = process.argv.includes("--versions") ? "ranged" : "exact"
  console.log(`Phoenix 1.8.19 ${mode} custom and V2 versions on WebSocket and long polling passed`)
} finally { await browser.close() }
