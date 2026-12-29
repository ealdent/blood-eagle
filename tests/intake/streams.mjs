// Exercise incremental input with Node's independent HTTP/2 and TLS stacks.
import assert from "node:assert/strict"
import {once} from "node:events"
import {mkdtempSync, readdirSync, readFileSync, rmSync, statSync} from "node:fs"
import {constants} from "node:http2"
import https from "node:https"
import {tmpdir} from "node:os"
import {join} from "node:path"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, exercise} from "../http2/client.mjs"

const token = "local-upload-example-integration"
const auth = {authorization: "Bearer " + token}
const payload = Buffer.from([0, 1, 255, 254, 127])
const block = Buffer.alloc(2 * 1024 * 1024, 0x7f)

function open(s, path, method = "PUT", headers = {}, options = {}) {
  const req = s.request({":method": method, ":path": path, ...auth, ...headers}, options)
  const parts = []
  const interim = []
  let meta
  const reply = new Promise((resolve, reject) => {
    req.on("error", reject)
    req.on("headers", h => interim.push(h[":status"]))
    req.on("response", h => { meta = h })
    req.on("data", data => parts.push(data))
    req.on("end", () => resolve({status: meta?.[":status"], headers: meta, body: Buffer.concat(parts)}))
  })
  return {req, reply, interim}
}

async function check(pending, status, body) {
  const result = await pending
  assert.equal(result.status, status)
  if (body !== undefined) assert.deepEqual(result.body, Buffer.from(body))
  return result.headers
}

async function until(predicate, description) {
  for (let i = 0; i < 300; i++) {
    if (await predicate()) return
    await delay(5)
  }
  assert.fail(description)
}

async function mixed(s, files, port, dir) {
  const sizes = () => readdirSync(dir).map(n => statSync(join(dir, n)).size).sort((a, b) => a - b)
  const health = () => check(call(s, "/health"), 200, "ok")
  const idle = () => until(async () => (await health())["x-active"] === "0" && !sizes().length, "pool did not drain")

  await health()
  await check(call(s, "/buffer", "POST", payload), 200, payload)
  await check(call(s, "/buffer", "POST", Buffer.alloc(4097)), 413)
  await check(call(s, "/files/none", "PUT", "", auth), 201, "none/0")
  await check(call(s, "/small", "PUT", payload, auth), 200, payload)
  await check(call(s, "/small", "PUT", Buffer.alloc(33), auth), 413)
  await check(call(s, "/health", "HEAD"), 200, "")
  await check(call(s, "/missing"), 404)

  for (const [headers, code] of [[{authorization: ""}, 403], [{"content-length": "33"}, 413]]) {
    const refused = open(s, "/small", "PUT", {expect: "100-continue", ...headers})
    await check(refused.reply, code)
    assert.deepEqual(refused.interim, [])
    refused.req.close()
  }
  await idle()
  const raw = open(s, "/files/raw", "PUT", {expect: "100-continue", "content-length": String(2 * block.length)})
  await once(raw.req, "continue")
  assert.deepEqual(raw.interim, [100])
  raw.req.write(block)
  await until(() => sizes().includes(block.length), "body not written before request completion")
  assert.deepEqual(readFileSync(join(dir, readdirSync(dir)[0])), block)
  assert.equal((await health())["x-active"], "1")
  const download = check(call(s, "/download"), 200, "0123456789abcdef".repeat(16384))
  await check(call(s, "/small", "PUT", payload, auth), 200, payload)
  await download

  const part = open(s, "/forms/inbox", "POST", {
    "content-type": "multipart/form-data; boundary=Example"
  }, {waitForTrailers: true})
  part.req.write('--Example\r\nContent-Disposition: form-data; name="title"\r\n\r\nreport\r\n')
  part.req.write('--Example\r\nContent-Disposition: form-data; name="file"; filename="note.bin"\r\n\r\n')
  part.req.write(block)
  await until(() => sizes().length === 2 && sizes()[0] > 1024 * 1024, "multipart progress")
  assert.equal((await health())["x-active"], "2")
  const busy = open(s, "/files/busy", "PUT", {expect: "100-continue"})
  assert.equal((await check(busy.reply, 503))["retry-after"], "1")
  assert.deepEqual(busy.interim, [])
  busy.req.close()
  await check(call(s, "/buffer", "POST", payload), 200, payload)
  raw.req.end(block)
  await check(raw.reply, 201, "raw/4194304")
  part.req.once("wantTrailers", () => part.req.sendTrailers({"x-upload": "finished"}))
  part.req.end("\r\n--Example--\r\n")
  await check(part.reply, 201, "inbox/report/1/2097152")
  await idle()

  const held = open(s, "/files/cancel")
  held.req.write(block)
  await until(() => sizes().includes(block.length), "waiting for partial cancel file")
  if (files.length) {
    const req = https.request({
      hostname: "localhost", port, path: "/files/h1", method: "PUT", family: 4,
      ca: readFileSync(files[0]), ALPNProtocols: ["http/1.1"], headers: auth, agent: false
    })
    req.write(payload)
    try {
      await until(async () => (await health())["x-active"] === "2", "cross-protocol writer admission")
      await check(call(s, "/small", "PUT", payload, auth), 503)
      req.end()
      const [res] = await once(req, "response")
      assert.equal(res.httpVersion, "1.1")
      assert.equal(res.statusCode, 201)
      let text = ""
      for await (const chunk of res) text += chunk
      assert.equal(text, "h1/5")
    } finally { req.destroy() }
  }
  held.req.close(constants.NGHTTP2_CANCEL)
  await held.reply
  await idle()
  const stats = await health()
  assert.equal(stats["x-high-water"], "2")
  assert.ok(Number(stats["x-cancelled"]) >= 1)
  assert.equal(stats["x-cleanup-errors"], "0")
  await check(call(s, "/small", "PUT", payload, auth), 200, payload)
}

// Send DATA immediately while the first writer is blocked in admission.
// One unacknowledged stream must retain its own credit without consuming
// all the connection credit needed by another upload.
async function stalled(s, dir) {
  const first = open(s, "/files/first", "PUT", {"x-wait-head": "1"})
  let sent = false
  first.req.end(block, () => { sent = true })
  await until(async () => (await check(call(s, "/health"), 200))["x-active"] === "1", "waiting for admission")
  // Exceed one initial stream window on the same connection. Verify disk
  // ownership and receive credit before the first handler can finish.
  const next = open(s, "/files/next")
  next.req.write(block.subarray(0, 262144))
  await until(() => readdirSync(dir).some(name => statSync(join(dir, name)).size === 262144),
              "a sibling upload did not make progress during admission")
  assert.equal(sent, false)
  assert.equal(readdirSync(dir).length, 1)
  assert.equal((await check(call(s, "/health"), 200))["x-active"], "2")
  next.req.end()
  await check(next.reply, 201, "next/262144")
  await check(first.reply, 201, "first/2097152")
  assert.equal(sent, true)
}

async function deadlines(s) {
  const body = open(s, "/files/slow")
  body.req.write(payload)
  const ordinary = open(s, "/buffer", "POST")
  ordinary.req.write(payload)
  await check(call(s, "/health"), 200, "ok")
  await Promise.all([check(body.reply, 408), check(ordinary.reply, 408)])
  body.req.close()
  ordinary.req.close()
  await check(call(s, "/files/delayed", "PUT", payload, {...auth, "x-delay": "1"}), 504)
  await check(call(s, "/small", "PUT", payload, auth), 200, payload)
  await until(async () => (await check(call(s, "/health"), 200))["x-active"] === "0", "late callback did not release")
  await check(call(s, "/health"), 200, "ok")
  const pending = open(s, "/files/shutdown")
  pending.req.write(payload)
  await until(async () => (await check(call(s, "/health"), 200))["x-active"] === "1", "shutdown admission")
  pending.reply.catch(() => {})
}

await bothTransports(async files => {
  const dir = mkdtempSync(join(tmpdir(), "eagle-intake-h2-"))
  const env = {BLOOD_UPLOAD_DIR: dir, BLOOD_UPLOAD_TOKEN: token, BLOOD_WRITERS: "2"}
  const args = files.length ? files : ["--h2"]
  try {
    await exercise(files, 5000, (s, _, port) => mixed(s, files, port, dir), env, args)
    assert.deepEqual(readdirSync(dir), [])
    await exercise(files, 5000, s => stalled(s, dir), {...env, BLOOD_DELAY_MS: "1800"}, args)
    assert.deepEqual(readdirSync(dir), [])
    await exercise(files, 200, deadlines, {...env, BLOOD_BODY_MS: "400", BLOOD_DELAY_MS: "650"}, args)
    assert.deepEqual(readdirSync(dir), [])
    console.log("Incremental intake passed over " + (files.length ? "negotiated TLS" : "HTTP/2 prior knowledge"))
  } finally {
    rmSync(dir, {recursive: true, force: true})
  }
})
