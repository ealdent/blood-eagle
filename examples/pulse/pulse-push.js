// Optional read-only Phoenix V2 subscription. Every hint goes back through
// the page's authorized HTTP adapter. The socket never accepts a form.
export function watchPulse({ invalidate, signal }, topic) {
  const url = new URL("/socket/websocket", location.href)
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:"
  url.searchParams.set("vsn", "2.0.0")
  url.searchParams.set("name", "pulse")
  let socket, deadline, beat, reconnect, batch, polling
  let failures = 0, suspended = false
  const active = () => !signal.aborted && !suspended
  const listeners = { signal }

  function request() {
    if (!active() || batch || document.hidden) return
    // Coalesce bursts without indefinitely postponing the first change.
    batch = setTimeout(() => {
      batch = null
      if (active()) invalidate()
    }, 75)
  }

  function disconnect(keepPolling = false) {
    clearTimeout(deadline)
    clearInterval(beat)
    clearTimeout(reconnect)
    clearTimeout(batch)
    batch = null
    if (keepPolling !== true) {
      clearInterval(polling)
      polling = null
    }
    const current = socket
    socket = null
    current?.close()
  }

  function retry() {
    disconnect(true)
    if (!active()) return
    polling ??= setInterval(request, 5000)
    if (typeof WebSocket === "undefined") return
    const delay = Math.min(30000, 1000 * (2 ** Math.min(5, failures++)))
    reconnect = setTimeout(connect, delay * (0.8 + Math.random() * 0.4))
  }

  function connect() {
    if (!active()) return
    try { socket = new WebSocket(url.href) }
    catch { retry(); return }
    const current = socket
    let joined = false, ping = null, next = 2
    const lost = () => { if (socket === current) retry() }
    const write = message => {
      if (socket !== current) return
      try { current.send(JSON.stringify(message)) }
      catch { lost() }
    }
    deadline = setTimeout(lost, 8000)
    current.onclose = current.onerror = lost
    current.onopen = () => write(["1", "1", topic, "phx_join", {}])
    current.onmessage = ({ data }) => {
      if (current !== socket) return
      let message
      try { message = JSON.parse(data) }
      catch { lost(); return }
      if (!Array.isArray(message) || message.length !== 5) return lost()
      const [join, ref, channel, event, payload] = message
      if (joined && ping && channel === "phoenix" && event === "phx_reply" && ref === ping && payload?.status === "ok") {
        ping = null
        return
      }
      if (channel !== topic || (join !== "1" && join !== null)) return
      if (!joined) {
        if (event !== "phx_reply" || ref !== "1" || payload?.status !== "ok") return lost()
        joined = true
        failures = 0
        clearTimeout(deadline)
        clearInterval(polling)
        polling = null
        beat = setInterval(() => {
          if (ping) return lost()
          ping = String(next++)
          write([null, ping, "phoenix", "heartbeat", {}])
        }, 15000)
        // Reconcile changes made between the initial GET and subscription,
        // including any committed while this browser was disconnected.
        request()
      } else if (event === "refresh") request()
      else if (event === "phx_close" || event === "phx_error") lost()
    }
  }

  if (signal.aborted) return
  signal.addEventListener("abort", () => disconnect(), { once: true })
  window.addEventListener("pagehide", () => {
    suspended = true
    disconnect()
  }, listeners)
  window.addEventListener("pageshow", () => {
    if (!suspended) return
    suspended = false
    connect()
  }, listeners)
  connect()
}
