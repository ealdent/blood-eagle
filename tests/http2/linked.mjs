// Keep the listener's two admission slots occupied. A response before
// either 5 s wait could finish proves capacity actually returned.
import assert from "node:assert/strict"
import {once} from "node:events"
import http2 from "node:http2"
import {available, hold, probe} from "./waiting.mjs"
import tls from "node:tls"
import {bothTransports, call, connect, exercise} from "./client.mjs"
import {client, connection} from "./negotiation.mjs"

const config = {BLOOD_LINKED: "on"}

async function suite(files, mode) {
  const args = mode ? [...files, mode] : []
  await exercise(files, 9000, async (s, child, port) => {
    const left = hold(s)
    const right = hold(s)
    await probe(s, 2, 0)
    assert.equal((await call(s, "/api/books/7")).status, 503)
    left.close(http2.constants.NGHTTP2_CANCEL)
    await probe(s, 1, 1)
    await available(s)
    assert.ok(!right.closed)
    right.close(http2.constants.NGHTTP2_CANCEL)
    await probe(s, 0, 2)
    const peer = connect(files, port)
    try {
      await once(peer, "connect")
      hold(peer)
      hold(peer)
      await probe(s, 2, 2)
    } finally {
      peer.destroy()
    }
    await probe(s, 0, 4)
    await available(s)
    if (files.length) {
      const wire = tls.connect(connection(files[0], port))
      try {
        await once(wire, "secureConnect")
        assert.equal(wire.alpnProtocol, "http/1.1")
        // The worker now runs the second request on this connection.
        wire.write("GET /api/books/9 HTTP/1.1\r\nHost: localhost\r\n\r\n")
        let reply = ""
        while (!reply.includes('{"id":9,"query":""}')) {
          const [chunk] = await once(wire, "data")
          reply += chunk.toString()
          assert.ok(reply.length < 8192 && reply.startsWith("HTTP/1.1 200"))
        }
        wire.write("GET /delay/5000 HTTP/1.1\r\nHost: localhost\r\n\r\n")
        await probe(s, 1, 4)
        const sibling = hold(s)
        await probe(s, 2, 4)
        assert.equal((await call(s, "/api/books/9")).status, 503)
        wire.destroy()
        await probe(s, 1, 5)
        await available(s)
        assert.ok(!sibling.closed)
        sibling.close(http2.constants.NGHTTP2_CANCEL)
      } finally {
        wire.destroy()
      }
      await probe(s, 0, 6)
      await available(s)
    }
    assert.equal(child.exitCode, null)
  }, config, args)

  await exercise(files, 450, async (s, _, port) => {
    const replies = await Promise.all([call(s, "/delay/5000"), call(s, "/delay/5000")])
    assert.deepEqual(replies.map(r => r.status), [504, 504])
    await probe(s, 0, 2)
    await available(s)
    const echo = await call(s, "/echo", "POST", Buffer.from("unchanged"))
    assert.equal(echo.status, 200)
    assert.equal(echo.body.toString(), "unchanged")
    assert.equal((await call(s, "/delay/20")).body.toString(), "done")
    await probe(s, 0, 2)
    if (files.length) {
      const h1 = client(files[0], port)
      try {
        assert.equal((await h1.invoke("/delay/5000")).status, 504)
        await probe(s, 0, 3)
        await available(s)
      } finally { h1.close() }
    }
  }, config, args)
  console.log("Linked resets, deadlines, peer departure and worker recovery passed", mode ?? "cleartext")
}

await bothTransports(async files => {
  if (!files.length) return suite(files)
  await suite(files, "--negotiate")
  await suite(files, "--channels")
})
