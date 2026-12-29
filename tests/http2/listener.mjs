import {observeWaits, probe} from "./waiting.mjs"
import {admission, bodyExpiry} from "./bodies.mjs"
import {negotiate} from "./negotiation.mjs"
import {pending} from "./pending.mjs"
import assert from "node:assert/strict"
import {once} from "node:events"
import http2 from "node:http2"
import tls from "node:tls"
import {readFileSync} from "node:fs"
import {setTimeout as delay} from "node:timers/promises"
import {call, exercise, connect, bothTransports} from "./client.mjs"

async function basic(s) {
  let answer = await call(s, "/api/books/42?edition=2")
  assert.equal(answer.status, 200)
  assert.deepEqual(JSON.parse(answer.body), {id: 42, query: "edition=2"})
  assert.ok(answer.headers["x-request-id"])
  const head = await call(s, "/api/books/42?edition=2", "HEAD")
  assert.equal(head.status, 200)
  assert.equal(head.body.length, 0)
  assert.equal(Number(head.headers["content-length"]), answer.body.length)
  assert.equal((await call(s, "/missing")).status, 404)
  assert.equal((await call(s, "/empty")).status, 204)
  const wrong = await call(s, "/echo")
  assert.equal(wrong.status, 405)
  assert.match(wrong.headers.allow, /POST/)
  const cookies = await call(s, "/session", "GET", null, {cookie: ["a=7", "b=8"]})
  assert.equal(cookies.body.toString(), "a=7; b=8")
  assert.equal(cookies.headers["set-cookie"].length, 2)

  const binary = Buffer.alloc(104857, 0x90)
  const echoed = await call(s, "/echo", "POST", binary)
  assert.equal(echoed.status, 200)
  assert.deepEqual(echoed.body, binary)
  assert.equal((await call(s, "/echo", "POST", Buffer.alloc(131073))).status, 413)
  assert.equal((await call(s, "/health")).status, 200)
}

// Exercise both completed DATA and trailing HEADERS paths. Payload
// budgets count entity bytes. Padding consumes flow-control credit only.
async function paddedUpload(files, port) {
  const connection = connect(files, port, http2.constants.PADDING_STRATEGY_MAX)
  try {
    await once(connection, "connect")
    const full = Buffer.alloc(131072)
    for (let i = 0; i < full.length; i++) full[i] = i % 251
    const stream = connection.request({
      ":method": "POST", ":path": "/echo", "content-length": String(full.length),
    }, {waitForTrailers: true})
    const chunks = []
    stream.on("data", bytes => chunks.push(bytes))
    stream.once("wantTrailers", () => stream.sendTrailers({"x-finished": "ok"}))
    const response = once(stream, "response")
    const ended = once(stream, "end")
    // Two complete stream windows, including an odd last byte before
    // trailers. The sibling must be usable between upload writes.
    stream.write(full.subarray(0, 65535))
    assert.equal((await call(connection, "/health")).status, 200)
    stream.write(full.subarray(65535, -1))
    stream.end(full.subarray(-1))
    const [headers] = await response
    assert.equal(headers[":status"], 200)
    await ended
    assert.deepEqual(Buffer.concat(chunks), full)
    assert.equal((await call(connection, "/health")).status, 200)
  } finally { connection.destroy() }
}

async function concurrent(s) {
  let finished = false
  const slow = call(s, "/delay/1800").then(reply => {
    finished = true
    assert.equal(reply.status, 200)
  })
  await probe(s, 1)
  assert.equal((await call(s, "/api/books/7")).status, 200)
  assert.ok(!finished, "a fast stream had to wait for an unrelated slow stream")
  const second = call(s, "/delay/1200")
  await probe(s, 2)
  const full = await call(s, "/api/books/7")
  assert.equal(full.status, 503)
  assert.equal(full.headers["retry-after"], "1")
  assert.equal((await second).status, 200)
  await slow
  assert.equal((await call(s, "/api/books/7")).status, 200)

  const cancel = s.request({":path": "/delay/250"})
  cancel.end()
  await call(s, "/health")
  cancel.close(http2.constants.NGHTTP2_CANCEL)
  assert.equal((await call(s, "/api/books/8")).status, 200)
  await delay(300)
  assert.deepEqual(JSON.parse((await call(s, "/api/books/9")).body), {id: 9, query: ""})
}

async function isolation(s, files, port) {
  // Close an entire connection with a job running. The first stream on
  // the replacement has the same stream ID. It must receive its own reply.
  const other = connect(files, port)
  try {
    await once(other, "connect")
    const abandoned = other.request({":path": "/delay/150"})
    abandoned.on("error", () => {})
    abandoned.end()
    assert.equal((await call(other, "/health")).status, 200)
  } finally {
    other.destroy()
  }
  const replacement = connect(files, port)
  try {
    await once(replacement, "connect")
    const sent = performance.now()
    const response = await call(replacement, "/delay/300")
    assert.ok(performance.now() - sent >= 260, "replacement received the old connection's response")
    assert.equal(response.status, 200)
    assert.equal(response.body.toString(), "done")
    assert.deepEqual(JSON.parse((await call(replacement, "/api/books/123")).body), {id: 123, query: ""})
  } finally {
    replacement.destroy()
  }
  // Do not let close() send END_STREAM before the reset.
  const upload = s.request({":path": "/echo", ":method": "POST"}, {waitForTrailers: true})
  upload.write("unfinished")
  assert.equal((await call(s, "/api/books/17")).status, 200)
  upload.close(http2.constants.NGHTTP2_CANCEL)
  const ids = new Set()
  const batch = Array.from({length: 48}, () => call(s, "/health"))
  for (const reply of await Promise.all(batch)) {
    assert.equal(reply.status, 200)
    ids.add(reply.headers["x-request-id"])
  }
  assert.equal(ids.size, batch.length)
}

async function requireH2(files, port) {
  for (const ALPNProtocols of [undefined, ["http/1.1"]]) {
    const attempt = tls.connect({
      port, host: "127.0.0.1", servername: "localhost", ca: readFileSync(files[0]),
      minVersion: "TLSv1.3", ALPNProtocols
    })
    const chunks = []
    attempt.on("data", bytes => chunks.push(bytes))
    attempt.on("error", err => {
      if (!["ECONNRESET", "ERR_SSL_TLSV1_ALERT_NO_APPLICATION_PROTOCOL"].includes(err.code)) throw err
    })
    await new Promise((resolve, reject) => {
      attempt.on("close", resolve)
      attempt.setTimeout(5000, () => { attempt.destroy(); reject(new Error("protocol mismatch stayed open")) })
    })
    assert.equal(chunks.length, 0, "sent H2 data without negotiating h2")
  }
}

async function suite(files) {
  await exercise(files, 10000, async (s, child, port) => {
    if (files.length) await requireH2(files, port)
    await basic(s)
    await admission(s)
    await paddedUpload(files, port)
    await concurrent(s)
    await isolation(s, files, port)
    let drained = false
    s.on("goaway", code => { assert.equal(code, 0); drained = true })
    const request = call(s, "/delay/800")
    await probe(s, 1)
    assert.ok(child.kill("SIGTERM"))
    assert.equal((await request).status, 200)
    assert.ok(drained)
  }, observeWaits)
  await exercise(files, 120, async s => {
    assert.equal((await call(s, "/delay/320")).status, 504)
    assert.equal((await call(s, "/api/books/8")).status, 200)
    await delay(280)
    assert.equal((await call(s, "/api/books/8")).status, 200)
  })
  await exercise(files, 5000, bodyExpiry, {BLOOD_BODY_MS: "300"})
  if (files.length) await negotiate(files)
  for (const mode of files.length ? ["--negotiate", "--channels"] : [null]) await pending(files, mode)
  console.log("passed HTTP/2 " + (files.length ? "TLS 1.3" : "cleartext"))
}

await bothTransports(suite)
