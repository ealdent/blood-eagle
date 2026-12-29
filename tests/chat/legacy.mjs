// Published Phoenix clients from both protocol generations share a room.
import assert from "node:assert/strict"
import {fileURLToPath} from "node:url"
import {chromium} from "playwright-core"

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH ?? "/usr/bin/chromium",
  args: ["--disable-dev-shm-usage"],
})
const mesh = process.argv.includes("--mesh")
const errors = []
const rejoin = process.argv[2] === "2"

async function prepare(name, legacy, poll) {
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  page.on("pageerror", error => errors.push(error.message))
  // Only the V2 WebSocket sender runs on the first node in mesh mode.
  const port = mesh && (legacy || poll) ? process.env.BLOOD_REMOTE_PORT : process.env.BLOOD_PORT
  await page.goto("http://127.0.0.1:" + port + "/health")
  const pkg = legacy ? "phoenix-legacy" : "phoenix"
  const script = new URL("./node_modules/" + pkg + "/priv/static/phoenix.js", import.meta.url)
  await page.addScriptTag({path: fileURLToPath(script)})
  return {page, name, legacy, poll}
}

async function open({page, name, legacy, poll}) {
  await page.evaluate(async ({name, legacy, poll, mesh}) => {
    const socket = new Phoenix.Socket("/socket", {
      params: {name}, timeout: 4000, transport: poll ? Phoenix.LongPoll : WebSocket,
    })
    const channel = socket.channel(mesh ? "room:books" : "room:history")
    const other = mesh ? socket.channel("room:books:2") : null
    let unaffected
    const received = []
    const attachments = []
    let prior
    let observed
    let transport
    let failures = 0
    channel.onError(reason => {
      if (reason?.reason === "channel_crash") failures++
    })
    let state = {}
    const noop = () => {}
    let list
    if (legacy) {
      channel.on("presence_state", snapshot => { state = Phoenix.Presence.syncState(state, snapshot) })
      channel.on("presence_diff", diff => { state = Phoenix.Presence.syncDiff(state, diff) })
      list = () => Phoenix.Presence.list(state, (key, entry) => [key, entry.metas])
    } else {
      const presence = new Phoenix.Presence(channel)
      list = () => presence.list((key, entry) => [key, entry.metas])
    }
    const reply = push => new Promise((resolve, reject) =>
      push.receive("ok", resolve).receive("error", err => reject(new Error(JSON.stringify(err))))
        .receive("timeout", () => reject(new Error("Timeout for " + name))))
    function binary(data) {
      const bytes = new Uint8Array(data)
      attachments.push(bytes.every((value, i) => value === (i & 255)) ? bytes.length : -1)
    }
    channel.on("attachment", binary)
    channel.on("message", payload => {
      if (mesh && payload instanceof ArrayBuffer) binary(payload)
      else received.push(payload)
    })
    const arm = () => {
      unaffected = other?.joinRef()
      prior = channel.joinRef()
      transport = socket.conn
      observed = failures
      return Object.fromEntries(list())[name][0].phx_ref
    }
    window.room = {
      state: () => Object.fromEntries(list()), received, attachments, arm,
      binary: () => reply(channel.push(mesh ? "message" : "attachment",
        Uint8Array.from({length: 8192}, (_, i) => i & 255).buffer)),
      post: body => reply(channel.push("message", mesh ? {author: name, body} : {body})),
      unaffected: () => !other || (other.isJoined() && other.joinRef() === unaffected),
      away: () => reply(channel.push("away", {})),
      recover: () => {
        arm()
        return reply(channel.push("recover", {}))
      },
      recovered: () => failures === observed + 1 && channel.isJoined() &&
        prior !== channel.joinRef() && transport === socket.conn,
      stable: () => failures === observed && channel.isJoined() &&
        prior === channel.joinRef() && transport === socket.conn,
      leave: () => reply(channel.leave()),
      disconnect: () => socket.disconnect(noop),
    }
    socket.connect()
    await reply(channel.join())
    if (other) await reply(other.join())
  }, {name, legacy, poll, mesh})
  return page
}

try {
  // Starting four isolated Chromium contexts at once can time out on
  // /health before a socket opens. Still connect and join concurrently.
  const tabs = [
    await prepare("old-websocket", true, false), await prepare("old-poll", true, true),
    await prepare("new-websocket", false, false), await prepare("new-poll", false, true),
  ]
  const clients = await Promise.all(tabs.map(open))
  const names = tabs.map(tab => tab.name)
  const expected = names.map(author => ({author, body: author + ' "📖"\n'}))
  for (const page of clients) {
    await page.waitForFunction(() => Object.keys(window.room.state()).length === 4)
  }
  for (let i = 0; i < clients.length; i++) {
    await clients[i].evaluate(body => window.room.post(body), expected[i].body)
  }
  await clients[1].evaluate(() => window.room.away())
  for (const page of clients) {
    await page.waitForFunction(() => window.room.received.length === 4 &&
      window.room.state()["old-poll"][0].status === "away")
    assert.deepEqual(await page.evaluate(() => window.room.received), expected)
  }
  for (const i of mesh ? [] : [0, 1]) {
    const name = names[i]
    const old = await clients[i].evaluate(name => window.room.state()[name][0].phx_ref, name)
    await clients[i].evaluate(() => window.room.recover())
    await clients[i].waitForFunction(() => window.room.recovered())
    for (const page of clients) {
      await page.waitForFunction(({name, old}) => {
        const live = window.room.state()[name]
        return live?.length === 1 && live[0].phx_ref !== old
      }, {name, old})
    }
  }
  // A V2 sender needs the same bytes at each V2 recipient. Only V1
  // recipients may be asked to renew their join, on the original transport.
  const refs = await Promise.all(clients.map(page => page.evaluate(() => window.room.arm())))
  await clients[2].evaluate(() => window.room.binary())
  if (rejoin) {
    for (const page of clients.slice(0, 2)) await page.waitForFunction(() => window.room.recovered())
  }
  // Once every reader sees this text message, all earlier packets must
  // have been handled, including polls limited to one packet per page.
  await clients[2].evaluate(() => window.room.post("after binary"))
  const current = []
  for (const [i, page] of clients.entries()) {
    await page.waitForFunction(({names, refs, rejoin}) => {
      const state = window.room.state()
      return window.room.received.length === 5 && names.every((name, index) =>
        state[name]?.length === 1 && (state[name][0].phx_ref !== refs[index]) === (rejoin && index < 2))
    }, {names, refs, rejoin})
    const view = await page.evaluate(() => ({
      attachments: window.room.attachments, last: window.room.received.at(-1),
      stable: window.room.stable(), recovered: window.room.recovered(), state: window.room.state(),
      unaffected: window.room.unaffected(),
    }))
    assert.deepEqual(view.last, {author: "new-websocket", body: "after binary"})
    assert.deepEqual(view.attachments, i < 2 ? [] : [8192])
    assert.equal(view.unaffected, true)
    assert.equal(view.stable, !rejoin || i >= 2)
    assert.equal(view.recovered, rejoin && i < 2)
    const snapshot = names.map(name => view.state[name][0].phx_ref)
    if (i === 0) current.push(...snapshot)
    else assert.deepEqual(snapshot, current)
  }
  await clients[0].evaluate(() => window.room.leave())
  for (const page of clients.slice(1)) {
    await page.waitForFunction(() => Object.keys(window.room.state()).length === 3)
    const present = await page.evaluate(() => Object.keys(window.room.state()).sort())
    assert.deepEqual(present, names.slice(1).sort())
  }
  for (const page of clients) await page.evaluate(() => window.room.disconnect())
  assert.deepEqual(errors, [])
  console.log("Phoenix 1.2.1 and 1.8.19 WebSocket and LongPoll passed with legacy binary",
    rejoin ? "rejoins" : "filtering", mesh ? "across nodes." : "on one node.")
} finally {
  await browser.close()
}
