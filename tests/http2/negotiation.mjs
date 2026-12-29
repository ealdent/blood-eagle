// A single real TLS listener serves two independent Node clients. No
// protocol bytes may reach the wire until negotiation chooses the codec.
import assert from "node:assert/strict"
import {once} from "node:events"
import {readFileSync} from "node:fs"
import https from "node:https"
import tls from "node:tls"
import {observeWaits, probe} from "./waiting.mjs"
import {admission} from "./bodies.mjs"
import {call, exercise} from "./client.mjs"

export function connection(cert, port, protocols = ["http/1.1"]) {
  return {
    host: "127.0.0.1", port, servername: "localhost", ca: readFileSync(cert),
    minVersion: "TLSv1.3", ALPNProtocols: protocols,
  }
}

export function client(cert, port) {
  const config = connection(cert, port)
  const agent = new https.Agent({...config, keepAlive: true, maxSockets: 1})
  const invoke = (path, method = "GET", body, headers = {}) => new Promise((resolve, reject) => {
    let negotiated, socket, continued = false
    const req = https.request({...config, agent, path, method, headers}, res => {
      const chunks = []
      res.on("data", data => chunks.push(data))
      res.on("error", reject)
      res.on("end", () => {
        resolve({status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks),
          negotiated, socket, continued})
      })
    })
    req.on("socket", stream => {
      socket = stream
      const ready = () => { negotiated = stream.alpnProtocol }
      if (stream.connecting) stream.once("secureConnect", ready)
      else ready()
    })
    req.on("error", reject)
    req.setTimeout(6000, () => req.destroy(new Error("HTTP/1 response timeout")))
    if (headers.Expect) {
      req.on("continue", () => { continued = true; req.end(body) })
      req.flushHeaders()
    } else if (body) {
      // Multiple writes use chunked framing unless the caller sets a length.
      req.write(body.subarray(0, 5))
      req.end(body.subarray(5))
    } else req.end()
  })
  return {invoke, close: () => agent.destroy()}
}

export async function raw(cert, port, protocols, input) {
  const options = connection(cert, port, protocols)
  if (!protocols) delete options.ALPNProtocols
  const socket = tls.connect(options)
  socket.setTimeout(5000, () => socket.destroy(new Error("pipeline stayed open")))
  try {
    await once(socket, "secureConnect")
    assert.ok(socket.authorized)
    assert.equal(socket.alpnProtocol, protocols ? "http/1.1" : false)
    const chunks = []
    socket.on("data", data => chunks.push(data))
    const end = once(socket, "end")
    socket.write(input)
    await end
    return Buffer.concat(chunks).toString()
  } finally {
    socket.destroy()
  }
}

// Exercise both the negotiated HTTP/1 adapter and the socket owner's
// independent parser. Never send the announced bytes. Waiting for them
// would hit the raw socket timeout instead of returning a final response.
async function preflight(cert, port) {
  const request = "POST /echo?mode=short HTTP/1.1\r\nHost: localhost\r\n"
  const full = `POST https://localhost:${port}/echo?mode=short HTTP/1.1\r\nHost: localhost:${port}\r\n`
  const denied = await raw(cert, port, ["http/1.1"], full + "Content-Length: 131073\r\nExpect: 100-continue\r\n\r\n")
  assert.match(denied, /^HTTP\/1\.1 413/)
  assert.doesNotMatch(denied, /100 Continue/)
  for (const tail of [
    "Content-Length: 131073\r\nExpect: 100-continue\r\n\r\n",
    "Transfer-Encoding: chunked\r\n\r\n20001\r\n",
    "Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n1fffe\r\n",
  ]) {
    const response = await raw(cert, port, ["http/1.1"], request + tail)
    assert.match(response, /^HTTP\/1\.1 413/)
    assert.doesNotMatch(response, /100 Continue/)
    assert.match(response, /\r\nconnection:\s*close\r\n/i)
  }
}

async function singleSocket(cert, port, session) {
  const {invoke, close} = client(cert, port)
  try {
    const book = await invoke("/api/books/41?loan=3")
    assert.equal(book.status, 200)
    assert.equal(book.negotiated, "http/1.1")
    assert.deepEqual(JSON.parse(book.body), {id: 41, query: "loan=3"})
    const full = await invoke(`https://localhost:${port}/api/books/41?loan=3`)
    assert.equal(full.status, 200)
    assert.deepEqual(full.body, book.body)
    const other = await call(session, "/api/books/41?loan=3")
    assert.deepEqual(book.body, other.body)
    assert.ok(book.headers["x-request-id"])
    assert.notEqual(book.headers["x-request-id"], other.headers["x-request-id"])
    const head = await invoke("/api/books/41?loan=3", "HEAD")
    assert.equal(head.socket, book.socket)
    assert.equal(head.body.length, 0)
    assert.equal(Number(head.headers["content-length"]), book.body.length)
    assert.equal((await invoke("/missing")).status, 404)
    assert.match((await invoke("/echo")).headers.allow, /POST/)
    assert.equal((await invoke("/empty")).status, 204)
    const cookie = await invoke("/session", "GET", undefined, {Cookie: "signed=7"})
    assert.equal(cookie.body.toString(), "signed=7")
    assert.equal(cookie.headers["set-cookie"].length, 2)
    const payload = Buffer.alloc(100_003, 0xdd)
    const chunked = await invoke("/echo", "POST", payload)
    assert.deepEqual(chunked.body, payload)
    const fixed = await invoke("/echo", "POST", payload, {
      "Content-Length": payload.length, Expect: "100-continue",
    })
    assert.ok(fixed.continued)
    assert.deepEqual(fixed.body, payload)
    assert.equal((await invoke("/health")).socket, book.socket)
    const exact = Buffer.alloc(131_072, 0x6d)
    assert.deepEqual((await invoke("/echo", "POST", exact)).body, exact)
    await preflight(cert, port)
    assert.equal((await invoke("/health")).socket, book.socket)
    const oversized = await invoke("/echo", "POST", Buffer.alloc(131_073))
    assert.equal(oversized.status, 413)
    assert.equal(oversized.headers.connection, "close")
    const recovered = await invoke("/health")
    assert.equal(recovered.status, 200)
    assert.notEqual(recovered.socket, oversized.socket)
  } finally { close() }

  // With no protocol list an ordinary HTTPS client gets HTTP/1.1.
  for (const protocols of [undefined, ["http/1.1"]]) {
    const result = await raw(cert, port, protocols,
      "GET /delay/75 HTTP/1.1\r\nHost: localhost\r\n\r\n" +
      "GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
    assert.match(result, /^HTTP\/1\.1 200/)
    assert.match(result, /doneHTTP\/1\.1 200/)
    assert.match(result, /\r\n\r\nok$/)
  }
}

export async function negotiate(files, flag = "--negotiate") {
  const both = [...files, flag]
  await exercise(both, 5000, async (s, child, port) => {
    await singleSocket(files[0], port, s)
    await admission(s)
    const {invoke, close} = client(files[0], port)
    try {
      // Both codecs must draw permits from one bounded pool.
      assert.equal((await invoke("/health")).status, 200)
      let slowDone = false
      const first = invoke("/delay/2000").then(answer => { slowDone = true; return answer })
      await probe(s, 1)
      assert.equal((await call(s, "/api/books/123")).status, 200)
      assert.ok(!slowDone, "HTTP/2 fast lookup waited for an HTTP/1.1 job")
      const second = call(s, "/delay/1250")
      await probe(s, 2)
      const busy = await call(s, "/api/books/9")
      assert.equal(busy.status, 503)
      assert.equal(busy.headers["retry-after"], "1")
      assert.equal((await call(s, "/health")).status, 200)
      assert.equal((await second).status, 200)
      assert.equal((await first).status, 200)
      assert.equal((await call(s, "/api/books/9")).status, 200)
      const pending = invoke("/delay/800")
      await probe(s, 1)
      assert.ok(child.kill("SIGTERM"))
      const result = await pending
      assert.equal(result.status, 200)
      assert.equal(result.headers.connection, "close")
    } finally { close() }
  }, observeWaits)

  await exercise(both, 425, async (s, _, port) => {
    const {invoke, close} = client(files[0], port)
    try {
      const expired = await invoke("/delay/555")
      assert.equal(expired.status, 504)
      const next = await invoke("/delay/275")
      assert.equal(next.status, 200)
      // The channel listener closes an expired HTTP/1 connection, while
      // the buffered adapter correlates late completions on a reusable one.
      if (flag === "--channels") assert.notEqual(next.socket, expired.socket)
      else assert.equal(next.socket, expired.socket)
      // The earlier worker's late completion must not appear on this socket.
      const body = await invoke("/api/books/81")
      assert.equal(body.socket, next.socket)
      assert.deepEqual(JSON.parse(body.body), {id: 81, query: ""})
      assert.equal((await call(s, "/health")).status, 200)
    } finally { close() }
  })
  console.log("passed negotiated HTTP/1.1 and HTTP/2 on one TLS port", flag)
}
