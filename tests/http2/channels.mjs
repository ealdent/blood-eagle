// TLS ALPN selects h2 for a multiplexed client and HTTP/1.1 for a WebSocket
// upgrade. All streams and connections belong to one server process.
import assert from "node:assert/strict"
import {execFile} from "node:child_process"
import {createHash, X509Certificate} from "node:crypto"
import {once} from "node:events"
import {readFileSync} from "node:fs"
import {constants} from "node:http2"
import {fileURLToPath} from "node:url"
import {promisify} from "node:util"
import {setTimeout as delay} from "node:timers/promises"
import {bothTransports, call, connect, exercise} from "./client.mjs"
import {observeWaits, probe} from "./waiting.mjs"
import {client, negotiate} from "./negotiation.mjs"

const target = "/socket/longpoll?vsn=2.0.0&name="
const names = ["Ada", "Kit"]
const header = token => ({"x-phoenix-longpoll-token": token})
const beat = ref => JSON.stringify([null, ref, "phoenix", "heartbeat", {}])
const open = async (session, name) => {
  const response = await call(session, target + name)
  assert.equal(response.status, 200)
  assert.equal(response.headers["cache-control"], "no-store")
  const {status, token} = JSON.parse(response.body)
  assert.equal(status, 410)
  assert.ok(token)
  return token
}
const read = async (session, name, token) => {
  const response = await call(session, target + name, "GET", null, header(token))
  assert.equal(response.status, 200)
  return JSON.parse(response.body)
}
const write = async (session, name, token, ref) => {
  const reply = await call(session, target + name, "POST", beat(ref), header(token))
  assert.equal(reply.status, 200)
  assert.equal(JSON.parse(reply.body).status, 200)
}
function expectBeat(result, ref) {
  assert.equal(result.status, 200)
  assert.equal(result.messages.length, 1)
  const [, id, topic, event, reply] = JSON.parse(result.messages[0])
  assert.deepEqual([id, topic, event, reply.status], [ref, "phoenix", "phx_reply", "ok"])
}

// Node can submit HEADERS for the next stream before flushing a queued
// RST_STREAM. Wait for local close, then read a reply on the same session.
async function reset(session, stream) {
  const closed = once(stream, "close")
  stream.close(constants.NGHTTP2_CANCEL)
  await closed
  assert.equal((await call(session, "/health")).status, 200)
}

async function streamPolls(session, files, port) {
  const [a, b] = await Promise.all(names.map(name => open(session, name)))
  assert.notEqual(a, b)
  const first = read(session, names[0], a)
  const second = read(session, names[1], b)
  assert.equal((await call(session, "/health")).status, 200)
  // A duplicate GET is refused without evicting the original waiter.
  assert.equal((await read(session, names[0], a)).status, 500)
  await write(session, names[1], b, "late")
  expectBeat(await second, "late")
  await write(session, names[0], a, "first")
  expectBeat(await first, "first")

  const old = session.request({":path": target + names[0], ...header(a)})
  old.end()
  await call(session, "/health")
  await reset(session, old)
  const fresh = read(session, names[0], a)
  await write(session, names[0], a, "after-reset")
  expectBeat(await fresh, "after-reset")

  const lost = connect(files, port)
  await once(lost, "connect")
  const detached = lost.request({":path": target + names[1], ...header(b)})
  detached.end()
  await call(lost, "/health")
  assert.equal((await read(session, names[1], b)).status, 500)
  const closed = once(lost, "close")
  lost.destroy()
  await closed
  // The close event is local. The replacement connection can overtake
  // EOF on the old one. Confirm an empty poll is admitted before sending
  // a message, or that message could go to the departing connection.
  const until = performance.now() + 700 // shorter than the 1 s poll lifetime
  for (;;) {
    const result = await read(session, names[1], b)
    if (result.status === 204) break
    assert.equal(result.status, 500)
    assert.ok(performance.now() < until, "departed poll still owns this session")
    await delay(5)
  }
  const resumed = read(session, names[1], b)
  await write(session, names[1], b, "reattached")
  expectBeat(await resumed, "reattached")

  const refused = await call(session, target + names[1], "GET", null, {...header(b), origin: "https://other.example"})
  assert.equal(refused.status, 403)
  const {invoke, close} = client(files[0], port)
  try {
    const pending = read(session, names[0], a)
    // A poll POST on a different protocol addresses the same session.
    const answer = await invoke(target + names[0], "POST", Buffer.from(beat("over-https")),
      {...header(a), Host: "localhost:" + port, "Content-Type": "application/json"})
    assert.equal(JSON.parse(answer.body).status, 200)
    expectBeat(await pending, "over-https")
  } finally { close() }
}

async function stock(files, port) {
  const key = new X509Certificate(readFileSync(files[0])).publicKey.export({type:"spki", format:"der"})
  const digest = createHash("sha256").update(key).digest("base64")
  const script = fileURLToPath(new URL("../chat/phoenix.mjs", import.meta.url))
  const {stdout} = await promisify(execFile)(process.execPath, [script], {
    timeout: 30000, env: {...process.env, BLOOD_PORT:String(port), BLOOD_HTTPS:"1", BLOOD_TEST_SPKI:digest},
  })
  process.stdout.write(stdout)
}

await bothTransports(async files => {
  if (!files.length) return
  const args = [...files, "--channels"]
  await exercise(args, 5000, async (s, _, port) => {
    // A single HTTP/2 connection holds a live feed alongside long polls.
    // A publication from the other negotiated protocol must wake the feed.
    const feed = s.request({":path": "/events/lobby"})
    feed.end()
    const [headers] = await once(feed, "response")
    assert.equal(headers[":status"], 200)
    assert.match(headers["content-type"], /^text\/event-stream/)
    let received = ""
    feed.setEncoding("utf8")
    feed.on("data", part => { received += part })
    await streamPolls(s, files, port)
    const token = await open(s, "Sam")
    const slow = [call(s, "/delay/2000"), call(s, "/delay/2000")]
    await probe(s, 2)
    assert.equal((await call(s, "/api/books/12")).status, 503)
    const waiting = read(s, "Sam", token)
    await write(s, "Sam", token, "busy")
    expectBeat(await waiting, "busy")
    assert.equal((await call(s, "/api/books/12")).status, 503)
    for (const reply of await Promise.all(slow)) assert.equal(reply.status, 200)
    const idle = await read(s, "Sam", token)
    assert.equal(idle.status, 204)
    if (process.argv.includes("--browser")) await stock(files, port)
    const http1 = client(files[0], port)
    try {
      const response = await http1.invoke("/publish/lobby", "POST", Buffer.from("via HTTP/1"))
      assert.equal(response.status, 200)
      assert.equal(response.body.toString(), "1")
      for (let i = 0; i < 400 && !received.includes("data: via HTTP/1\n\n"); ++i) await delay(5)
      assert.match(received, /data: lobby\n\n/)
      assert.match(received, /data: via HTTP\/1\n\n/)
      const result = await call(s, "/export/8")
      assert.equal(result.status, 200)
      assert.equal(result.body.length, 8 * 32768)
    } finally { http1.close() }
    await reset(s, feed)
    const after = await call(s, "/publish/lobby", "POST", Buffer.from("after reset"))
    assert.equal(after.status, 200)
    assert.equal(after.body.toString(), "0")
  }, {BLOOD_STREAMS:"on", ...observeWaits})
  await exercise(args, 5000, async (s, child) => {
    let clean = false
    s.on("goaway", code => { assert.equal(code, 0); clean = true })
    const slow = call(s, "/delay/800")
    await probe(s, 1)
    assert.ok(child.kill("SIGTERM"))
    assert.equal((await slow).status, 200)
    assert.ok(clean)
  }, observeWaits)
  await exercise(args, 5000, async (s, _, port) => {
    const h1 = client(files[0], port)
    try {
      const first = await h1.invoke("/health")
      const second = await h1.invoke("/health")
      assert.equal(first.socket, second.socket)
      assert.equal(second.headers.connection, "close")
      const large = Buffer.alloc(1536, 120)
      const reject = await h1.invoke("/echo", "POST", large, {Expect:"100-continue"})
      assert.equal(reject.continued, true)
      assert.equal(reject.status, 500)
      assert.notEqual(reject.socket, second.socket)
      assert.equal((await call(s, "/echo", "POST", large)).status, 500)
      // HEAD sends the representation length, without charging a payload.
      const headers = {cookie: "a=" + "b".repeat(1500)}
      const one = await h1.invoke("/session", "HEAD", null, headers)
      const two = await call(s, "/session", "HEAD", null, headers)
      for (const answer of [one, two]) {
        assert.equal(answer.status, 200)
        assert.equal(answer.body.length, 0)
        assert.equal(answer.headers["content-length"], "1502")
      }
      assert.equal((await call(s, "/api/books/7")).status, 200)
    } finally { h1.close() }
  }, {BLOOD_HTTP1_REQUESTS:"2", BLOOD_RESPONSE_BYTES:"1024"})
  await exercise(args, 5000, async s => {
    const token = await open(s, "Nora")
    const poll = read(s, "Nora", token)
    // The extra stream refreshes the idle timer while a longer poll is pending.
    await delay(60)
    assert.equal((await call(s, "/health")).status, 200)
    assert.equal((await poll).status, 204)
    assert.equal((await call(s, "/health")).status, 200)
  }, {BLOOD_IDLE_MS:"350"})
  await negotiate(files, "--channels")
  console.log("Passed reset, resume, origin, cross-protocol delivery, overload, response budgets, poll deadlines and drain checks.")
})
