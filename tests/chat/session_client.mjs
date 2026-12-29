// The example itself serves the pinned upstream client from tests/chat.
// The browser holds only its own encrypted HTTP-only cookie and CSRF proof.
import assert from "node:assert/strict"
import {chromium} from "playwright-core"

const query = process.env.BLOOD_SESSION_PROOF === "query"
const base = "http://127.0.0.1:" + process.env.BLOOD_PORT
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})

async function status(page, label) {
  await page.waitForFunction(text => document.getElementById("status").textContent === text, label)
}

async function guest(mode) {
  const account = await browser.newContext()
  const page = await account.newPage()
  const requests = []
  const sockets = []
  const errors = []
  page.on("pageerror", error => errors.push(error.name))
  page.on("websocket", ws => sockets.push(new URL(ws.url()).searchParams.has("_csrf_token")))
  page.on("request", req => {
    const url = new URL(req.url())
    if (url.pathname !== "/socket/longpoll") return
    requests.push({
      query: url.searchParams.has("_csrf_token"),
      header: "x-phoenix-authtoken" in req.headers(),
      method: req.method(),
    })
  })
  page.setDefaultTimeout(8000)
  await page.goto(base)
  await status(page, "Signed out")
  await page.selectOption("#transport", mode)
  const denied = await page.evaluate(async () => {
    const initial = await (await fetch("/session")).json()
    window.priorProof = initial.csrf
    return (await fetch("/session/start", {method: "POST", headers: {"X-CSRF-Token": "wrong"}})).status
  })
  assert.equal(denied, 403)
  await page.click("#start")
  await status(page, "Connected")
  const subject = await page.textContent("#subject")
  assert.match(subject, /^[a-zA-Z0-9_-]{43}$/)
  assert.equal(await page.isVisible("#warning"), query)
  const [cookie] = await account.cookies()
  assert.equal(cookie?.name, "_guest_chat")
  assert.ok(cookie.httpOnly)
  assert.equal(await page.evaluate(() => document.cookie), "")
  await page.evaluate(() => {
    window.peers = new Map()
    window.additional = async (label, target, kind, variant) => {
      const data = await (await fetch("/session")).json()
      const proof = variant === "wrong" ? "incorrect" : variant === "stale" ? window.priorProof : data.csrf
      const options = data.query ? {params: {_csrf_token: proof}} : {authToken: proof}
      if (variant === "both") Object.assign(options, {params: {_csrf_token: proof}, authToken: proof})
      const socket = new Phoenix.Socket("/socket", {
        ...options, reconnectAfterMs: () => 60000,
        transport: kind === "ws" ? WebSocket : Phoenix.LongPoll,
      })
      const peer = {socket, stopped: false, replies: 0}
      window.peers.set(label, peer)
      return new Promise(resolve => {
        const timer = setTimeout(() => finish("timeout"), 5000)
        function finish(result) {
          clearTimeout(timer)
          resolve(result)
        }
        const closed = () => {
          peer.stopped = true
          finish("refused")
        }
        socket.onClose(closed)
        socket.onError(closed)
        socket.connect()
        peer.channel = socket.channel("account:" + target, {subject: target})
        peer.channel.join(3500)
          .receive("ok", answer => finish(answer.subject === target ? "joined" : "wrong actor"))
          .receive("error", () => finish("denied"))
          .receive("timeout", () => finish("timeout"))
      }).finally(() => {
        if (variant !== "hold") {
          socket.disconnect()
          window.peers.delete(label)
        }
      })
    }
  })
  return {page, subject, requests, sockets, errors}
}

async function echo(page, text) {
  await page.fill("#message", text)
  await page.click("#send")
  await page.waitForFunction(value => document.getElementById("result").textContent === value, text)
}

async function probe(page, target, kind, variant) {
  return page.evaluate(([destination, transport, test]) => {
    return window.additional(transport + test, destination, transport, test)
  }, [target, kind, variant])
}

try {
  const a = await guest("ws")
  const b = await guest("poll")
  assert.notEqual(a.subject, b.subject)
  await echo(a.page, "WebSocket · 雪")
  await echo(b.page, "Long poll · café")
  assert.deepEqual(a.sockets, [query])
  assert.ok(b.requests.some(item => item.method === "GET" && item.header === !query))
  assert.ok(b.requests.some(item => item.method === "POST" && !item.header))
  assert.ok(b.requests.every(item => item.query === query))
  for (const kind of ["ws", "poll"]) {
    assert.equal(await probe(a.page, b.subject, kind, "foreign"), "denied")
    assert.equal(await probe(a.page, a.subject, kind, "wrong"), "refused")
    assert.equal(await probe(a.page, a.subject, kind, "stale"), "refused")
    assert.equal(await probe(a.page, a.subject, kind, "both"), "refused")
    assert.equal(await probe(a.page, a.subject, kind, "hold"), "joined")
  }
  await a.page.selectOption("#transport", "poll")
  await status(a.page, "Connected")
  await echo(a.page, "<b>still the first account</b>")
  assert.equal(await a.page.locator("#result b").count(), 0)
  assert.equal(await a.page.textContent("#subject"), a.subject)

  const confirmed = await a.page.evaluate(async () => {
    const response = await fetch("/session")
    if (!response.headers.get("cache-control")?.includes("no-store")) return false
    const profile = await response.json()
    if (Object.keys(profile).sort().join(",") !== "csrf,query,subject") return false
    if (profile.csrf === window.priorProof) return false
    window.priorProof = profile.csrf
    for (const peer of window.peers.values()) {
      if (peer.stopped || !peer.channel.isJoined()) return false
      const ok = await new Promise(resolve => peer.channel.push("echo", {text: "before logout"}, 3000)
        .receive("ok", reply => resolve(reply.text === "before logout" && reply.subject === profile.subject))
        .receive("error", () => resolve(false)).receive("timeout", () => resolve(false)))
      if (!ok) return false
    }
    return window.peers.size === 2
  })
  assert.ok(confirmed, "both saved transports answered before revocation")

  // Only the page's own connection is closed by its sign-out action.
  // The other two sockets stay open until the server checks the grant.
  await a.page.click("#end")
  await status(a.page, "Signed out")
  await a.page.evaluate(() => {
    for (const peer of window.peers.values()) {
      if (!peer.stopped) peer.channel.push("echo", {text: "after logout"}).receive("ok", () => peer.replies++)
    }
  })
  await a.page.waitForFunction(() => window.peers.size === 2 &&
    Array.from(window.peers.values()).every(p => p.stopped))
  assert.deepEqual(await a.page.evaluate(() => Array.from(window.peers.values(), p => p.replies)), [0, 0])
  assert.equal(await probe(a.page, a.subject, "ws", "signed-out"), "refused")
  await echo(b.page, "Other session remains active")
  await a.page.click("#start")
  await status(a.page, "Connected")
  const replacement = await a.page.textContent("#subject")
  assert.notEqual(replacement, a.subject)
  for (const kind of ["ws", "poll"]) {
    assert.equal(await probe(a.page, a.subject, kind, "previous"), "denied")
    assert.equal(await probe(a.page, replacement, kind, "stale"), "refused")
  }
  await echo(a.page, "Replacement session")
  assert.deepEqual(a.errors, [])
  assert.deepEqual(b.errors, [])
  console.log("Phoenix verified private topics, proof selection and logout on WebSocket and polling (" +
    (query ? "explicit query" : "authToken") + ").")
} finally {
  await browser.close()
}
