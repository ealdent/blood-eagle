// Saturate application work on a single HTTP/2 connection. Negotiated
// HTTP/1 must account for the same queued work and the same reservations.
import assert from "node:assert/strict"
import {once} from "node:events"
import {setTimeout as delay} from "node:timers/promises"
import {constants} from "node:http2"
import {bothTransports, call, exercise} from "./client.mjs"
import {client} from "./negotiation.mjs"
import {available, hold, probe} from "./waiting.mjs"

async function reset(req) {
  assert.equal(req.closed, false)
  const closed = once(req, "close")
  req.close(constants.NGHTTP2_CANCEL)
  await closed
}

async function saturated(s, h1, path) {
  const rejected = await call(s, path)
  assert.equal(rejected.status, 503, path)
  assert.ok(Number(rejected.headers["retry-after"]) > 0)
  if (h1) {
    const other = await h1.invoke(path)
    assert.equal(other.negotiated, "http/1.1")
    assert.equal(other.status, 503)
    assert.equal(other.headers["retry-after"], rejected.headers["retry-after"])
  }
}

async function suite(files, mode, policy) {
  const args = mode ? [...files, mode] : []
  const keyed = policy !== "reserved"
  const reserved = policy !== "keyed"
  await exercise(files, 9000, async (s, _, port) => {
    const h1 = mode && client(files[0], port)
    try {
      const first = hold(s)
      const second = hold(s)
      if (keyed) {
        await probe(s, 1, 0)
        await saturated(s, h1, "/delay/5000")
        await available(s)
      }
      const third = hold(s, 4999)
      const fourth = hold(s, 4999)
      await probe(s, 2, 0)
      await saturated(s, h1, "/delay/4998")
      if (reserved) {
        await available(s)
        if (h1) assert.equal((await h1.invoke("/api/books/9")).status, 200)
      } else { await saturated(s, h1, "/api/books/7") }

      // Downloads use the pull producer and don't need a worker permit.
      const report = await call(s, "/export/1")
      assert.equal(report.status, 200)
      assert.equal(report.body.length, 32768)
      // Cancel both queued requests before releasing the running pair.
      // Queue promotion must never run their application handlers.
      await reset(fourth)
      await reset(keyed ? second : third)
      await probe(s, 2, 0)
      await reset(first)
      await reset(keyed ? third : second)
      await probe(s, 0, 2)
      await available(s)

      if (keyed) {
        // A live waiter advances when the owner leaves, even if it is
        // another stream on the same HTTP/2 connection.
        const head = hold(s)
        const withdrawn = hold(s)
        await probe(s, 1, 2)
        await saturated(s, h1, "/delay/5000")
        await reset(withdrawn)
        // Allow a reactor turn to collect the withdrawn ticket. The
        // original head must still be running when the replacement joins.
        await probe(s, 1, 2)
        const next = hold(s)
        await saturated(s, h1, "/delay/5000")
        await reset(head)
        await probe(s, 1, 3)
        await reset(next)
        await probe(s, 0, 4)
        const completions = []
        const jobs = [1, 2].map(async index => {
          const reply = await call(s, "/delay/40")
          assert.equal(reply.status, 200)
          assert.equal(reply.body.toString(), "done")
          completions.push(index)
        })
        await Promise.all(jobs)
        assert.deepEqual(completions, [1, 2])
      }
    } finally { h1?.close() }
  }, {BLOOD_LINKED: policy, BLOOD_STREAMS: "on"}, args)
  console.log("Mixed worker admission and queue recovery passed", mode ?? "cleartext", policy)
}

async function footprint(s, bytes, refused) {
  const end = performance.now() + 1800
  let observed
  do {
    const {status, headers} = await call(s, "/health")
    assert.equal(status, 200)
    observed = [Number(headers["x-held-bytes"]), Number(headers["x-body-refusals"])]
    if (observed[0] === bytes && observed[1] === refused) return
    await delay(5)
  } while (performance.now() < end)
  assert.deepEqual(observed, [bytes, refused])
}

async function payloads(files, mode) {
  const args = mode ? [...files, mode] : []
  await exercise(files, 9000, async (s, _, port) => {
    const h1 = mode && client(files[0], port)
    const part = Buffer.alloc(4096, 0xfa)
    const post = () => {
      const req = s.request({":path": "/delay/5000", ":method": "POST"})
      req.end(part)
      return req
    }
    try {
      const first = post()
      await probe(s, 1, 0)
      const queued = post()
      await footprint(s, 8192, 0)
      await probe(s, 1, 0)
      const rejected = await call(s, "/echo", "POST", Buffer.from("x"))
      assert.equal(rejected.status, 503)
      assert.ok(Number(rejected.headers["retry-after"]) > 0)
      const refusals = h1 ? 2 : 1
      if (h1) {
        const another = await h1.invoke("/echo", "POST", part)
        assert.equal(another.status, 503)
        assert.equal(another.negotiated, "http/1.1")
        assert.equal(another.headers["retry-after"], rejected.headers["retry-after"])
      }
      await footprint(s, 8192, refusals)
      // A remaining worker slot is still usable without a payload.
      assert.equal((await call(s, "/api/books/7")).status, 200)
      if (h1) assert.equal((await h1.invoke("/api/books/8")).status, 200)
      await reset(queued)
      await footprint(s, 4096, refusals)
      const echo = h1 ? await h1.invoke("/echo", "POST", part) : await call(s, "/echo", "POST", part)
      assert.equal(echo.status, 200)
      assert.deepEqual(echo.body, part)
      await footprint(s, 4096, refusals)
      await reset(first)
      await probe(s, 0, 1)
      await footprint(s, 0, refusals)
      const full = Buffer.alloc(8192, 0x8b)
      assert.deepEqual((await call(s, "/echo", "POST", full)).body, full)
      await footprint(s, 0, refusals)
      assert.equal((await call(s, "/echo", "POST", Buffer.alloc(8193))).status, 503)
      await footprint(s, 0, refusals + 1)
    } finally { h1?.close() }
  }, {BLOOD_LINKED: "payload"}, args)
  console.log("Admitted payloads share one budget and leave bodyless requests available", mode ?? "cleartext")
}

await bothTransports(async files => {
  for (const mode of files.length ? ["--negotiate", "--channels"] : [null]) {
    await payloads(files, mode)
    for (const policy of ["keyed", "reserved", "both"]) await suite(files, mode, policy)
  }
})
