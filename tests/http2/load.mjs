// Compare listeners on the same HTTP/2 TLS connection with the same binary.
// One outstanding request per client. No request is counted without checking it.
import assert from "node:assert/strict"
import {execFileSync} from "node:child_process"
import {once} from "node:events"
import {constants} from "node:http2"
import https from "node:https"
import {createHash} from "node:crypto"
import {readFileSync} from "node:fs"
import {cpus, platform} from "node:os"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, connect, exercise} from "./client.mjs"
import {download, separated} from "./transfer.mjs"
import {client, connection} from "./negotiation.mjs"

const duration = Number(process.argv[3] ?? 1200)
const rounds = Number(process.argv[4] ?? 4)
const warmup = Number(process.argv[5] ?? 250)
assert.ok(process.argv[2], "usage: node tests/http2/load.mjs BINARY [duration-ms] [rounds] [warmup-ms] [--streams|--combined|--isolate|--linked]")
for (const value of [duration, rounds, warmup]) assert.ok(Number.isSafeInteger(value) && value > 0)
assert.ok(rounds <= 50 && duration <= 15000 && warmup <= 5000)
const ticks = platform() === "linux" ? Number(execFileSync("getconf", ["CLK_TCK"])) : null
const streaming = process.argv.includes("--streams")
const combined = process.argv.includes("--combined")
const isolated = process.argv.includes("--isolate")
const linked = process.argv.includes("--linked")
assert.ok([streaming, combined, isolated, linked].filter(Boolean).length < 2, "choose one comparison")
const adapters = isolated ? ["beats", "download-h1", "separate-h1", "download-h2", "second-h2", "separate-h2"]
               : linked ? ["h2", "linked-h2", "channels", "linked-channels"]
               : combined ? ["channels", "combined", "beats", "paused-h1", "download-h1", "download-h2"]
               : streaming ? ["h2", "streams", "stalled", "events", "download"]
                           : ["h2", "negotiate", "channels", "heartbeat"]
const scenarios = {
  health: Array(8).fill("/health"),
  lookup: Array(2).fill("/api/books/7"),
  mixed: ["/delay/20", "/api/books/7"],
}

function cpu(pid) {
  if (ticks === null) return null
  const raw = readFileSync("/proc/" + pid + "/stat", "utf8")
  const fields = raw.slice(raw.lastIndexOf(")") + 2).split(" ")
  return (Number(fields[11]) + Number(fields[12])) / ticks
}
const round = value => Number(value.toFixed(3))
function timing(groups) {
  const values = groups.flat().sort((a, b) => a - b)
  const pct = q => round(values[Math.ceil(q * values.length) - 1])
  return {count: values.length, per_client: groups.map(group => group.length),
    p50_ms:pct(0.50), p95_ms:pct(0.95), p99_ms:pct(0.99), max_ms:round(values.at(-1))}
}
function verify(path, response) {
  assert.equal(response.status, 200)
  if (path === "/health") assert.equal(response.body.toString(), "ok")
  else if (path === "/delay/20") assert.equal(response.body.toString(), "done")
  else assert.deepEqual(JSON.parse(response.body), {id:7, query:""})
}
const poll = "/socket/longpoll?vsn=2.0.0&name=bench"
async function join(s) {
  const response = await call(s, poll)
  assert.equal(response.status, 200)
  const {status, token} = JSON.parse(response.body)
  assert.equal(status, 410)
  assert.ok(token)
  return {"x-phoenix-longpoll-token":token}
}

async function heartbeat(s, headers, until) {
  const samples = []
  do {
    const ref = String(samples.length)
    const frame = JSON.stringify([null, ref, "phoenix", "heartbeat", {}])
    const begin = performance.now()
    const [read, sent] = await Promise.all([
      call(s, poll, "GET", null, headers), call(s, poll, "POST", frame, headers)
    ])
    const elapsed = performance.now() - begin
    assert.equal(sent.status, 200)
    assert.equal(read.status, 200)
    assert.equal(JSON.parse(sent.body).status, 200)
    const {messages, status} = JSON.parse(read.body)
    assert.equal(status, 200)
    assert.equal(messages.length, 1)
    const [, actualRef, topic, event, reply] = JSON.parse(messages[0])
    assert.deepEqual([actualRef, topic, event, reply.status], [ref, "phoenix", "phx_reply", "ok"])
    samples.push(elapsed)
  } while (performance.now() < until)
  return samples
}

async function hold(s, adapter) {
  const active = []
  const count = adapter === "stalled" ? 4 : adapter === "events" ? 8 : 0
  for (let i = 0; i < count; i++) {
    const path = adapter === "stalled" ? "/export/256" : "/events/bench"
    const req = s.request({":path": path})
    req.end()
    const [metadata] = await once(req, "response")
    assert.equal(metadata[":status"], 200)
    const item = {req, text: ""}
    if (adapter === "events") {
      req.setEncoding("utf8")
      req.on("data", bytes => { item.text += bytes })
    } else req.pause()
    active.push(item)
  }
  return async () => {
    await Promise.all(active.map(async ({req, text}) => {
      assert.ok(!req.destroyed && !req.readableEnded)
      if (adapter === "events") {
        assert.match(text, /data: bench/)
        if (duration >= 500) assert.match(text, /: keepalive/)
      }
      const done = once(req, "close")
      req.close(constants.NGHTTP2_CANCEL)
      await done
    }))
  }
}

// HTTP/1 does not multiplex. Paused transfers each occupy a separate TLS
// connection. Application requests and heartbeat pairs still share one h2 socket.
async function holdHttp1(cert, port) {
  const paused = []
  for (let i = 0; i < 4; ++i) {
    const req = https.get({...connection(cert, port), path: "/export/256", agent: false})
    const [res] = await once(req, "response")
    assert.equal(res.statusCode, 200)
    assert.equal(res.headers["transfer-encoding"], "chunked")
    res.pause()
    paused.push(res)
  }
  return async () => {
    for (const response of paused) {
      assert.ok(!response.destroyed && !response.complete)
      response.destroy()
    }
  }
}

async function workload(s, pid, paths, headers, ms, runDownload) {
  const before = cpu(pid)
  const begin = performance.now()
  const until = begin + ms
  const queries = paths.map(async path => {
    const values = []
    do {
      const started = performance.now()
      const response = await call(s, path)
      const elapsed = performance.now() - started
      verify(path, response)
      values.push(elapsed)
    } while (performance.now() < until)
    return values
  })
  const [groups, beats, downloads] = await Promise.all([
    Promise.all(queries), headers ? heartbeat(s, headers, until) : [],
    runDownload ? runDownload(until) : [],
  ])
  const elapsed = performance.now() - begin
  const after = cpu(pid)
  const count = groups.reduce((n, group) => n + group.length, 0)
  return {
    elapsed_ms: round(elapsed), application_requests: count,
    application_rps: round(count * 1000 / elapsed),
    server_cpu_ms: ticks === null ? null : round((after - before) * 1000),
    by_path: Object.fromEntries([...new Set(paths)].map(path =>
      [path, timing(groups.filter((_, i) => paths[i] === path))])),
    ...(downloads.length > 0 && {downloads: timing([downloads]), mib_per_second: round(downloads.length * 1000 / elapsed)}),
    ...(headers && {heartbeat_pairs: timing([beats]), heartbeat_pairs_per_second: round(beats.length * 1000 / elapsed)}),
  }
}

async function second(files, port) {
  const session = connect(files, port)
  await once(session, "connect")
  return {run: until => download(session, until), close: () => session.destroy()}
}

// Fill both slots, prove saturation, then reset both slow streams.
// Each trial runs on its own connection after the measured load has
// drained. A 503 counts as a refusal, never as a successful fast reply.
async function reset(s) {
  const jobs = []
  const path = "/api/books/7"
  const wait = 200
  const missed = async (ms, active, gate) => {
    // The setup ran beyond a full delay. Let the jobs complete normally
    // and keep this attempt in the report. Never retry a measured reset.
    await Promise.all(jobs.map(async job => {
      let body = ""
      for await (const chunk of job.stream) body += chunk
      assert.equal(job.status, 200)
      assert.equal(body, "done")
    }))
    return {setup_ms: ms, waiting: active, admission_status: gate}
  }
  const start = performance.now()
  for (let n = 0; n < 2; n++) {
    const stream = s.request({":path": "/delay/" + wait})
    const job = {stream}
    stream.once("response", headers => { job.status = headers[":status"] })
    stream.end()
    jobs.push(job)
  }
  for (;;) {
    const probe = await call(s, "/health")
    verify("/health", probe)
    const active = Number(probe.headers["x-waiting"])
    assert.ok([0, 1, 2].includes(active), "missing wait counter")
    if (active === 2) break
    const elapsed = performance.now() - start
    if (elapsed >= wait) return missed(elapsed, active, null)
    await delay(1)
  }
  const gate = await call(s, path)
  const begin = performance.now()
  if (begin - start >= wait) {
    if (gate.status !== 503) verify(path, gate)
    return missed(begin - start, 2, gate.status)
  }
  assert.equal(gate.status, 503)
  for (const job of jobs) job.stream.close(constants.NGHTTP2_CANCEL)
  let refused = 0
  for (;;) {
    const response = await call(s, path)
    assert.ok(performance.now() - begin < 10000, "slots did not recover")
    if (response.status === 200) {
      const ms = performance.now() - begin
      verify(path, response)
      return {delay_ms: wait, waiting: 2, before_reset_ms: begin - start, retry_delay_ms: 2,
        refusals_after_reset: refused, fast_reply_ms: round(ms)}
    }
    assert.equal(response.status, 503)
    refused++
    await delay(2)
  }
}

const rows = []
await bothTransports(async files => {
  if (!files.length) return
  for (let i = 0; i < rounds; i++) {
    const order = adapters.slice(i % adapters.length).concat(adapters.slice(0, i % adapters.length))
    for (const [scenario, paths] of Object.entries(scenarios)) {
      // The linked demo adds counters to health replies. Compare the
      // unchanged worker response bodies instead.
      if (linked && scenario === "health") continue
      for (const adapter of order) {
        const beats = isolated || adapter === "heartbeat" || (combined && !["channels", "combined"].includes(adapter))
        const watching = adapter.startsWith("linked-")
        const mode = combined || beats ? "channels" : adapter.replace(/^linked-/, "")
        const args = streaming || mode === "h2" ? files : [...files, "--" + mode]
        const enabled = isolated || (streaming && adapter !== "h2") || (combined && adapter !== "channels")
        const settings = {BLOOD_STREAMS: enabled ? "on" : "off", BLOOD_LINKED: watching ? "on" : "off",
          BLOOD_WAIT_PROBE: "off"}
        await exercise(args, 5000, async (session, child, port) => {
          const headers = beats ? await join(session) : null
          const extra = adapter.startsWith("separate") ? await separated(files[0], port, adapter)
                      : adapter === "second-h2" ? await second(files, port) : null
          const h1 = adapter === "download-h1" ? client(files[0], port) : null
          const run = extra ? extra.run : adapter.startsWith("download") ? until => download(session, until, h1) : null
          const finish = adapter === "paused-h1" ? await holdHttp1(files[0], port) : await hold(session, adapter)
          try {
            await workload(session, child.pid, paths, headers, warmup, run)
            const sample = await workload(session, child.pid, paths, headers, duration, run)
            const connections = adapter === "paused-h1" ? 5 : extra || h1 ? 2 : 1
            rows.push({round:i + 1, scenario, adapter, connections, ...sample})
          } finally {
            await extra?.close()
            h1?.close()
            await finish()
          }
        }, settings)
        if (linked) {
          const row = rows.at(-1)
          row.missed_starts = []
          while (!row.reset) {
            assert.ok(row.missed_starts.length < 3, "could not start two concurrent waits")
            await exercise(args, 5000, async s => {
              const sample = await reset(s)
              if ("fast_reply_ms" in sample) row.reset = sample
              else row.missed_starts.push(sample)
            }, {...settings, BLOOD_WAIT_PROBE: watching ? "off" : "on"})
          }
        }
      }
    }
  }
})
console.log(JSON.stringify({
  node:process.version, cpu:cpus()[0]?.model, ticks_per_second:ticks, duration_ms:duration, warmup_ms:warmup,
  rounds, workers:2, admission:2, connections:combined || isolated ? "per row" : 1, threads:process.env.BLOOD_THREADS ?? "default",
  sha256:createHash("sha256").update(readFileSync(process.argv[2])).digest("hex"), rows,
}, null, 2))
