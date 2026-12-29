// One connection, many live bodies. Write once per stream, then verify
// an unrelated health response before starting the next round of writes.
import assert from "node:assert/strict"
import {execFileSync} from "node:child_process"
import {createHash} from "node:crypto"
import {once} from "node:events"
import {readFileSync} from "node:fs"
import {bothTransports, call, exercise} from "./client.mjs"

const samples = Number(process.argv[3] ?? 8)
assert.ok(Number.isInteger(samples) && samples >= 1 && samples <= 30)
const listenerCPU = process.env.EAGLE_LISTENER_CPU
const block = 1024
const steps = 64
const widths = [1, 32]
// All 32 uploads reach the shared limit together on their final write.
// Finish each stream independently after the last health probe.
const pending_bytes = process.argv.includes("--pending") ? 32 * block * steps : 0
const rows = []

function cpu(pid) {
  return Number(readFileSync("/proc/" + pid + "/schedstat", "utf8").split(" ")[0])
}

function payload(index) {
  const body = Buffer.alloc(steps * block, index)
  for (let i = 0; i < steps; i++) body.writeUInt32LE(i, i * block)
  return body
}

async function health(session) {
  const result = await call(session, "/health")
  assert.equal(result.status, 200)
  assert.equal(result.body.toString(), "ok")
}

function open(session, body) {
  const stream = session.request({":path": "/echo", ":method": "POST", "content-length": body.length})
  const parts = []
  let status
  stream.on("response", headers => { status = headers[":status"] })
  stream.on("data", chunk => parts.push(chunk))
  const closed = once(stream, "end")
  return {
    write(offset) {
      return new Promise((resolve, reject) => {
        stream.write(body.subarray(offset, offset + block), error => error ? reject(error) : resolve())
      })
    },
    async check() {
      stream.end()
      await closed
      assert.equal(status, 200)
      assert.ok(Buffer.concat(parts).equals(body))
    }
  }
}

async function batch(session, pid, bodies) {
  const uploads = bodies.map(body => open(session, body))
  await health(session)
  const healthMs = []
  const initial = cpu(pid)
  const start = performance.now()
  for (let i = 0; i < steps; i++) {
    await Promise.all(uploads.map(upload => upload.write(i * block)))
    const sent = performance.now()
    await health(session)
    healthMs.push(performance.now() - sent)
  }
  const elapsed = performance.now() - start
  const listenerNs = cpu(pid) - initial
  // Finish one echo at a time outside the measured interval. The demo
  // admits two simultaneous workers. We are testing receive scheduling.
  for (const upload of uploads) await upload.check()
  return {healthMs, elapsed, listenerNs}
}

await bothTransports(async files => {
  const modes = files.length ? ["--negotiate", "--channels"] : [""]
  for (const mode of modes) {
    const adapter = mode.slice(2) || "h2c"
    await exercise(files, 5000, async (session, child) => {
      if (listenerCPU !== undefined) {
        assert.match(listenerCPU, /^[0-9]+$/)
        execFileSync("taskset", ["-apc", listenerCPU, String(child.pid)], {stdio: "ignore"})
      }
      for (const streams of widths) {
        const bodies = Array.from({length: streams}, (_, i) => payload(i + 1))
        await batch(session, child.pid, bodies)
        const timings = []
        let elapsed_ms = 0
        let listener_ns = 0
        for (let i = 0; i < samples; i++) {
          const result = await batch(session, child.pid, bodies)
          timings.push(...result.healthMs)
          elapsed_ms += result.elapsed
          listener_ns += result.listenerNs
        }
        timings.sort((a, b) => a - b)
        const percentile = p => timings[Math.ceil(timings.length * p) - 1]
        const writes = streams * steps * samples
        rows.push({adapter, streams, writes, bytes: block * writes, echoes: streams * samples,
          checks: timings.length, elapsed_ms, listener_ns, listener_us: listener_ns / (1000 * writes),
          p50_ms: percentile(.5), p95_ms: percentile(.95), max_ms: percentile(1)})
      }
    }, {
      BLOOD_H2_PENDING_BYTES: String(pending_bytes), BLOOD_STREAMS: "off", BLOOD_LINKED: "off",
    }, mode ? [...files, mode] : files)
  }
})
const sha256 = createHash("sha256").update(readFileSync(process.argv[2])).digest("hex")
console.log(JSON.stringify({sha256, node: process.version, samples, block, steps, pending_bytes, rows}))
