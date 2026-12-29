// Verify request admission independently of application and worker timing.
import assert from "node:assert/strict"
import {once} from "node:events"
import {setTimeout as delay} from "node:timers/promises"
import {call} from "./client.mjs"

const maximum = 131072

export async function early(session, size, status, bytes) {
  const headers = {":method": "POST", ":path": "/echo?source=slow"}
  if (size !== undefined) {
    headers["content-length"] = String(size)
    headers.expect = "100-continue"
  }
  const stream = session.request(headers, {endStream: false})
  const notices = []
  stream.on("headers", head => notices.push(head[":status"]))
  const completed = once(stream, "response", {signal: AbortSignal.timeout(5000)})
  try {
    // Keep the sending half open. A complete-message implementation cannot
    // answer the request until the missing END_STREAM or the body deadline.
    if (bytes) stream.write(bytes)
    const [reply] = await completed
    assert.equal(reply[":status"], status)
    assert.deepEqual(notices, status === 408 && size !== undefined ? [100] : [])
  } finally {
    stream.close()
  }
}

export async function admission(session) {
  const partial = session.request({":path": "/echo", ":method": "POST"})
  const echoed = []
  partial.on("data", data => echoed.push(data))
  const done = once(partial, "end")
  partial.write("sibling")
  try {
    // The first refusal must precede Continue. The second crosses the
    // same bound in DATA frames with no declared length or END_STREAM.
    await early(session, maximum + 1, 413)
    await early(session, undefined, 413, Buffer.alloc(maximum + 1, 0x77))
    assert.equal((await call(session, "/health")).status, 200)
    partial.end(" finished")
    await done
    assert.equal(Buffer.concat(echoed).toString(), "sibling finished")
    const accepted = Buffer.alloc(maximum, 0x3f)
    const response = await call(session, "/echo", "POST", accepted, {"content-length": String(maximum)})
    assert.equal(response.status, 200)
    assert.deepEqual(response.body, accepted)
  } finally {
    partial.close()
  }
}

export async function bodyExpiry(session, child) {
  const stalled = early(session, 5, 408)
  const replies = await Promise.all([call(session, "/api/books/9"), call(session, "/health")])
  assert.deepEqual(replies.map(r => r.status), [200, 200])
  await stalled
  assert.equal((await call(session, "/health")).status, 200)
  if (process.platform === "linux") await lateBody(session, child)
}

// Simulate a busy listener. The deadline and the final DATA frame are both
// ready in its next turn. Late input must not enter an application worker.
async function lateBody(session, child) {
  const stream = session.request({":method": "POST", ":path": "/echo",
    "content-length": "5", expect: "100-continue"}, {endStream: false})
  const completed = once(stream, "response", {signal: AbortSignal.timeout(5000)})
  stream.resume()
  await once(stream, "continue", {signal: AbortSignal.timeout(3000)})
  assert.ok(process.kill(child.pid, "SIGSTOP"))
  try {
    await delay(450)
    await new Promise((resolve, reject) => stream.end("after", err => err ? reject(err) : resolve()))
  } finally {
    process.kill(child.pid, "SIGCONT")
  }
  const [reply] = await completed
  assert.equal(reply[":status"], 408)
  assert.equal((await call(session, "/health")).status, 200)
}
