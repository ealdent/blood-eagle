// Two different HTTP/2 connections fill a single listener's pending budget.
import assert from "node:assert/strict"
import {once} from "node:events"
import {constants} from "node:http2"
import {setTimeout as delay} from "node:timers/promises"
import {call, connect, exercise} from "./client.mjs"
import {early} from "./bodies.mjs"
import {client} from "./negotiation.mjs"

const part = Buffer.alloc(131072, 0x93)
const probe = s => call(s, "/api/books/7").then(r => assert.equal(r.status, 200))

async function park(s, data) {
  // Without waitForTrailers Node sends an empty END_STREAM before CANCEL.
  // Those are complete requests and eight at once can fill both workers.
  const req = s.request({":method": "POST", ":path": "/echo"}, {
    endStream: false, waitForTrailers: true,
  })
  const notices = []
  req.on("response", h => notices.push(h[":status"]))
  req.resume()
  await new Promise((resolve, reject) => req.write(data, err => err ? reject(err) : resolve()))
  // The later GET makes sure the listener consumed all preceding DATA.
  await probe(s)
  assert.deepEqual(notices, [])
  return req
}

async function full(s) {
  await early(s, 1, 503)
  await early(s, undefined, 503, Buffer.from("x"))
  const reply = await call(s, "/echo", "POST", Buffer.from("x"))
  assert.equal(reply.status, 503)
  assert.equal(reply.headers["retry-after"], "1")
  assert.equal(reply.headers["cache-control"], "no-store")
  await early(s, part.length + 1, 413)
  await probe(s)
}

async function reset(req) {
  const done = once(req, "close")
  req.close(constants.NGHTTP2_CANCEL)
  await done
}

async function reclaimed(s) {
  // Peers close on independent turns. Retry until the other peer is gone.
  const end = performance.now() + 2000
  do {
    const result = await call(s, "/echo", "POST", part, {"content-length": part.length})
    if (result.status === 200) {
      assert.deepEqual(result.body, part)
      return
    }
    assert.equal(result.status, 503)
    await delay(5)
  } while (performance.now() < end)
  assert.fail("a closed peer kept its bytes")
}

// Keep the original stream and connection open until the server replies.
// Even one leaked byte would prevent a full-size eighth upload afterwards.
async function afterExpiry() {
  await exercise([], 10000, async s => {
    const stalled = s.request({":method": "POST", ":path": "/echo"}, {endStream: false})
    const response = once(stalled, "response", {signal: AbortSignal.timeout(8000)})
    stalled.resume()
    stalled.write("x")
    await probe(s)
    const [headers] = await response
    assert.equal(headers[":status"], 408)
    stalled.close()
    const held = []
    try {
      for (let i = 0; i < 7; ++i) held.push(await park(s, part))
      const final = await call(s, "/echo", "POST", part)
      assert.equal(final.status, 200)
      assert.deepEqual(final.body, part)
      assert.ok(held.every(req => !req.closed))
    } finally {
      for (const req of held) if (!req.closed) await reset(req)
    }
  }, {BLOOD_H2_PENDING_BYTES: String(8 * part.length), BLOOD_BODY_MS: "3000"})
}

export async function pending(files, mode) {
  if (!files.length) await afterExpiry()
  await exercise(files, 20000, async (s, _, port) => {
    const other = connect(files, port)
    const h1 = mode && client(files[0], port)
    const held = []
    try {
      await once(other, "connect")
      for (let i = 0; i < 4; ++i) {
        held.push(await park(s, part))
        await park(other, part)
      }
      await full(s)
      await full(other)
      if (h1) {
        const samePort = await h1.invoke("/echo", "POST", Buffer.from("h1"))
        assert.equal(samePort.negotiated, "http/1.1")
        assert.equal(samePort.status, 200)
        assert.equal(samePort.body.toString(), "h1")
      }

      await reset(held.pop())
      await probe(s)
      // Fill the returned space with an incomplete stream in two pieces.
      const tail = await park(other, part.subarray(0, part.length - 1))
      await early(s, 2, 503)
      const accepted = await call(s, "/echo", "POST", Buffer.from("a"))
      assert.equal(accepted.status, 200)
      assert.equal(accepted.body.toString(), "a")
      tail.write(part.subarray(part.length - 1))
      await probe(other)
      await full(s)

      const gone = once(other, "close")
      other.destroy()
      await gone
      await reclaimed(s)
      // The other peer held five streams. Refill all five, checking both
      // for leaks and for any double credit that would let a sixth through.
      for (let i = 0; i < 5; ++i) held.push(await park(s, part))
      await full(s)
      for (const req of held) await reset(req)
      await probe(s)
      await reclaimed(s)
    } finally {
      h1?.close()
      other.destroy()
    }
  }, {BLOOD_H2_PENDING_BYTES: String(8 * part.length), BLOOD_BODY_MS: "30000"}, mode ? [...files, mode] : files)
  console.log("Shared HTTP/2 input budget passed", mode ?? "cleartext")
}
