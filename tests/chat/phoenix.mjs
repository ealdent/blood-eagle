// Run the unmodified Phoenix client against both transports.
import assert from "node:assert/strict"
import {fileURLToPath} from "node:url"
import {chromium} from "playwright-core"

const script = fileURLToPath(new URL("./node_modules/phoenix/priv/static/phoenix.js", import.meta.url))
const port = Number(process.env.BLOOD_PORT ?? "4130")
const args = ["--disable-dev-shm-usage"]
// Trust only the public key of the short-lived loopback test certificate.
if (process.env.BLOOD_TEST_SPKI) {
  assert.match(process.env.BLOOD_TEST_SPKI, /^[a-zA-Z0-9+/]{43}=$/)
  args.push("--ignore-certificate-errors-spki-list=" + process.env.BLOOD_TEST_SPKI)
}
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args,
})

try {
  const page = await browser.newPage()
  const polls = []
  if (process.env.BLOOD_TEST_SPKI) {
    // A final pending GET is cancelled during disconnect. Collect protocols
    // from actual responses, leaving that unanswered request out.
    const session = await page.context().newCDPSession(page)
    session.on("Network.responseReceived", ({response}) => {
      if (new URL(response.url).pathname === "/socket/longpoll") polls.push(response.protocol)
    })
    await session.send("Network.enable")
  }
  const base = process.env.BLOOD_HTTPS === "1" ? "https://localhost" : "http://127.0.0.1"
  await page.goto(`${base}:${port}/${process.env.BLOOD_TEST_SPKI ? "health" : ""}`)
  await page.addScriptTag({path: script})
  const result = await page.evaluate(async ({authToken, deflate, limits}) => {
    function open(name, transport) {
      const socket = new Phoenix.Socket("/socket", {
        params: {name}, transport, authToken: () => authToken, timeout: 3000, rejoinAfterMs: () => 80,
      })
      const channel = socket.channel("room:reading")
      const presence = new Phoenix.Presence(channel)
      const received = []
      const errors = []
      channel.onError(details => errors.push(details))
      channel.on("message", value => received.push(value))
      socket.connect()
      return {socket, channel, presence, received, errors, name}
    }

    function replied(push) {
      return new Promise((resolve, reject) => push
        .receive("ok", resolve)
        .receive("error", err => reject(new Error(JSON.stringify(err))))
        .receive("timeout", () => reject(new Error("Phoenix reply timed out"))))
    }

    async function until(predicate, label) {
      const deadline = performance.now() + 5000
      while (!predicate()) {
        if (performance.now() > deadline) throw new Error(label)
        await new Promise(resolve => setTimeout(resolve, 10))
      }
    }

    async function checkReader(observer, reader, transport) {
      // The public observer already has one join and can add two. A
      // reader on the same listener must wait for a slot before its third.
      const topics = ["first", "second", "third"].map(topic => "room:" + reader + "_" + topic)
      const watch = observer.socket.channel(topics[0])
      const shelf = observer.socket.channel(topics[2])
      const present = new Phoenix.Presence(shelf)
      const names = () => present.list(key => key).sort().join(",")
      const received = []
      watch.on("message", msg => received.push(msg.body))
      shelf.on("message", msg => received.push(msg.body))
      const socket = new Phoenix.Socket("/readers/" + reader + "/socket", {
        transport, authToken: () => authToken, params: {mount: "chat", limit: 99},
        timeout: 3000, rejoinAfterMs: () => 300,
      })
      try {
        await Promise.all([replied(watch.join()), replied(shelf.join())])
        await until(() => names() === observer.name, "empty shelf")
        const [first, second, third] = topics.map(topic => socket.channel(topic))
        socket.connect()
        await Promise.all([replied(first.join()), replied(second.join())])
        const connection = socket.conn
        const unchanged = second.joinRef()
        const denial = await new Promise((resolve, reject) => third.join()
          .receive("error", resolve)
          .receive("ok", () => reject(new Error("reader admitted a third room")))
          .receive("timeout", () => reject(new Error("missing limit response"))))
        if (denial.reason !== "too many channels joined") throw new Error("wrong limit response")
        await replied(first.push("message", {body: "still joined"}))
        await until(() => received[0] === "still joined", "unaffected broadcast")
        if (names() !== observer.name) throw new Error("refused join changed presence")
        await replied(first.leave())
        await until(() => third.isJoined() && names() === [observer.name, reader].sort().join(","),
          "automatic retry after leave")
        await replied(third.push("message", {body: "slot reused"}))
        await until(() => received[1] === "slot reused", "delivery after retry")
        if (socket.conn !== connection || !second.isJoined() || second.joinRef() !== unchanged) {
          throw new Error("capacity changed the connection or another channel")
        }
        await Promise.all([replied(second.leave()), replied(third.leave())])
        await Promise.all([replied(watch.leave()), replied(shelf.leave())])
      } finally { socket.disconnect() }
    }

    const a = open("ada", WebSocket)
    const b = open("sam", Phoenix.LongPoll)
    const names = client => client.presence.list(key => key).sort().join(",")
    try {
      await Promise.all([replied(a.channel.join()), replied(b.channel.join())])
      await until(() => names(a) === "ada,sam" && names(b) === "ada,sam", "initial presence")
      await replied(a.channel.push("message", {body: "One"}))
      await replied(b.channel.push("message", {body: "Two"}))
      await until(() => a.received.length === 2 && b.received.length === 2, "cross-transport messages")
      const binary = new Uint8Array([0, 23, 255]).buffer
      const echoes = []
      for (const peer of [a, b]) {
        const echo = await replied(peer.channel.push("echo", binary))
        echoes.push([...new Uint8Array(echo)])
      }
      if (deflate) {
        const negotiated = a.socket.conn.extensions
        for (const token of ["permessage-deflate", "client_no_context_takeover", "server_no_context_takeover"]) {
          if (!negotiated.includes(token)) throw new Error("Missing " + token + " in " + negotiated)
        }
        const data = new Uint8Array(16384).fill(0xff)
        for (let i = 0; i < 3; i++) {
          data[i] = i
          const bytes = new Uint8Array(await replied(a.channel.push("echo", data.buffer)))
          if (bytes.length !== data.length || !bytes.every((byte, index) => byte === data[index])) {
            throw new Error("Compressed binary echo changed")
          }
        }
        const body = "message 🌱".repeat(120)
        await replied(a.channel.push("message", {body}))
        await until(() => [a, b].every(peer => peer.received[2]?.body === body), "compressed broadcast")
      }
      for (const peer of [a, b]) {
        const other = peer.socket.channel("room:unaffected")
        await replied(other.join())
        const otherRef = other.joinRef()
        const transport = peer.socket.conn
        const ref = peer.channel.joinRef()
        const device = () => peer.presence.list((key, group) =>
          key === peer.name ? group.metas[0]?.phx_ref : null).find(Boolean)
        const before = device()
        await replied(peer.channel.push("recover", {}))
        await until(() => peer.errors.length === 1 && peer.channel.isJoined() &&
          peer.channel.joinRef() !== ref && device() && device() !== before, "fresh channel generation")
        if (peer.errors[0]?.reason !== "channel_crash" || peer.socket.conn !== transport ||
            !other.isJoined() || other.joinRef() !== otherRef) {
          throw new Error("Channel error affected the transport or another membership")
        }
        await replied(other.push("away", {}))
        await replied(other.leave())
        await until(() => names(a) === "ada,sam" && names(b) === "ada,sam", "rejoin presence")
      }
      if (limits) {
        await Promise.all([checkReader(a, "reader-ws", WebSocket), checkReader(b, "reader-lp", Phoenix.LongPoll)])
      }
      await replied(b.channel.leave())
      await until(() => names(a) === "ada", "leave diff")
      return [a.received, b.received, echoes]
    } finally {
      a.socket.disconnect()
      b.socket.disconnect()
    }
  }, {
    authToken: process.env.BLOOD_SOCKET_TOKEN, deflate: process.env.BLOOD_DEFLATE === "1",
    limits: process.argv.includes("--reader-limits"),
  })
  if (process.env.BLOOD_TEST_SPKI) {
    assert.ok(polls.length >= 2 && polls.every(protocol => protocol === "h2"), JSON.stringify(polls))
  }
  const expected = [{author: "ada", body: "One"}, {author: "sam", body: "Two"}]
  if (process.env.BLOOD_DEFLATE === "1") {
    expected.push({author: "ada", body: "message 🌱".repeat(120)})
    console.log("Phoenix synchronized compressed WebSocket text and binary with plain long polling.")
  }
  assert.deepEqual(result, [expected, expected, [[0, 23, 255], [0, 23, 255]]])
  if (process.argv.includes("--reader-limits")) {
    console.log("Reader sockets retried an over-limit join after leave on WebSocket and LongPoll.")
  }
  console.log("Phoenix WebSocket and LongPoll clients synced presence and rejoined a failed channel in place.")
} finally {
  await browser.close()
}
