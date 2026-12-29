// One listener binary and one protocol at a time. Compare the same
// application at two revisions with bench/body_limits.py.
import assert from "node:assert/strict"
import {execFileSync} from "node:child_process"
import {createHash} from "node:crypto"
import {once} from "node:events"
import {readFileSync} from "node:fs"
import {bothTransports, call, exercise} from "./client.mjs"
import {client} from "./negotiation.mjs"

const baseline = process.argv.includes("--baseline")
const pending = process.argv.includes("--pending")
const pendingBytes = pending && !baseline ? 1048576 : 0
const old = baseline && !pending && !process.argv.includes("--both-early")
const listenerCPU = process.env.EAGLE_LISTENER_CPU
const samples = Number(process.argv[3] ?? 24)
assert.ok(Number.isInteger(samples) && samples > 0 && samples <= 60)
const limit = 131072
const request = Buffer.alloc(limit + 1, 0x64)
const rows = []

function cpu(pid) {
  // Main listener thread only. Independent of worker count and tick size.
  if (process.platform !== "linux") return null
  return Number(readFileSync("/proc/" + pid + "/schedstat", "utf8").split(" ")[0])
}

async function rejected(s) {
  const stream = s.request({":method": "POST", ":path": "/echo", "content-length": String(request.length),
    expect: "100-continue"}, {endStream: false})
  let count = 0
  stream.on("continue", () => {
    count++
    stream.end(request)
  })
  const head = once(stream, "response")
  const ended = once(stream, "end")
  stream.resume()
  const [meta] = await head
  assert.equal(meta[":status"], 413)
  await ended
  stream.close()
  assert.equal(count, Number(old))
  return count * request.length
}

async function rejectedHTTP1(socket) {
  // Unread input closes the connection. Use a fresh socket for both versions.
  const reply = await socket.invoke("/echo", "POST", request, {
    Expect: "100-continue", "Content-Length": request.length, Connection: "close",
  })
  assert.equal(reply.status, 413)
  assert.equal(reply.continued, old)
  return reply.continued ? request.length : 0
}

async function measure(adapter, protocol, pid, operation, count, roundtrip) {
  for (let i = 0; i < 5; i++) await roundtrip()
  const values = []
  let bytes = 0
  const before = cpu(pid)
  const start = performance.now()
  for (let i = 0; i < count; i++) {
    const begin = performance.now()
    bytes += await roundtrip()
    values.push(performance.now() - begin)
  }
  const elapsed = performance.now() - start
  const after = cpu(pid)
  values.sort((a, b) => a - b)
  const percentile = p => values[Math.ceil(values.length * p) - 1]
  rows.push({adapter, protocol, operation, count, bytes, elapsed_ms: elapsed, p50_ms: percentile(.5),
    p95_ms: percentile(.95), max_ms: percentile(1),
    listener_us: before === null ? null : (after - before) / (1000 * count)})
}

await bothTransports(async files => {
  if (!files.length) return
  for (const mode of ["--negotiate", "--channels"]) {
    const adapter = mode.slice(2)
    await exercise([...files, mode], 5000, async (s, child, port) => {
      if (listenerCPU !== undefined) {
        assert.match(listenerCPU, /^[0-9]+$/)
        execFileSync("taskset", ["-apc", listenerCPU, String(child.pid)], {stdio: "ignore"})
      }
      const socket = client(files[0], port)
      try {
        await measure(adapter, "http/1.1", child.pid, "refused", samples, () => rejectedHTTP1(socket))
        await measure(adapter, "h2", child.pid, "refused", samples, () => rejected(s))
        for (const [size, count] of [[0, 20 * samples], [1024, 10 * samples], [limit, samples]]) {
          const body = request.subarray(0, size)
          const op = size === 0 ? "health" : size === limit ? "full" : "small"
          await measure(adapter, "h2", child.pid, op, count, async () => {
            const reply = size === 0 ? await call(s, "/health") : await call(s, "/echo", "POST", body)
            assert.equal(reply.status, 200)
            assert.ok(reply.body.equals(size ? body : Buffer.from("ok")))
            return body.length
          })
        }
      } finally { socket.close() }
    }, {BLOOD_H2_PENDING_BYTES: String(pendingBytes), BLOOD_STREAMS: "off", BLOOD_LINKED: "off"})
  }
})
const sha256 = createHash("sha256").update(readFileSync(process.argv[2])).digest("hex")
console.log(JSON.stringify({sha256, node: process.version, baseline, continued: old, pending_bytes: pendingBytes, samples, limit, rows}))
