// Exercise two ordinary worker requests alongside a paused or active upload
// on the same HTTP/2 connection. The client and server share the test host.
import assert from "node:assert/strict"
import {createHash} from "node:crypto"
import {mkdtempSync, readFileSync, readdirSync, rmSync, statSync} from "node:fs"
import {tmpdir} from "node:os"
import {join} from "node:path"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, exercise} from "../http2/client.mjs"

const [binary, duration = "1000", loops = "3"] = process.argv.slice(2)
const ms = Number(duration)
const rounds = Number(loops)
assert.ok(binary, "usage: node tests/intake/load.mjs BINARY [duration-ms] [rounds]")
assert.ok(Number.isSafeInteger(ms) && ms > 0 && ms <= 10000)
assert.ok(Number.isSafeInteger(rounds) && rounds > 0 && rounds <= 50)
const digest = createHash("sha256").update(readFileSync(binary)).digest("hex")
const token = "benchmark-only-incoming-data"
const auth = {authorization: "Bearer " + token}
const block = Buffer.alloc(8 * 1048576, 65)
const round = n => Number(n.toFixed(3))
const rows = []

function proc(pid) {
  const stats = readFileSync("/proc/" + pid + "/status", "utf8")
  const base = "/proc/" + pid + "/task/"
  let ns = 0
  for (const tid of readdirSync(base)) {
    try {
      ns += Number(readFileSync(base + tid + "/schedstat", "utf8").split(" ")[0])
    } catch (error) {
      if (error.code !== "ENOENT") throw error
    }
  }
  return {rss: Number(stats.match(/VmRSS:\s+(\d+)/)[1]), hwm: Number(stats.match(/VmHWM:\s+(\d+)/)[1]), ns}
}

async function health(s) {
  const res = await call(s, "/health")
  assert.equal(res.status, 200)
  assert.equal(res.body.toString(), "ok")
  assert.equal(res.headers["x-full"], "0")
  assert.equal(res.headers["x-cleanup-errors"], "0")
  return res.headers["x-active"]
}

function summarize(samples) {
  samples.sort((a, b) => a - b)
  const us = q => round(samples[Math.ceil(q * samples.length) - 1] * 1000)
  return {count: samples.length, median_us: us(.5), p95_us: us(.95), p99_us: us(.99), max_us: us(1)}
}

async function run(s, child, dir, mode) {
  for (let i = 0; i < 40; i++) await health(s)
  const initial = proc(child.pid)
  let paused
  if (mode === "paused") {
    const req = s.request({":method": "PUT", ":path": "/files/held", ...auth})
    const result = new Promise((resolve, reject) => {
      req.on("error", reject)
      let body = "", status
      req.on("response", head => { status = head[":status"] })
      req.on("data", data => { body += data })
      req.on("end", () => resolve({status, body}))
    })
    req.write(block)
    req.write(block)
    const deadline = performance.now() + 10000
    while (!readdirSync(dir).some(file => statSync(join(dir, file)).size === 2 * block.length)) {
      assert.ok(performance.now() < deadline, "staging did not reach the expected offset")
      await delay(5)
    }
    paused = async () => {
      req.end()
      assert.deepEqual(await result, {status: 201, body: "held/16777216"})
    }
    assert.equal(await health(s), "1")
  }

  const before = proc(child.pid)
  const start = performance.now()
  const stop = start + ms
  const samples = []
  let uploads = 0, uploadMs = 0
  async function fast() {
    do {
      const t0 = performance.now()
      const active = await health(s)
      samples.push(performance.now() - t0)
      if (mode === "paused") assert.equal(active, "1")
    } while (performance.now() < stop)
  }
  async function transfer() {
    if (mode !== "upload") return
    do {
      const res = await call(s, "/files/moving", "PUT", block, auth)
      assert.equal(res.status, 201)
      assert.equal(res.body.toString(), "moving/8388608")
      uploads++
    } while (performance.now() < stop)
    uploadMs = performance.now() - start
  }
  const movement = transfer()
  await Promise.all([fast(), fast()])
  const elapsed = performance.now() - start
  await movement
  const after = proc(child.pid)
  const timed = performance.now() - start
  if (paused) await paused()
  assert.equal(await health(s), "0")
  assert.deepEqual(readdirSync(dir), [])
  return {
    mode, health: summarize(samples), health_rps: round(samples.length * 1000 / elapsed),
    elapsed_ms: round(elapsed), uploads, upload_ms: round(uploadMs),
    upload_mib_s: uploads ? round(uploads * 8000 / uploadMs) : null,
    cpu_cores: round((after.ns - before.ns) / (timed * 1e6)),
    baseline_kib: initial.rss, ready_kib: before.rss, high_water_kib: after.hwm
  }
}

await bothTransports(async files => {
  for (let turn = 0; turn < rounds; turn++) {
    const order = ["idle", "paused", "upload"]
    for (const mode of order.slice(turn % 3).concat(order.slice(0, turn % 3))) {
      const dir = mkdtempSync(join(tmpdir(), "eagle-ingress-"))
      const env = {BLOOD_UPLOAD_TOKEN: token, BLOOD_UPLOAD_DIR: dir,
        BLOOD_WRITERS: "2", BLOOD_THREADS: "4", BLOOD_BODY_MS: "30000"}
      try {
        await exercise(files, 5000, async (s, child) => {
          rows.push({round: turn + 1, tls: !!files.length, ...await run(s, child, dir, mode)})
        }, env, files.length ? files : ["--h2"])
      } finally { rmSync(dir, {force: true, recursive: true}) }
    }
  }
})
console.log(JSON.stringify({binary_sha256: digest, node: process.version, ms, rounds, rows}, null, 2))
