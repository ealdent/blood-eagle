// Exercise the stock transport switch. Only the loopback example worker
// simulates latency. The browser uses the published client unchanged.
import assert from "node:assert/strict"

export async function fallback(page, {token, mounted, admin}) {
  const attempts = []
  page.on("websocket", ws => attempts.push(new URL(ws.url()).pathname))
  const result = await page.evaluate(async ({token, mounted}) => {
    const until = async (condition, label) => {
      const end = performance.now() + 8000
      while (!await condition()) {
        if (performance.now() > end) throw new Error("timeout waiting for " + label)
        await new Promise(resolve => setTimeout(resolve, 15))
      }
    }
    const reply = request => new Promise((resolve, reject) => request
      .receive("ok", resolve).receive("error", () => reject(Error("refused")))
      .receive("timeout", () => reject(Error("request timeout"))))
    // Wait for a heartbeat queued after leave on this connection so
    // disconnect cannot abort a pending POST containing the leave.
    const flushed = socket => new Promise((resolve, reject) => {
      const connection = socket.conn
      const timer = setTimeout(() => reject(Error("heartbeat timed out")), 5000)
      if (!socket.ping(() => {
        clearTimeout(timer)
        if (socket.conn === connection) resolve()
        else reject(Error("connection changed before reply"))
      })) {
        clearTimeout(timer)
        reject(Error("not connected"))
      }
    })
    const counters = async () => (await fetch("/stats", {cache: "no-store"})).json()
    const automatic = (name, delay = 0) => {
      const path = mounted ? "/readers/" + name + "/socket" : "/socket"
      return new Phoenix.Socket(path, {
        params: {name, connect_delay: delay}, authToken: () => token, longPollFallbackMs: 550,
        reconnectAfterMs: () => 150, rejoinAfterMs: () => 100, timeout: 8500,
      })
    }

    // A queued join must not delay the transport health check. Its
    // callback runs for longer than the fallback threshold.
    const primary = automatic("healthy")
    const slow = primary.channel("room:slow", {delay: 1350, label: "healthy"})
    primary.connect()
    const joined = await reply(slow.join())
    if (joined.reader !== "healthy" || !(primary.conn instanceof WebSocket)) {
      throw Error("a slow join triggered a fallback")
    }
    const connection = primary.conn
    await reply(slow.leave())
    const watcher = primary.channel("room:switch")
    const state = new Phoenix.Presence(watcher)
    const recorded = []
    state.onJoin((key, _, added) => {
      if (key === "pending_auto") recorded.push(...added.metas.map(m => m.phx_ref))
    })
    await reply(watcher.join())
    const count = name => state.list((key, value) => key === name ? value.metas.length : 0)
      .reduce((sum, n) => sum + n, 0)
    await until(() => count("healthy") === 1, "the observer")

    // A slow *connection* does require fallback. The primary worker may
    // still be unwinding when the authorized poll tries to enter.
    const before = await counters()
    const client = automatic("pending_auto", 1350)
    const room = client.channel("room:switch")
    const opened = []
    client.onOpen(() => opened.push(client.conn instanceof Phoenix.LongPoll ? "poll" : "ws"))
    client.connect()
    const ready = reply(room.join())
    await until(async () => (await counters()).connecting > 0, "the pending admission")
    await reply(watcher.push("away", {}))
    await ready
    await until(() => count("pending_auto") === 1, "one authorized device")
    await until(async () => (await counters()).pending === 0, "the abandoned admission")
    const after = await counters()
    const bytes = await reply(room.push("echo", new Uint8Array([0, 255, 11]).buffer))

    // The client remembers the fallback for this tab. The next
    // connection must start directly on long polling.
    const next = automatic("remembered")
    const sibling = next.channel("room:switch")
    next.connect()
    await reply(sibling.join())
    await until(() => count("remembered") === 1, "the second poll")
    if (!(next.conn instanceof Phoenix.LongPoll)) throw Error("fallback was not remembered")
    await reply(sibling.leave())
    await flushed(next)
    next.disconnect()
    await until(() => count("remembered") === 0, "sibling departure")
    window.endFallback = async revoked => {
      if (!revoked) await reply(room.leave())
      await until(() => count("pending_auto") === 0, "poll departure")
      client.disconnect()
      if (revoked) {
        const retry = automatic("pending_auto")
        const verdict = new Promise(resolve => {
          retry.onOpen(() => resolve("admitted"))
          retry.onError(status => resolve(status === 403 ? "denied" : "transport failure"))
          retry.connect()
        })
        const decision = await verdict
        retry.disconnect()
        if (decision !== "denied") throw Error("a revoked subject returned via fallback")
      }
      await reply(watcher.push("reading", {}))
      await reply(watcher.leave())
      const preserved = primary.conn === connection
      primary.disconnect()
      return {preserved, devices: new Set(recorded).size}
    }
    return {opened, echo: [...new Uint8Array(bytes)], cancelled: after.cancelled - before.cancelled}
  }, {token, mounted})
  if (admin) {
    const response = await page.request.post(new URL("/revoke/pending_auto", page.url()).href, {
      headers: {Authorization: "Bearer " + admin},
    })
    assert.equal(response.status(), 204)
  }
  const end = await page.evaluate(revoked => window.endFallback(revoked), Boolean(admin))
  assert.deepEqual(end, {preserved: true, devices: 1})
  assert.deepEqual(result.opened, ["poll"])
  assert.equal(result.cancelled, 1)
  assert.deepEqual(result.echo, [0, 255, 11])
  assert.equal(attempts.length, 2)
  if (mounted) assert.deepEqual(attempts, ["/readers/healthy/socket/websocket", "/readers/pending_auto/socket/websocket"])
  console.log("Stock Phoenix kept healthy WebSockets, cancelled one slow admission and remembered long polling.")
}
