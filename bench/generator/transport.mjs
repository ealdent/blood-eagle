// Measure the generated response as seen by an independent Node client.
import assert from "node:assert/strict"
import { once } from "node:events"
import { readFileSync } from "node:fs"
import http from "node:http"
import https from "node:https"
import http2 from "node:http2"
import { join } from "node:path"
import { createSecureContext } from "node:tls"
import { gunzipSync } from "node:zlib"

const [folder, ...args] = process.argv.slice(2)
const [plain, encrypted, rounds, duration, parallel, handshakes] = args.map(Number)
const secureContext = createSecureContext({ ca: readFileSync(join(folder, "ca.pem")), minVersion: "TLSv1.3" })
const wire = { host: "127.0.0.1", servername: "localhost", secureContext }
const agents = { http, https }
const clock = () => performance.now()
const ok = Buffer.from("ok")
let document
function verify(test, body, headers) {
  if (test !== "html") {
    assert.ok(body.equals(ok))
  } else {
    assert.equal(headers["content-encoding"], "gzip")
    if (!document) {
      assert.ok(gunzipSync(body).includes('class="be-voyage"'))
      document = body
    }
    assert.ok(body.equals(document))
  }
}

// Agent.reuseSocket sets req.reusedSocket on a free-list hit. Assigning
// a socket straight to a queued request can skip that hook. Count the
// first actual response on each connection, including queued work.
const connections = new WeakSet()
const opened = { http: 0, https: 0, h2: 0 }

async function session(protocol, test) {
  const path = test === "html" ? "/" : "/health"
  const headers = test === "html" ? {accept: "text/html", "accept-encoding": "gzip"} : {}
  const client = protocol === "h2"
    ? http2.connect("https://localhost:" + encrypted, { ...wire, family: 4 })
    : new agents[protocol].Agent({ keepAlive: true, maxSockets: parallel, maxCachedSessions: 0 })
  if (protocol === "h2") {
    await once(client, "connect")
    assert.equal(client.alpnProtocol, "h2")
    assert.ok(client.socket.authorized && !client.socket.isSessionReused())
    opened[protocol]++
  }
  const port = protocol === "http" ? plain : encrypted
  const options = {
    ...wire, port, path, ALPNProtocols: ["http/1.1"], agent: client,
    headers: { ...headers, host: "localhost:" + port }
  }
  const request = () => new Promise((resolve, reject) => {
    const chunks = []
    function consume(response, meta) {
      response.on("data", chunk => chunks.push(chunk))
      response.on("aborted", () => reject(new Error("aborted response")))
      response.on("error", reject)
      response.on("end", () => {
        try {
          verify(test, Buffer.concat(chunks), meta)
          resolve()
        } catch (error) { reject(error) }
      })
    }
    if (protocol === "h2") {
      const stream = client.request({ ":path": path, ...headers })
      stream.once("error", reject)
      stream.once("response", meta => {
        assert.equal(meta[":status"], 200)
        consume(stream, meta)
      })
      stream.end()
    } else {
      const req = agents[protocol].get(options, response => {
        assert.equal(response.statusCode, 200)
        if (!connections.has(response.socket)) {
          connections.add(response.socket)
          opened[protocol]++
          if (protocol === "https") {
            assert.ok(response.socket.authorized && !response.socket.isSessionReused())
            assert.equal(response.socket.alpnProtocol, "http/1.1")
          }
        }
        consume(response, response.headers)
      })
      req.once("error", reject)
    }
  })
  return { request, close: () => client.destroy() }
}

const runs = []
function record(round, test, protocol, samples, start, before) {
  const elapsed = clock() - start
  samples.sort((a, b) => a - b)
  const quantile = f => samples[Math.ceil(samples.length * f) - 1]
  runs.push({
    round, test, protocol, count: samples.length, opened: opened[protocol] - before,
    elapsed_ms: elapsed, requests_per_s: samples.length * 1000 / elapsed,
    median_ms: quantile(.5), p95_ms: quantile(.95), max_ms: quantile(1)
  })
}
async function fresh(protocol) {
  const start = clock()
  const client = await session(protocol, "new")
  try {
    await client.request()
    return clock() - start
  } finally { client.close() }
}

async function measure(round, test, protocol) {
  const samples = []
  if (test === "new") {
    for (let i = 0; i < 3; i++) await fresh(protocol)
    const before = opened[protocol]
    const start = clock()
    for (let i = 0; i < handshakes; i++) samples.push(await fresh(protocol))
    assert.equal(opened[protocol] - before, handshakes)
    record(round, test, protocol, samples, start, before)
    return
  }
  const client = await session(protocol, test)
  async function window(ms, timed) {
    const end = clock() + ms
    await Promise.all(Array.from({length: parallel}, async () => {
      do {
        const start = clock()
        await client.request()
        if (timed) samples.push(clock() - start)
      } while (clock() < end)
    }))
  }
  try {
    await window(300, false)
    const before = opened[protocol]
    const start = clock()
    await window(duration, true)
    record(round, test, protocol, samples, start, before)
  } finally { client.close() }
}
const protocols = ["http", "https", "h2"]
for (let i = 0; i < rounds; i++) {
  for (const [index, test] of ["new", "health", "html"].entries()) {
    const offset = (i + index) % 3
    const order = protocols.slice(offset).concat(protocols.slice(0, offset))
    if (Math.floor(i / 3) % 2) order.reverse()
    for (const protocol of order) await measure(i, test, protocol)
  }
}
console.log(JSON.stringify({ node: process.version, warmup_ms: 300, html_bytes: document.length, runs }))
