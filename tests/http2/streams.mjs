// Independent HTTP/2 client. The adapter serves events and downloads using
// the same connection as a bounded pool of application workers.
import assert from "node:assert/strict"
import {once} from "node:events"
import {constants} from "node:http2"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, exercise, connect} from "./client.mjs"

const settings = {BLOOD_STREAMS: "on", BLOOD_RESPONSE_BYTES: "4096"}
const block = Buffer.from("0123456789abcdef".repeat(2048))

async function open(s, path) {
  const req = s.request({":path": path})
  const response = once(req, "response")
  req.end()
  const [headers] = await response
  assert.equal(headers[":status"], 200, path)
  assert.equal(headers["x-example"], "reports")
  assert.ok(Number.isFinite(Date.parse(headers.date)), "HTTP/2 date must exclude the HTTP/1 line terminator")
  assert.equal(headers["content-length"], undefined)
  assert.equal(headers["transfer-encoding"], undefined)
  return {req, headers}
}

async function cancel(req) {
  const closed = once(req, "close")
  req.close(constants.NGHTTP2_CANCEL)
  await closed
}

async function getExport(s, count) {
  const out = await call(s, "/export/" + count)
  assert.equal(out.status, 200)
  assert.equal(out.headers["content-type"], "application/octet-stream")
  assert.equal(out.headers["x-example"], "reports")
  assert.equal(out.body.length, count * block.length)
  for (let i = 0; i < count; i++) {
    assert.ok(out.body.subarray(i * block.length, (i + 1) * block.length).equals(block))
  }
}

async function report(s) {
  assert.equal((await call(s, "/export/1", "HEAD")).status, 405)
  for (const key of ["0", "257", "bad"]) {
    const bad = await call(s, "/export/" + key)
    assert.equal(bad.status, 400)
    assert.equal(bad.headers["x-example"], "reports")
  }
  const refused = await call(s, "/export/1", "GET", null, {"x-preview": "deny"})
  assert.equal(refused.status, 403)
  assert.equal(refused.headers["x-example"], "reports")
  const held = []
  for (let i = 0; i < 4; ++i) {
    const {req} = await open(s, "/export/256")
    req.pause()
    held.push(req)
  }
  assert.equal((await call(s, "/export/1")).status, 503)
  assert.equal((await call(s, "/health")).status, 200)
  assert.equal((await call(s, "/api/books/7")).status, 200)
  for (const req of held) assert.equal(req.readableEnded, false)
  await Promise.all(held.map(cancel))
  // A subsequent response confirms the server has processed the resets.
  await call(s, "/health")
  await Promise.all([getExport(s, 1), getExport(s, 6), getExport(s, 31), getExport(s, 72)])
  assert.equal((await call(s, "/health")).body.toString(), "ok")
}

async function feed(s, topic) {
  const {req, headers} = await open(s, "/events/" + topic)
  assert.match(headers["content-type"], /^text\/event-stream/)
  assert.equal(headers["cache-control"], "no-cache")
  assert.equal(headers["x-accel-buffering"], "no")
  let text = ""
  req.setEncoding("utf8")
  req.on("data", part => { text += part })
  const until = async marker => {
    for (let i = 0; i < 500; ++i) {
      if (text.includes(marker)) return
      await delay(5)
    }
    throw new Error("missing event " + marker + " in " + text.slice(0, 256))
  }
  await until("data: " + topic + "\n\n")
  assert.match(text, /id: 1\n/)
  assert.match(text, /event: ready\n/)
  return {req, until, text: () => text}
}

async function publish(s, topic, data, expected) {
  const response = await call(s, "/publish/" + topic, "POST", data)
  assert.equal(response.status, 200)
  assert.equal(response.body.toString(), String(expected))
}

async function events(s, child, port, files) {
  const remote = connect(files, port)
  await once(remote, "connect")
  try {
    const first = await feed(s, "red")
    const same = await feed(s, "red")
    const blue = await feed(s, "blue")
    const peer = await feed(remote, "red")
    await publish(s, "red", "one\ntwo", 3)
    for (const f of [first, same, peer]) {
      await f.until("data: one\ndata: two\n\n")
      assert.match(f.text(), /event: change\n/)
    }
    await blue.until(": keepalive\n\n")
    assert.ok(!blue.text().includes("one"))
    await cancel(same.req)
    await call(s, "/health")
    await publish(s, "red", "after", 2)
    await first.until("data: after\n\n")
    await peer.until("data: after\n\n")
    await cancel(peer.req)
    await call(remote, "/health")
    await publish(remote, "red", "last", 1)
    await first.until("data: last\n\n")
    await cancel(first.req)
    await call(s, "/health")
    await publish(s, "red", "none", 0)
    const delivered = once(blue.req, "end")
    child.kill("SIGTERM")
    await delivered
  } finally {
    remote.destroy()
  }
}

async function blocked(s, port, files) {
  // A window of zero still permits response HEADERS. The feed cannot
  // spend a single byte of DATA credit, even for its initial event.
  const remote = connect(files, port)
  await once(remote, "connect")
  try {
    await new Promise((resolve, reject) => remote.settings({initialWindowSize: 0},
      error => error ? reject(error) : resolve()))
    const active = await feed(s, "active")
    const {req} = await open(remote, "/events/stalled")
    const closed = once(req, "close")
    req.resume()
    await publish(s, "active", "independent", 1)
    await active.until("data: independent\n\n")
    await closed
    assert.equal(req.rstCode, constants.NGHTTP2_CANCEL)
    await publish(s, "stalled", "unsubscribed", 0)
    await new Promise((resolve, reject) => remote.settings({initialWindowSize: 65535},
      error => error ? reject(error) : resolve()))
    await getExport(remote, 2)
    // The raw frame fits the publication cap but SSE expands each newline.
    const big = await feed(s, "overflow")
    const failed = once(big.req, "close")
    await publish(s, "overflow", "\n".repeat(8192), 1)
    await failed
    assert.equal(big.req.rstCode, constants.NGHTTP2_CANCEL)
    await publish(s, "overflow", "unsubscribed", 0)
    await publish(s, "active", "still here", 1)
    await active.until("data: still here\n\n")
    await cancel(active.req)
  } finally {
    remote.destroy()
  }
}

async function waiting(s) {
  const {req} = await open(s, "/export/wait")
  const closed = once(req, "close")
  req.resume()
  const reply = await call(s, "/api/books/7")
  assert.equal(reply.status, 200)
  await closed
  assert.equal(req.rstCode, constants.NGHTTP2_CANCEL)
  await getExport(s, 2)
}

await bothTransports(async files => {
  const listeners = [files]
  if (files.length) listeners.push([...files, "--channels"])
  for (const args of listeners) {
    await exercise(args, 5000, report, settings)
    await exercise(args, 5000, (s, child, port) => events(s, child, port, files), settings)
    await exercise(args, 5000, (s, _child, port) => blocked(s, port, files), settings)
    await exercise(args, 5000, waiting, {...settings, BLOOD_PULL_MS: "250"})
  }
})
console.log("HTTP/2 flow control, per-stream resets, deadlines, event fanout and graceful drain passed over cleartext and TLS.")
