import assert from "node:assert/strict"
import {fileURLToPath} from "node:url"
import {chromium} from "playwright-core"
import {fallback} from "./fallback.mjs"

const script = fileURLToPath(new URL("./node_modules/phoenix/priv/static/phoenix.js", import.meta.url))

// Launch Chromium before starting the HTTP/2 listener's watchdog. The
// browser can spend several seconds starting on a busy build host.
export async function withWorkerBrowser(options, test) {
  const args = ["--disable-dev-shm-usage"]
  if (options.pin) {
    assert.match(options.pin, /^[a-zA-Z0-9+/]{43}=$/)
    args.push("--ignore-certificate-errors-spki-list=" + options.pin)
  }
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
    args,
  })
  try {
    const page = await browser.newPage()
    await test(port => workerClient(page, port, options))
  } finally {
    await browser.close()
  }
}

async function workerClient(page, port, {pin, named, token, admin, topicLimit}) {
  const polls = []
  const batches = []
  page.on("request", req => {
    if (req.method() === "POST" && new URL(req.url()).pathname.endsWith("/longpoll")) {
      batches.push(req.postData().split("\n").length)
    }
  })
  if (pin) {
    const session = await page.context().newCDPSession(page)
    session.on("Network.responseReceived", ({response}) => {
      const path = new URL(response.url).pathname
      if (path.endsWith("/longpoll")) polls.push({path, protocol: response.protocol})
    })
    await session.send("Network.enable")
  }
  const base = pin ? "https://localhost" : "http://127.0.0.1"
  await page.goto(base + ":" + port + "/health")
  await page.addScriptTag({path: script})
  const results = await page.evaluate(async ({token, mounted, topicLimit}) => {
    function reply(push) {
      return new Promise((resolve, reject) => push
        .receive("ok", value => resolve({ok: value}))
        .receive("error", value => resolve({error: value.reason}))
        .receive("timeout", () => reject(new Error("client timeout"))))
    }
    async function open(name, transport, connect_delay = 0) {
      const base = mounted ? "/readers/" + encodeURIComponent(name) + "/socket" : "/socket"
      const params = mounted ? {reader: "ignored", connect_delay} : {name, connect_delay}
      const socket = new Phoenix.Socket(base, {
        params, authToken: () => token, transport, timeout: 7000,
      })
      socket.connect()
      const channel = socket.channel("room:" + name)
      const joined = await reply(channel.join())
      if (!joined.ok) throw new Error("join failed")
      return {socket, channel, name}
    }
    async function waitFor(field) {
      const deadline = performance.now() + 5000
      while ((await (await fetch("/stats")).json())[field] !== 1) {
        if (performance.now() > deadline) throw new Error("no work for " + field)
        await new Promise(resolve => setTimeout(resolve, 10))
      }
    }
    async function deferredConnect(transport, other) {
      const order = []
      const joining = open("pending", transport, 1400).then(client => {
        order.push("connected")
        client.socket.disconnect()
      })
      await waitFor("connecting")
      const quick = await reply(other.channel.push("lookup", {label: "unrelated"}))
      order.push(quick.ok.label)
      await joining
      return order
    }
    async function deferredJoin(slow, other) {
      const channel = slow.socket.channel("room:slow", {delay: 1400, label: "deferred"})
      const order = []
      const joined = reply(channel.join()).then(result => {
        if (result.ok?.reader !== slow.name || result.ok.label !== "deferred") throw new Error("bad join")
        order.push("joined")
      })
      await waitFor("joining")
      const quick = await reply(other.channel.push("lookup", {label: "unrelated"}))
      order.push(quick.ok.label)
      await joined
      const previous = await reply(channel.push("store", {label: "modified"}))
      if (previous.ok.label !== "deferred") throw new Error("missing private state")
      await reply(channel.leave())
      return order
    }
    async function denial(transport, name, reason) {
      const {socket} = await open(name, transport)
      const denied = await reply(socket.channel("room:slow").join())
      socket.disconnect()
      if (denied.error !== reason) throw new Error("expected " + reason)
    }
    async function test(slow, other) {
      const mirror = topicLimit ? other.socket.channel(slow.channel.topic) : null
      if (mirror && !(await reply(mirror.join())).ok) throw Error("mirror join failed")
      const order = []
      const first = reply(slow.channel.push("lookup", {delay: 1400, label: "first"}))
        .then(result => order.push(result.ok.label))
      await waitFor("active")
      const second = reply(slow.channel.push("lookup", {label: "second"}))
        .then(result => order.push(result.ok.label))
      const overflow = await reply(slow.channel.push("lookup", {label: "full"}))
      if (overflow.error !== "busy") throw new Error("expected overload")
      if (mirror) {
        // One active and one waiting callback occupy both topic slots.
        // The second socket still has an unused membership budget.
        const before = await (await fetch("/stats")).json()
        const refused = await reply(mirror.push("lookup", {label: "limited"}))
        const after = await (await fetch("/stats")).json()
        if (refused.error !== "busy" || after.topic_rejected !== before.topic_rejected + 1) {
          throw Error("expected a shared room limit")
        }
      }
      const quick = await reply(other.channel.push("lookup", {label: "unrelated"}))
      order.push(quick.ok.label)
      await Promise.all([first, second])
      if (mirror) {
        const result = await reply(mirror.push("lookup", {label: "again"}))
        if (result.ok?.reader !== other.name || result.ok.label !== "again") throw Error("topic slot lost")
        await reply(mirror.leave())
      }
      return order
    }
    const ws = await open("socket", WebSocket)
    const connection = ws.socket.conn
    const poll = await open("poll", Phoenix.LongPoll)
    // In one browser turn the stock client splits 117 binary pushes
    // into a full POST and another containing the remaining 17 frames.
    const polling = poll.socket.conn
    const received = []
    const replies = Array.from({length: 117}, (_, index) =>
      reply(poll.channel.push("echo", new Uint8Array([index, 255]).buffer)).then(result => {
        const bytes = new Uint8Array(result.ok)
        if (bytes.length !== 2 || bytes[0] !== index || bytes[1] !== 255) throw Error("echo mismatch")
        received.push(index)
      }))
    const other = await reply(ws.channel.push("echo", new Uint8Array([42]).buffer))
    if (new Uint8Array(other.ok)[0] !== 42) throw Error("unrelated echo failed")
    await Promise.all(replies)
    if (poll.socket.conn !== polling || received.some((index, i) => index !== i)) throw Error("batch order changed")
    const connects = [await deferredConnect(WebSocket, poll), await deferredConnect(Phoenix.LongPoll, ws)]
    // A short-lived poll just disconnected. Keep one newer reader
    // active while its predecessor reaches the 3 s receive deadline.
    const tail = await open("tail", Phoenix.LongPoll)
    const newer = tail.socket.conn
    const orders = [await test(ws, poll), await test(poll, ws)]
    const joins = [await deferredJoin(ws, poll), await deferredJoin(poll, ws)]
    const wake = await Promise.all([poll, tail].map((client, index) =>
      reply(client.channel.push("echo", new Uint8Array([17 + index]).buffer))))
    if (poll.socket.conn !== polling || tail.socket.conn !== newer ||
        wake.some((answer, i) => new Uint8Array(answer.ok)[0] !== 17 + i)) {
      throw new Error("wrong long-poll reader after session expiry")
    }
    tail.socket.disconnect()
    // On the negotiated listener these waits span several server Ping
    // intervals. Browser Pongs must preserve the same physical WebSocket.
    if (ws.socket.conn !== connection || connection.readyState !== WebSocket.OPEN) {
      throw new Error("the transport changed while a worker was busy")
    }
    ws.socket.disconnect()
    poll.socket.disconnect()
    for (const transport of [WebSocket, Phoenix.LongPoll]) {
      await denial(transport, "blocked", "denied")
      await denial(transport, "restricted", "owner denied")
    }
    return {orders, joins, connects}
  }, {token, mounted: named, topicLimit})
  if (topicLimit) console.log("A busy shared room refused excess work on both transports and accepted a retry.")
  assert.deepEqual(batches.filter(count => count >= 17), [100, 17])
  console.log("Phoenix sent 117 binary pushes in two POSTs and received ordered replies alongside a WebSocket.")
  for (const order of results.connects) assert.deepEqual(order, ["unrelated", "connected"])
  for (const order of results.orders) assert.deepEqual(order, ["unrelated", "first", "second"])
  for (const order of results.joins) assert.deepEqual(order, ["unrelated", "joined"])
  await fallback(page, {
    token, mounted: named, admin: pin ? undefined : admin,
  })
  if (pin) assert.ok(polls.length > 0 && polls.every(item => item.protocol === "h2"))
  if (named) assert.ok(polls.every(item => item.path.startsWith("/readers/")))
  console.log("Phoenix WebSocket and LongPoll clients verified independent work, FIFO replies and connection and join policies.")
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await withWorkerBrowser({
    pin: process.env.BLOOD_TEST_SPKI,
    named: process.env.BLOOD_NAMED_SOCKETS === "1",
    topicLimit: process.env.BLOOD_WORK_PER_TOPIC === "2",
    token: process.env.BLOOD_SOCKET_TOKEN,
    admin: process.env.BLOOD_WORK_ADMIN,
  }, run => run(process.env.BLOOD_PORT))
}
