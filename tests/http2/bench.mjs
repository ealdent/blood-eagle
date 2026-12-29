// Measure client-visible completion times for two streams sharing a connection.
import assert from "node:assert/strict"
import {client} from "./negotiation.mjs"
import {call, exercise, bothTransports} from "./client.mjs"

function summary(values) {
  values.sort((a, b) => a - b)
  const percentile = q => Number(values[Math.ceil(values.length * q) - 1].toFixed(3))
  return {count: values.length, p50: percentile(0.5), p95: percentile(0.95), p99: percentile(0.99)}
}

async function measure(delayedCall, fastCall, pairs) {
  let first = 0
  const start = performance.now()
  const slow = []
  const fast = []
  for (let i = 0; i < pairs; i++) {
    const begin = performance.now()
    const delayed = delayedCall("/delay/20").then(response => {
      slow.push(performance.now() - begin)
      assert.equal(response.status, 200)
      assert.equal(response.body.toString(), "done")
    })
    const immediate = fastCall("/api/books/7").then(response => {
      fast.push(performance.now() - begin)
      assert.equal(response.status, 200)
      assert.deepEqual(JSON.parse(response.body), {id: 7, query: ""})
    })
    await Promise.all([delayed, immediate])
    if (fast[i] < slow[i]) first++
  }
  return {elapsed_ms: Math.round(performance.now() - start), fast_first: first,
          delayed_ms: summary(slow), fast_ms: summary(fast)}
}

const samples = Number(process.argv[3] || 100)
assert.ok(Number.isInteger(samples) && samples > 0 && samples <= 1000)
const flag = process.argv[4]
assert.ok([undefined, "--negotiate", "--channels", "--compare"].includes(flag))
const extra = flag === "--compare" ? ["--negotiate", "--channels"] : flag ? [flag] : []
const rows = []
await bothTransports(async files => {
  await exercise(files, 10000, async s => {
    const stream = path => call(s, path)
    await measure(stream, stream, 10)
    rows.push({tls: files.length !== 0, ...await measure(stream, stream, samples)})
  })
  if (!files.length) return
  for (const mode of extra) {
    await exercise([...files, mode], 10000, async (s, _child, port) => {
      const socket = client(files[0], port)
      const stream = path => call(s, path)
      try {
        const adapter = mode.slice(2)
        if (flag !== "--negotiate") {
          await measure(stream, stream, 10)
          rows.push({tls: true, adapter, connections: 1, delayed_protocol: "h2", fast_protocol: "h2",
            ...await measure(stream, stream, samples)})
        }
        for (const first of [true, false]) {
          const slow = first ? socket.invoke : stream
          const fast = first ? stream : socket.invoke
          await measure(slow, fast, 10)
          rows.push({tls: true, adapter, connections: 2, delayed_protocol: first ? "http/1.1" : "h2",
            fast_protocol: first ? "h2" : "http/1.1", ...await measure(slow, fast, samples)})
        }
      } finally { socket.close() }
    })
  }
})
console.log(JSON.stringify({node: process.version, streams: 2, workers: 2, delay_ms: 20, rows}, null, 2))
