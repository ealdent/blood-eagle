// A slow HTTP/1.1 handler and any waiting request already own this route.
// HTTP/2 on the same port sees the same limit, including the retry hint.
import assert from "node:assert/strict"
import { once } from "node:events"
import { readFileSync, writeFileSync } from "node:fs"
import { setTimeout as delay } from "node:timers/promises"
import { connect } from "node:http2"
import { call } from "../http2/client.mjs"

const [ca, port, release] = process.argv.slice(2)
const client = connect("https://localhost:" + port, {ca: readFileSync(ca), family: 4})
try {
  await once(client, "connect")
  assert.equal(client.alpnProtocol, "h2")
  let seen = 0
  const offered = () => call(client, "/").then(response => { seen++; return response })
  const sameKey = release ? [offered(), offered()] : [offered()]
  const [busy, other, health] = await Promise.all([
    Promise.race(sameKey), call(client, "/other"), call(client, "/health")
  ])
  assert.equal(busy.status, 503)
  assert.equal(busy.headers["retry-after"], "1")
  assert.equal(other.status, 200)
  assert.equal(other.body.toString(), "other")
  assert.equal(health.status, 200)
  assert.equal(health.body.toString(), "ok")
  if (release) {
    // The queued stream stays parked until the HTTP/1 handler completes.
    await delay(600)
    assert.equal(seen, 1)
    writeFileSync(release, "")
    const [expired] = (await Promise.all(sameKey)).filter(item => item.id !== busy.id)
    assert.equal(expired.status, 503)
    assert.equal(expired.headers["retry-after"], "1")
    assert.equal(expired.headers["cache-control"], "no-store")
    assert.equal(expired.headers["x-request-id"], undefined)
    assert.equal(expired.body.toString(), "Service Unavailable\n")
    assert.equal((await call(client, "/")).status, 200)
  }
} finally {
  client.destroy()
}
