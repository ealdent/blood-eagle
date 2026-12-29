// Exercise deferred authorization and channel work over multiplexed TLS.
import assert from "node:assert/strict"
import {createHash, randomBytes, X509Certificate} from "node:crypto"
import {once} from "node:events"
import {readFileSync} from "node:fs"
import {constants} from "node:http2"
import {request as upgrade} from "node:https"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, connect, exercise} from "../http2/client.mjs"

const target = "/socket/longpoll?vsn=2.0.0&name="
const secret = randomBytes(32).toString("base64url")
const credentials = {"x-phoenix-authtoken": secret}
const session = token => ({"x-phoenix-longpoll-token": token})

async function stats(s, check = () => true) {
  const end = performance.now() + 3000
  do {
    const reply = await call(s, "/stats")
    assert.equal(reply.status, 200)
    const sample = JSON.parse(reply.body)
    if (check(sample)) return sample
    await delay(10)
  } while (performance.now() < end)
  throw new Error("channel worker state did not converge")
}

async function poll(s, name, headers, packet) {
  const reply = packet
    ? await call(s, target + name, "POST", JSON.stringify(packet), headers)
    : await call(s, target + name, "GET", null, headers)
  assert.equal(reply.status, 200)
  assert.equal(reply.headers["cache-control"], "no-store")
  return JSON.parse(reply.body)
}

async function open(s, name) {
  const result = await poll(s, name, credentials)
  assert.equal(result.status, 410)
  assert.equal(result.token.length, 32)
  return result.token
}

async function send(s, token, packet) {
  const result = await poll(s, "reader", session(token), packet)
  assert.equal(result.status, 200)
}

async function receive(s, token, ref, response = {}) {
  let result
  for (let attempt = 0; attempt < 5; attempt++) {
    result = await poll(s, "reader", session(token))
    if (result.status !== 204) break
  }
  assert.equal(result.status, 200)
  const [, id, , event, reply] = JSON.parse(result.messages[0])
  assert.deepEqual([id, event, reply.status], [ref, "phx_reply", "ok"])
  assert.deepEqual(reply.response, response)
}

async function boundedPolls(s, port) {
  // A 253-byte host and explicit port give a 267-byte Origin. Its
  // reflected header allows a blank failure but no new token under 512.
  const host = ("a".repeat(63) + ".").repeat(3) + "z".repeat(61) + ":65432"
  const oversized = await call(s, target + "reader", "GET", null, {
    ...credentials, ":authority": host, origin: "https://" + host,
  })
  assert.equal(oversized.status, 200)
  assert.equal(oversized.headers["access-control-allow-origin"], "https://" + host)
  assert.deepEqual(JSON.parse(oversized.body), {status: 500, token: "", messages: []})
  const denied = await call(s, target + "reader", "GET", null, {...credentials, origin: "http://localhost:" + port})
  assert.equal(denied.status, 403)
  const token = await open(s, "reader")
  const path = target + "reader"
  const headers = session(token)
  const beats = Array.from({length: 12}, (_, i) => [null, String(i), "phoenix", "heartbeat", {}])
  const posted = await call(s, path, "POST", beats.map(row => JSON.stringify(row)).join("\n"), {
    ...headers, "content-type": "application/x-ndjson",
  })
  assert.equal(posted.status, 200)
  assert.equal(JSON.parse(posted.body).status, 200)
  const invalid = await call(s, path, "GET", null, {...headers, origin: "http://localhost:" + port})
  assert.equal(invalid.status, 403)
  const received = []
  let previous = 0
  let pages = 0
  while (received.length < beats.length) {
    const origin = pages++ % 2 ? "https://localhost:" + port : undefined
    const reply = await call(s, path, "GET", null, origin ? {...headers, origin} : headers)
    assert.equal(reply.status, 200)
    assert.equal(reply.headers["access-control-allow-origin"], origin)
    assert.equal(reply.headers["content-length"], String(reply.body.length))
    const page = JSON.parse(reply.body)
    assert.deepEqual([page.status, page.token], [200, token])
    assert.ok(page.messages.length > 0 && page.messages.length < beats.length)
    // The endpoint charges the canonical HTTP head before HTTP/2 header
    // compression. These pages all use three Content-Length digits.
    let charge = Buffer.byteLength("HTTP/1.1 200 OK\r\n\r\n") + reply.body.length
    for (const [name, value] of Object.entries(reply.headers)) {
      if (!name.startsWith(":")) charge += Buffer.byteLength(name + ": " + value + "\r\n")
    }
    assert.ok(charge <= 512)
    if (previous) assert.ok(previous + 1 + Buffer.byteLength(JSON.stringify(page.messages[0])) > 512)
    previous = charge
    for (const item of page.messages) {
      const [join, ref, topic, event, result] = JSON.parse(item)
      assert.deepEqual([join, topic, event, result], [null, "phoenix", "phx_reply", {status: "ok", response: {}}])
      received.push(ref)
    }
  }
  assert.deepEqual(received, beats.map(row => row[1]))

  // A single oversized response retires only its session. The connection
  // and another poll session must still carry ordinary traffic.
  const other = await open(s, "another")
  await send(s, token, [null, "x".repeat(240), "phoenix", "heartbeat", {}])
  assert.deepEqual(await poll(s, "reader", headers), {status: 500, token: "", messages: []})
  assert.deepEqual(await poll(s, "reader", headers), {status: 410, token: "", messages: []})
  await send(s, other, [null, "still", "phoenix", "heartbeat", {}])
  await receive(s, other, "still")
  assert.equal((await call(s, "/health")).status, 200)
  console.log("HTTP/2 long polls kept ordered pages within 512 bytes with and without Origin.")
}

async function mounts(s) {
  const path = "/readers/ada/socket/longpoll?vsn=2.0.0&reader=ignored"
  const conflict = await call(s, path + "&name=wrong", "GET", null, credentials)
  assert.equal(JSON.parse(conflict.body).status, 403)
  const noQuery = await call(s, "/readers/lee/socket/longpoll", "GET", null, credentials)
  assert.equal(JSON.parse(noQuery.body).status, 410)
  const opened = await call(s, path, "GET", null, credentials)
  const {token, status} = JSON.parse(opened.body)
  assert.equal(status, 410)
  assert.equal(token.length, 32)

  const packet = JSON.stringify(["1", "1", "room:fast", "phx_join", {label: "mounted"}])
  for (const wrong of ["/socket/longpoll", "/readers/bob/socket/longpoll", "/readers/Ada/socket/longpoll"]) {
    for (const method of ["POST", "GET"]) {
      const result = await call(s, wrong, method, method === "POST" ? packet : null, session(token))
      const parsed = JSON.parse(result.body)
      assert.deepEqual([parsed.status, parsed.token, parsed.messages], [403, "", []])
    }
  }
  const post = await call(s, path, "POST", packet, session(token))
  assert.equal(JSON.parse(post.body).status, 200)
  const result = await call(s, path, "GET", null, session(token))
  const [first] = JSON.parse(result.body).messages
  assert.deepEqual(JSON.parse(first)[4].response, {reader: "ada", label: "mounted"})
  console.log("Named HTTP/2 polls kept deferred admission and session tokens bound to their exact paths.")
}

async function admission(s, files, port) {
  for (const [name, headers] of [["reader", {}], ["blocked_connect", credentials], ["restricted_connect", credentials]]) {
    const rejected = await poll(s, name, headers)
    assert.deepEqual([rejected.status, rejected.token], [403, ""])
  }
  const reader = await open(s, "reader&edition=large")
  const before = await stats(s)
  const delayed = open(s, "delayed&connect_delay=1600")
  const waiting = s.request({":path": target + "old&connect_delay=4500", ...credentials})
  let released = false
  waiting.on("response", () => { released = true })
  waiting.end()
  await stats(s, data => data.connecting === 2 && data.active === 2)
  const full = await poll(s, "busy", credentials)
  assert.deepEqual([full.status, full.token], [500, ""])
  await send(s, reader, [null, "alive", "phoenix", "heartbeat", {}])
  await receive(s, reader, "alive")
  assert.equal((await stats(s)).connecting, 2)
  waiting.close(constants.NGHTTP2_CANCEL)
  await stats(s, data => data.connecting === 1 && data.cancelled === before.cancelled + 1)
  assert.equal(released, false)
  assert.notEqual(reader, await open(s, "old"))
  assert.equal((await stats(s)).connecting, 1)
  const other = await delayed
  assert.notEqual(other, reader)
  assert.equal((await stats(s)).connecting, 0)

  // Losing the whole h2 connection must retire the corresponding ticket.
  const lost = connect(files, port)
  await once(lost, "connect")
  const stale = lost.request({":path": target + "gone&connect_delay=4500", ...credentials})
  stale.on("error", () => {})
  stale.end()
  await stats(s, data => data.connecting === 1)
  const closed = once(lost, "close")
  lost.destroy()
  await closed
  await stats(s, data => data.connecting === 0 && data.cancelled === before.cancelled + 2)

  await send(s, reader, ["j", "j", "room:slow", "phx_join", {delay: 750, label: "private"}])
  await stats(s, data => data.joining === 1)
  await send(s, other, [null, "free", "phoenix", "heartbeat", {}])
  await receive(s, other, "free")
  assert.equal((await stats(s)).joining, 1)
  await receive(s, reader, "j", {reader: "reader", label: "private"})
  await send(s, reader, ["j", "event", "room:slow", "lookup", {delay: 750, label: "worker"}])
  await stats(s, data => data.active === 1)
  await send(s, reader, [null, "quick", "phoenix", "heartbeat", {}])
  await receive(s, reader, "quick")
  assert.equal((await stats(s)).active, 1)
  await receive(s, reader, "event", {reader: "reader", label: "worker"})
  await send(s, reader, ["j", "preference", "room:slow", "lookup", {use_preference: true, large_print: false}])
  await receive(s, reader, "preference", {reader: "reader", label: "Large print"})
}

const readerOrigin = "https://desk.invalid"

async function namedOrigins(s) {
  const path = "/readers/owner/socket/longpoll"
  const allowed = {...credentials, origin: readerOrigin}
  const preflight = await call(s, path, "OPTIONS", null, allowed)
  assert.equal(preflight.status, 204)
  assert.equal(preflight.headers["access-control-allow-origin"], readerOrigin)
  assert.equal((await call(s, target + "owner", "GET", null, allowed)).status, 403)
  const {status, token} = JSON.parse((await call(s, path, "GET", null, allowed)).body)
  assert.equal(status, 410)
  assert.ok(token)
  const bound = {...session(token), origin: readerOrigin}
  const beat = JSON.stringify([null, "desk", "phoenix", "heartbeat", {}])
  for (const method of ["OPTIONS", "POST", "GET"]) {
    const result = await call(s, path, method, method === "POST" ? beat : null, session(token))
    assert.equal(result.status, 403)
    assert.equal(result.headers["access-control-allow-origin"], undefined)
  }
  assert.equal(JSON.parse((await call(s, path, "POST", beat, bound)).body).status, 200)
  const messages = JSON.parse((await call(s, path, "GET", null, bound)).body).messages
  assert.equal(messages.length, 1)
  assert.equal(JSON.parse(messages[0])[1], "desk")
  console.log("HTTP/2 selected the named mount's origin rules before issuing or resuming a poll token.")
}

async function websocket(files, port, i, reader = false) {
  const prefix = reader ? "/readers/w" + i + "/socket" : "/socket"
  const req = upgrade({
    host: "localhost", port, family: 4, ca: readFileSync(files[0]), agent: false,
    minVersion: "TLSv1.3", ALPNProtocols: ["http/1.1"], path: prefix + "/websocket?vsn=2.0.0&name=w" + i,
    headers: {
      Connection: "Upgrade", Upgrade: "websocket", Origin: reader ? readerOrigin : "https://localhost:" + port,
      "Sec-WebSocket-Key": randomBytes(16).toString("base64"), "Sec-WebSocket-Version": "13",
      "Sec-WebSocket-Protocol": "phoenix, base64url.bearer.phx." + Buffer.from(secret).toString("base64url"),
    },
  })
  const upgraded = once(req, "upgrade")
  req.on("response", response => req.destroy(new Error("unexpected upgrade status " + response.statusCode)))
  req.end()
  const [reply, socket, head] = await upgraded
  assert.equal(reply.statusCode, 101)
  assert.equal(reply.headers["sec-websocket-protocol"], "phoenix")
  const chunks = [head]
  socket.on("data", chunk => chunks.push(chunk))
  return {
    closed: once(socket, "end").then(() => Buffer.concat(chunks)),
    received: () => Buffer.concat(chunks),
    send(message, opcode = 1) {
      const payload = Buffer.from(opcode === 1 ? JSON.stringify(message) : message)
      assert.ok(payload.length < 126)
      const mask = randomBytes(4)
      for (let i = 0; i < payload.length; ++i) payload[i] ^= mask[i % 4]
      socket.write(Buffer.concat([Buffer.from([0x80 | opcode, 0x80 | payload.length]), mask, payload]))
    },
  }
}

async function controls(files, s, port) {
  // Exercise forwarding through the worker adapter. A client Ping is
  // acknowledged before the application requests a 1008 close.
  const listener = await websocket(files, port, 8)
  listener.send("close", 9)
  const closed = await listener.closed
  assert.deepEqual(closed, Buffer.concat([Buffer.from([138, 5]), Buffer.from("close"), Buffer.from([136, 2, 3, 240])]))

  // A wakeup to queue a Ping must not be treated as an expired socket.
  // Keep a worker join in flight across at least one probe and reply.
  const joining = await websocket(files, port, 7)
  joining.send(["j", "join", "room:slow", "phx_join", {delay: 1500, label: "probing"}])
  let offset = 0, answered = 0
  const joinDeadline = performance.now() + 5000
  for (;;) {
    assert.ok(performance.now() < joinDeadline, "join lost during an idle probe")
    const input = joining.received()
    if (input.length < offset + 2 || input.length < offset + 2 + input[offset + 1]) {
      await delay(10)
      continue
    }
    const opcode = input[offset], count = input[offset + 1]
    assert.ok(count < 126)
    const body = input.subarray(offset + 2, offset + 2 + count)
    offset += 2 + count
    if (opcode === 137) {
      joining.send(body, 10)
      answered++
      continue
    }
    assert.equal(opcode, 129)
    const [joinRef, ref, , event, reply] = JSON.parse(body)
    assert.deepEqual([joinRef, ref, event, reply.status], ["j", "join", "phx_reply", "ok"])
    assert.ok(answered > 0)
    break
  }
  joining.send([3, 232], 8)
  await joining.closed

  const reader = await open(s, "active")
  const pending = await websocket(files, port, 9)
  const until = performance.now() + 4000
  while (pending.received().length < 6) {
    assert.ok(performance.now() < until, "waiting for a probe")
    await delay(10)
  }
  // Let the probe go unanswered. HTTP/2 remains available on the same port.
  await send(s, reader, [null, "active", "phoenix", "heartbeat", {}])
  await receive(s, reader, "active")
  assert.deepEqual(await pending.closed, Buffer.from([137, 4, 0, 0, 0, 1, 136, 2, 3, 233]))
  console.log("WebSocket controls reached the application and idle WSS expiry kept HTTP/2 available.")
}

async function paced(files, s, child, port) {
  // The upgrades and a pending HTTP/2 poll share one owner. Hold the
  // sockets open after the poll has expired, without admitting new work.
  const clients = []
  await namedOrigins(s)
  for (let i = 0; i < 5; ++i) clients.push(await websocket(files, port, i, i === 4))
  const headers = session(await open(s, "parked"))
  // Hold the last socket's admission past the signal but before the final
  // batch. It must receive only a close, even if its worker returns early.
  clients.at(-1).send(["j", "j", "room:slow", "phx_join", {delay: 500, label: "pending"}])
  await stats(s, data => data.joining === 1 && data.active === 1)
  const requests = [poll(s, "parked", headers), poll(s, "parked", headers)]
  assert.deepEqual(await Promise.race(requests), {status: 500, token: "", messages: []})
  const start = performance.now()
  assert.ok(child.kill("SIGTERM"))
  const replies = await Promise.all(requests)
  assert.deepEqual(replies.find(r => r.status !== 500), {status: 410, token: "", messages: []})
  const frames = await Promise.all(clients.map(c => c.closed))
  assert.ok(performance.now() - start >= 800, "close batches arrived too soon")
  for (const frame of frames) assert.deepEqual(frame, Buffer.from([0x88, 2, 3, 233])) // close 1001
}

async function browser(files, options) {
  const {withWorkerBrowser} = await import("./worker_client.mjs")
  const key = new X509Certificate(readFileSync(files[0])).publicKey.export({type: "spki", format: "der"})
  const digest = createHash("sha256").update(key).digest("base64")
  await withWorkerBrowser({pin: digest, token: secret, named: true}, run =>
    exercise(files, 10000, async (_, __, port) => {
      let timer
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error("worker browser checks timed out")), 36000)
      })
      try {
        await Promise.race([run(port), timeout])
      } finally {
        clearTimeout(timer)
      }
    }, options))
}

await bothTransports(async files => {
  if (!files.length) return
  await exercise(files, 10000, (s, _, port) => boundedPolls(s, port), {
    BLOOD_SOCKET_TOKEN: secret, BLOOD_H2_RESPONSE_BYTES: "512",
  })
  const probes = {
    BLOOD_SOCKET_TOKEN: secret, BLOOD_WS_CONTROLS: "1", BLOOD_WS_PING_MS: "250", BLOOD_WS_PONG_MS: "900",
  }
  await exercise(files, 10000, async (s, _, port) => {
    await mounts(s)
    await admission(s, files, port)
  }, probes)
  // Use a fresh listener with a separate watchdog. The stock client
  // must keep its polls alive by reading through slow worker calls.
  if (process.argv.includes("--browser")) {
    await browser(files, {
      ...probes, BLOOD_POLL_RECEIVE_IDLE_MS: "3000", BLOOD_POLL_DISPATCH: "8",
      BLOOD_POLL_PENDING_JSON_VALUES: "0",
    })
  }
  await exercise(files, 10000, async (s, child) => {
    const waiting = s.request({":path": target + "stopping&connect_delay=4500", ...credentials})
    const body = []
    waiting.on("data", bytes => body.push(bytes))
    waiting.on("error", () => {})
    waiting.end()
    await stats(s, data => data.connecting === 1 && data.active === 1)
    const closed = once(waiting, "close").catch(() => {})
    assert.ok(child.kill("SIGTERM"))
    await closed
    assert.doesNotMatch(Buffer.concat(body).toString(), /"token":"[^"]+"/)
  }, {BLOOD_SOCKET_TOKEN: secret})
  await exercise(files, 10000, (s, _, port) => controls(files, s, port), {
    BLOOD_SOCKET_TOKEN: secret, BLOOD_WS_CONTROLS: "1", BLOOD_WS_PING_MS: "600", BLOOD_WS_PONG_MS: "800",
  })
  await exercise(files, 10000, (s, child, port) => paced(files, s, child, port), {
    BLOOD_SOCKET_TOKEN: secret, BLOOD_READER_ORIGIN: readerOrigin,
    BLOOD_WS_DRAIN_BATCH: "2", BLOOD_WS_DRAIN_INTERVAL_MS: "500", BLOOD_DRAIN_MS: "4000",
  })
  console.log("Negotiated workers passed admission, h2 reset, loss, independent replies and staged WSS drain.")
})
