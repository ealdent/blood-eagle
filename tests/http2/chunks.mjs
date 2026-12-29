// Node parses HTTP/1 replies. Inspect raw TLS bytes for pipeline boundaries.
import assert from "node:assert/strict"
import {once} from "node:events"
import https from "node:https"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, exercise} from "./client.mjs"
import {client, connection, raw} from "./negotiation.mjs"

const settings = {BLOOD_STREAMS:"on", BLOOD_RESPONSE_BYTES:"4096"}
const block = "0123456789abcdef".repeat(2048)

async function download(cert, port, h2) {
  const h1 = client(cert, port)
  try {
    const initial = await h1.invoke("/health")
    const denied = await h1.invoke("/export/2", "GET", null, {"x-preview":"deny"})
    assert.equal(denied.status, 403)
    assert.equal(denied.headers["x-example"], "reports")
    assert.equal(denied.headers["transfer-encoding"], undefined)
    const bad = await h1.invoke("/export/nan")
    assert.equal(bad.status, 400)
    assert.equal((await h1.invoke("/export/10", "HEAD")).status, 405)
    const file = await h1.invoke("/export/65")
    assert.equal(file.status, 200)
    assert.equal(file.headers["content-type"], "application/octet-stream")
    assert.equal(file.headers["x-example"], "reports")
    assert.equal(file.headers["content-length"], undefined)
    assert.equal(file.headers["transfer-encoding"], "chunked")
    assert.ok(file.body.equals(Buffer.from(block.repeat(65))))
    assert.equal(initial.socket, file.socket)
    const next = await h1.invoke("/health")
    assert.equal(file.socket, next.socket)
    assert.equal(next.body.toString(), "ok")
    const pipe = await raw(cert, port, ["http/1.1"],
      "GET /export/1 HTTP/1.1\r\nHost: localhost\r\n\r\n" +
      "GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
    assert.match(pipe, /^HTTP\/1\.1 200 /)
    const part = "4000\r\n" + block.slice(0, 16384) + "\r\n"
    assert.ok(pipe.includes("\r\n\r\n" + part.repeat(2) + "0\r\n\r\nHTTP/1.1 200 "))
    assert.ok(pipe.endsWith("\r\n\r\nok"))
    assert.equal((await call(h2, "/health")).status, 200)
  } finally { h1.close() }
}

async function open(cert, port, path) {
  const request = https.get({...connection(cert, port), path, agent:false})
  const [res] = await once(request, "response")
  assert.equal(res.statusCode, 200)
  assert.equal(res.headers["transfer-encoding"], "chunked")
  assert.equal(res.headers["content-length"], undefined)
  let text = ""
  res.setEncoding("utf8")
  res.on("data", data => { text += data })
  const closed = new Promise(resolve => res.once("close", resolve))
  res.on("error", error => assert.equal(error.code, "ECONNRESET"))
  return {res, closed, async until(marker) {
    for (let i = 0; i < 600 && !text.includes(marker); i++) await delay(5)
    assert.ok(text.includes(marker), "missing " + marker + " in " + text.slice(0, 100))
  }}
}

async function feeds(cert, port, h2, process) {
  const a = await open(cert, port, "/events/red")
  const b = await open(cert, port, "/events/blue")
  await a.until("data: red\n\n")
  await b.until(": keepalive\n\n")
  assert.equal((await call(h2, "/publish/red", "POST", "other protocol")).body.toString(), "1")
  await a.until("data: other protocol\n\n")
  a.res.destroy()
  await a.closed
  for (let i = 0; i < 60; ++i) {
    if ((await call(h2, "/publish/red", "POST", "gone")).body.toString() === "0") break
    await delay(10)
  }
  assert.equal((await call(h2, "/publish/red", "POST", "gone")).body.toString(), "0")
  const full = await open(cert, port, "/events/full")
  await full.until("data: full\n\n")
  assert.equal((await call(h2, "/publish/full", "POST", "\n".repeat(8192))).body.toString(), "1")
  await full.closed
  assert.equal(full.res.complete, false)
  assert.equal((await call(h2, "/publish/blue", "POST", "still here")).body.toString(), "1")
  await b.until("data: still here\n\n")
  process.kill("SIGTERM")
  await b.closed
  assert.equal(b.res.complete, true)
}

await bothTransports(async files => {
  if (!files.length) return
  for (const mode of ["--negotiate", "--channels"]) {
    const args = [...files, mode]
    await exercise(args, 5000, async (h2, process, port) => {
      await download(files[0], port, h2)
      await feeds(files[0], port, h2, process)
    }, settings)
    await exercise(args, 5000, async (h2, _, port) => {
      const waiting = await open(files[0], port, "/export/wait")
      assert.equal((await call(h2, "/health")).status, 200)
      await waiting.closed
      assert.equal(waiting.res.complete, false)
      await download(files[0], port, h2)
    }, {...settings, BLOOD_PULL_MS:"700"})
    console.log("Passed negotiated HTTP/1.1 chunking, reuse, pipelining, cross-protocol fanout, timeouts and drain", mode)
  }
})
