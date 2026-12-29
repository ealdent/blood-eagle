// Keep the byte checks identical whether they run on the driver or its worker.
import assert from "node:assert/strict"
import {once} from "node:events"
import {Worker, isMainThread, parentPort, workerData} from "node:worker_threads"
import {call, connect} from "./client.mjs"
import {client} from "./negotiation.mjs"

const exportBlock = Buffer.from("0123456789abcdef".repeat(2048))
export async function download(s, until, h1) {
  const samples = []
  do {
    const begin = performance.now()
    const response = h1 ? await h1.invoke("/export/32") : await call(s, "/export/32")
    samples.push(performance.now() - begin)
    assert.equal(response.status, 200)
    if (h1) assert.equal(response.headers["transfer-encoding"], "chunked")
    assert.equal(response.body.length, 1048576)
    for (let offset = 0; offset < response.body.length; offset += exportBlock.length) {
      assert.ok(response.body.subarray(offset, offset + exportBlock.length).equals(exportBlock))
    }
  } while (performance.now() < until)
  return samples
}

// Worker timeOrigin is shared process-wide. Keep one TLS connection for
// warmup and measurement. The timer excludes worker startup and teardown.
export async function separated(cert, port, adapter) {
  const worker = new Worker(new URL(import.meta.url), {workerData: {cert, port, adapter}})
  const [ready] = await once(worker, "message")
  assert.equal(ready, "ready")
  return {
    async run(until) {
      const result = once(worker, "message")
      worker.postMessage(until)
      const [samples] = await result
      assert.ok(samples.length > 0)
      return samples
    },
    async close() {
      const exited = once(worker, "exit")
      worker.postMessage(null)
      const [code] = await exited
      assert.equal(code, 0)
    }
  }
}

if (!isMainThread) {
  const {cert, port, adapter} = workerData
  const h1 = adapter === "separate-h1" ? client(cert, port) : null
  const session = h1 ? null : connect([cert], port)
  if (session) await once(session, "connect")
  parentPort.on("message", async until => {
    if (until === null) {
      h1?.close()
      session?.destroy()
      parentPort.close()
    } else {
      parentPort.postMessage(await download(session, until, h1))
    }
  })
  parentPort.postMessage("ready")
}
