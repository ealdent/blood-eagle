// Stock Node HTTP/1 and HTTP/2 clients on two TLS listeners. Only long-poll
// requests are permitted on the separate authenticated peer connections.
import assert from "node:assert/strict"
import {execFileSync} from "node:child_process"
import {once} from "node:events"
import {mkdtempSync, rmSync} from "node:fs"
import {constants} from "node:http2"
import net from "node:net"
import {tmpdir} from "node:os"
import {join} from "node:path"
import {setTimeout as delay} from "node:timers/promises"
import {fileURLToPath} from "node:url"
import {bothTransports, call, exercise} from "../http2/client.mjs"
import {client} from "../http2/negotiation.mjs"

if (!process.argv[2]) throw new Error("provide the negotiated_chat executable")

const origin = "https://localhost"
const authority = {":authority": "localhost", origin}
const header = key => ({"x-phoenix-longpoll-token": key})
const target = (name, version = "2.0.0") => "/socket/longpoll?vsn=" + version + "&name=" + name
const beat = ref => [null, ref, "phoenix", "heartbeat", {}]

async function request(session, name, token, packet) {
  const headers = token ? {...authority, ...header(token)} : authority
  const answer = await call(session, target(name), packet ? "POST" : "GET",
    packet ? JSON.stringify(packet) : null, headers)
  assert.equal(answer.status, 200)
  assert.equal(answer.headers["cache-control"], "no-store")
  assert.equal(answer.headers["access-control-allow-origin"], origin)
  return JSON.parse(answer.body)
}

async function open(session, name, node) {
  const reply = await request(session, name)
  assert.equal(reply.status, 410)
  assert.ok(reply.token.startsWith(node + "."))
  return reply.token
}

async function ready(session, node) {
  const until = performance.now() + 8000
  for (;;) {
    const reply = await request(session, "probe", node + "." + "q".repeat(32))
    if (reply.status === 410) return
    assert.equal(reply.status, 500)
    assert.ok(performance.now() < until, "poll link did not become ready")
    await delay(10)
  }
}

async function send(s, name, token, packet) {
  assert.equal((await request(s, name, token, packet)).status, 200)
}

async function messages(s, name, token) {
  const reply = await request(s, name, token)
  assert.equal(reply.status, 200)
  assert.ok(reply.token === token)
  return reply.messages.map(text => JSON.parse(text))
}

function expectBeat(replies, ref) {
  assert.equal(replies.length, 1)
  const [, id, topic, event, reply] = replies[0]
  assert.deepEqual([id, topic, event, reply.status], [ref, "phoenix", "phx_reply", "ok"])
}

async function slowJoin(owner, front, key) {
  await send(front, "Alan", key, ["s", "slow", "room:slow", "phx_join", {delay: 900, label: "owner"}])
  const deadline = performance.now() + 5000
  const joining = async s => JSON.parse((await call(s, "/stats")).body).joining
  while ((await joining(owner)) === 0) {
    assert.ok(performance.now() < deadline, "join never reached its owner")
    await delay(10)
  }
  assert.equal(await joining(front), 0)
  await send(front, "Alan", key, beat("during-join"))
  expectBeat(await messages(front, "Alan", key), "during-join")
  assert.equal(await joining(owner), 1)
  for (;;) {
    const page = await request(front, "Alan", key)
    assert.ok(performance.now() < deadline, "join reply did not arrive")
    if (page.status === 204) continue
    assert.equal(page.status, 200)
    const [, ref, , event, reply] = JSON.parse(page.messages[0])
    assert.deepEqual([ref, event, reply.status], ["slow", "phx_reply", "ok"])
    assert.deepEqual(reply.response, {reader: "Alan", label: "owner"})
    break
  }
}

async function mixed(a, b, tls, port, first, second) {
  // The front permits 2.1.x but the owner permits only 2.0.x. Both
  // validate the original query before a resumed POST can affect a session.
  const postAs = (name, token, version) => call(b, target(name, version), "POST",
    JSON.stringify(beat(version)), {...authority, ...header(token)})
  assert.equal((await postAs("Alan", first, "2.1.3")).status, 400)
  assert.equal((await postAs("Sam", second, "2.2.1")).status, 400)
  assert.equal((await postAs("Sam", second, "2.1.3")).status, 200)
  expectBeat(await messages(b, "Sam", second), "2.1.3")
  assert.equal((await postAs("Alan", first, "2.0.13")).status, 200)
  expectBeat(await messages(a, "Alan", first), "2.0.13")

  const remote = messages(b, "Alan", first)
  const local = messages(b, "Sam", second)
  // An unrelated request must not queue behind the held H2 streams.
  assert.equal((await call(b, "/health")).status, 200)
  await Promise.all([send(b, "Sam", second, beat("local")), send(b, "Alan", first, beat("remote"))])
  expectBeat(await remote, "remote")
  expectBeat(await local, "local")

  const reset = b.request({":path": target("Alan"), ...authority, ...header(first)})
  reset.end()
  // Ordered H2 admission, then the one-waiter refusal confirms the remote
  // GET reached its owner before the RST_STREAM leaves this client.
  assert.equal((await request(b, "Alan", first)).status, 500)
  const closed = once(reset, "close")
  reset.close(constants.NGHTTP2_CANCEL)
  await closed
  assert.equal((await call(b, "/health")).status, 200)
  const waiting = messages(b, "Alan", first)
  await send(b, "Alan", first, beat("after-reset"))
  expectBeat(await waiting, "after-reset")

  // An HTTP/1 resumption can wake another H2 stream on the same listener.
  const h1 = client(tls[0], port)
  try {
    const poll = messages(b, "Alan", first)
    const post = await h1.invoke(target("Alan", "2.0.9"), "POST", Buffer.from(JSON.stringify(beat("h1"))), {
      host: "localhost", origin, ...header(first)
    })
    assert.equal(post.negotiated, "http/1.1")
    assert.equal(post.status, 200)
    assert.equal(JSON.parse(post.body).status, 200)
    expectBeat(await poll, "h1")
  } finally { h1.close() }

  // A GET and staged POST use the same physical connection on the
  // forwarding listener. The owner's per-turn limit is eight frames.
  const frames = Array.from({length: 97}, (_, i) => JSON.stringify(beat("batch-" + i)))
  const headers = {...authority, ...header(first), "content-type": "application/x-ndjson"}
  // Each frame has six JSON values. The owner has room for exactly 97.
  // A failed reservation must leave the next GET empty and ready to park.
  const extra = JSON.stringify(beat("excess"))
  const refused = await call(b, target("Alan"), "POST", [...frames, extra].join("\n"), headers)
  assert.equal(refused.status, 200)
  assert.deepEqual(JSON.parse(refused.body), {status: 500, token: "", messages: []})
  const pending = messages(b, "Alan", first)
  assert.equal((await request(b, "Alan", first)).status, 500)
  const submitted = call(b, target("Alan"), "POST", frames.join("\n"), headers)
  const batch = await pending
  assert.ok(batch.length > 0 && batch.length < frames.length)
  const ack = await submitted
  assert.equal(ack.status, 200)
  assert.deepEqual(JSON.parse(ack.body), {status: 200, token: "", messages: []})
  while (batch.length < frames.length) batch.push(...await messages(a, "Alan", first))
  assert.equal(batch.length, frames.length)
  batch.forEach((frame, i) => expectBeat([frame], "batch-" + i))

  await slowJoin(a, b, first)

  // This example grants only polls. No Presence data may be replicated
  // between independent rooms with the same name on the two listeners.
  for (const [s, name, token] of [[b, "Alan", first], [a, "Sam", second]]) {
    await send(s, name, token, ["1", "1", "room:books", "phx_join", {}])
    const [joined, state] = await messages(s, name, token)
    assert.equal(joined[4].status, "ok")
    assert.equal(state[3], "presence_state")
    assert.deepEqual(Object.keys(state[4]), [name])
  }
  await send(b, "Alan", first, beat("reader"))
  expectBeat(await messages(b, "Alan", first), "reader")
}

// The issuing owner requires regular GETs. The forwarding listener
// keeps its default activity policy. A stream of valid POSTs may deliver
// work, but cannot keep an unread remote inbox alive.
async function unattended(owner, front) {
  const counters = async () => JSON.parse((await call(owner, "/stats")).body)
  const token = await open(owner, "away", 1)
  const before = await counters()
  await send(front, "away", token, ["a", "pending", "room:slow", "phx_join", {delay: 5000}])
  assert.equal((await counters()).joining, 1)
  const end = performance.now() + 6000
  let accepted = 0
  while (true) {
    const reply = await request(front, "away", token, beat("unread"))
    if (reply.status === 410) {
      assert.deepEqual(reply, {status: 410, token: "", messages: []})
      break
    }
    assert.equal(reply.status, 200)
    assert.ok(performance.now() < end, "remote POST extended an unread session")
    accepted++
    await delay(120)
  }
  assert.ok(accepted >= 2)
  let after = await counters()
  while (after.joining !== 0) {
    assert.ok(performance.now() < end, "expired poll retained its join worker")
    await delay(15)
    after = await counters()
  }
  assert.equal(after.cancelled, before.cancelled + 1)
  assert.equal(after.timed_out, before.timed_out)
  for (const listener of [owner, front]) {
    assert.deepEqual(await request(listener, "away", token), {status: 410, token: "", messages: []})
  }
}

async function reserve() {
  const listener = net.createServer()
  listener.listen(0, "127.0.0.1")
  await once(listener, "listening")
  return listener
}

await bothTransports(async tls => {
  if (!tls.length) return
  const identities = mkdtempSync(join(tmpdir(), "negotiated-peers-"))
  try {
    const issuer = fileURLToPath(new URL("./identities.py", import.meta.url))
    execFileSync("python3", [issuer, identities], {stdio: "pipe"})
    const listeners = await Promise.all([reserve(), reserve()])
    const ports = listeners.map(l => l.address().port)
    await Promise.all(listeners.map(l => new Promise(resolve => l.close(resolve))))
    const env = n => ({
      BLOOD_NODE: String(n), BLOOD_PEER_PORT: String(ports[n - 1]),
      BLOOD_PEERS: (3 - n) + "=" + ports[2 - n], BLOOD_POLL_PEERS: String(3 - n),
      BLOOD_MESH_TLS: join(identities, String(n)), BLOOD_SOCKET_TOKEN: "",
      ...(n === 1 ? {
        BLOOD_POLL_RECEIVE_IDLE_MS: "2800", BLOOD_POLL_DISPATCH: "8", BLOOD_POLL_PENDING_JSON_VALUES: "582"
      } : {}),
      BLOOD_V2_REQUIREMENT: n === 1 ? "~2.0.0" : ">=2.0.0, <2.2.0"
    })
    await exercise(tls, 5000, async a => {
      let pending
      await exercise(tls, 5000, async (b, _, port) => {
        await Promise.all([ready(a, 2), ready(b, 1)])
        const first = await open(a, "Alan", 1)
        const second = await open(b, "Sam", 2)
        await mixed(a, b, tls, port, first, second)
        await unattended(a, b)
        pending = request(a, "Sam", second)
        assert.equal((await request(a, "Sam", second)).status, 500)
        // The inner listener now exits while the outer one holds a GET.
      }, env(2))
      const result = await pending
      assert.equal(result.status, 500)
      assert.equal(result.messages.length, 0)
      assert.equal((await call(a, "/health")).status, 200)
    }, env(1))
  } finally {
    rmSync(identities, {recursive: true, force: true})
  }
})
console.log("Authenticated cross-owner H2 polls, staged POST, receive expiry, serializer ranges, stream reset, HTTP/1 wake, isolation and shutdown passed")
